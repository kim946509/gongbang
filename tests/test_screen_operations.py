"""Exercise confirmed screen operations through the conversation API with local fixtures."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import agent_permissions
import catalog_live as catalog
import project_groups as groups
import project_ops as ops
import screen_chat


class RegisteredScreenOperations(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name).resolve()
        self.workspace=self.base/"work"
        self.workspace.mkdir()
        self.enter(patch.dict(os.environ, GONGBANG_DATA=str(self.base/"data"),
                              GONGBANG_IMPORT_ROOTS=str(self.workspace), GONGBANG_PROJECT_ROOT=str(self.base/"managed")))
        self.ask=Mock(return_value={"agent":"화면 담당","text":"일반 답변"})
        with closing(self.db()) as con, con:
            con.execute("CREATE TABLE messages(id INTEGER PRIMARY KEY, chat TEXT, role TEXT, body TEXT)")
            screen_chat.initialize(con)

    def enter(self, patcher):
        result=patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def db(self):
        return sqlite3.connect(self.base/"studio.sqlite")

    def turn(self,screen,text="",**body):
        scope={"테스트":"mac/sample/tests","프로젝트":"projects","도구":"tools"}[screen]
        return screen_chat.request({"screen":screen,"scope":scope,"text":text,**body},self.db,self.ask)

    def add_test(self):
        with ops.database() as con:
            con.execute("INSERT INTO projects VALUES (?,?)",("sample",json.dumps({"name":"sample","phase":"ready","claim":"fixture"})))

    def add_tool(self):
        with catalog.database() as con:
            catalog.put(con,"tools",{"id":"f"*32,"name":"Fixture","description":"검증용 정의","kind":"skill"})

    def permission(self, screen, operation, enabled):
        with catalog.database() as con:
            actor=catalog.system_agents(con)[screen]
        info=agent_permissions.permission_request(actor)
        agent_permissions.permission_request(actor,{"id":operation,"enabled":enabled,"revision":info["revision"]})

    def test_registered_test_runs_only_in_approved_scope_and_once(self):
        self.add_test()
        with patch.object(ops,"operation_request",return_value={"passed":False}) as adapter:
            for scope in ("mac/other/tests","mini/sample/tests"):
                with self.assertRaisesRegex(ValueError,"Mac 프로젝트"):
                    self.turn("테스트","sample 테스트 실행해줘",scope=scope)
            with self.assertRaisesRegex(ValueError,"준비가 끝난"):
                self.turn("테스트","테스트 돌려줘",scope="mac/absent/tests")
            review=self.turn("테스트","로컬 테스트 실행해줘")
            room=review["session"]
            self.assertIn("sample 로컬 테스트",review["text"])
            other=self.turn("테스트",action="new")["active"]
            self.turn("테스트","승인",session=other)
            adapter.assert_not_called()
            receipt=self.turn("테스트","승인",requestId="approve",session=room)
            self.assertIn("테스트 실패",receipt["text"])
            adapter.assert_called_once()
            self.assertEqual(adapter.call_args.args[:3],("POST",["api","operations","sample","local-test"],{}))
            self.assertEqual(self.turn("테스트","승인",requestId="approve",session=room),receipt)
            self.turn("테스트","승인",session=room)
            adapter.assert_called_once()

    def test_renames_registered_group_with_compare_and_swap(self):
        directory=self.workspace/"sample"
        directory.mkdir()
        original=groups.save("sample",{"title":"기존 이름","revision":0,"directory":str(directory)},local=True)["group"]
        review=self.turn("프로젝트","sample의 프로젝트 표시 이름을 새 공방으로 바꿔줘")
        self.assertIn("sample → 새 공방",review["text"])
        with groups.database() as con:
            self.assertEqual(groups.group(con,"sample"),original)
        self.turn("프로젝트","실행 승인",session=review["session"])
        with groups.database() as con:
            saved=groups.group(con,"sample")
        self.assertEqual(saved["title"],"새 공방")
        self.assertEqual(saved["directory"],original["directory"])
        review=self.turn("프로젝트","sample 이름을 최종으로 변경해줘",session=review["session"])
        groups.save("sample",dict(saved,title="다른 창"),local=True)
        with self.assertRaisesRegex(ValueError,"변경되었습니다"):
            self.turn("프로젝트","승인",session=review["session"])

    def test_tool_review_uses_approved_catalog_definition(self):
        self.add_tool()
        with patch.object(catalog,"catalog_request") as adapter:
            room=self.turn("도구","Fixture를 설치해줘")["session"]
            self.turn("도구","승인",session=room)
            adapter.assert_called_once()
            self.assertEqual(adapter.call_args.args[:3],("POST",["api","catalog","tools","f"*32,"mac"],{"action":"install"}))
            self.turn("도구","Fixture 비활성화해줘",session=room)
            with catalog.database() as con:
                catalog.put(con,"tools",dict(catalog.get(con,"tools","f"*32),description="변경됨"))
            with self.assertRaisesRegex(ValueError,"다시 검토"):
                self.turn("도구","승인",session=room)
            adapter.assert_called_once()

    def test_revoked_or_reenabled_permission_and_changed_target_require_new_review(self):
        self.add_test()
        with patch.object(ops,"operation_request") as adapter:
            review=self.turn("테스트","테스트 돌려줘")
            self.permission("테스트","run_project_tests",False)
            with self.assertRaisesRegex(ValueError,"권한"):
                self.turn("테스트","승인",session=review["session"])
            with self.assertRaisesRegex(ValueError,"권한"):
                self.turn("테스트","테스트 돌려줘",session=review["session"])
            self.permission("테스트","run_project_tests",True)
            review=self.turn("테스트","테스트 돌려줘",session=review["session"])
            self.permission("테스트","run_project_tests",False)
            self.permission("테스트","run_project_tests",True)
            with self.assertRaisesRegex(ValueError,"변경"):
                self.turn("테스트","승인",session=review["session"])
            review=self.turn("테스트","테스트 돌려줘",session=review["session"])
            ops.save(ops.get("sample"),claim="다른 등록")
            with self.assertRaisesRegex(ValueError,"테스트 대상"):
                self.turn("테스트","승인",session=review["session"])
            adapter.assert_not_called()

    def test_cancellation_expiry_and_ordinary_discussion(self):
        self.add_tool()
        with patch.object(catalog,"catalog_request") as adapter:
            for screen,text in (("도구","Fixture 설치 방법을 설명해줘"),("테스트","테스트 실행이란?"),
                                ("프로젝트","프로젝트 이름은 어디에 표시되나요?")):
                self.assertEqual(self.turn(screen,text)["text"],"일반 답변")
            pending=self.turn("도구","Fixture 제거해줘")
            room=pending["session"]
            self.assertIn("취소했습니다",self.turn("도구","거절",session=room)["text"])
            self.assertEqual(self.turn("도구","승인",session=room)["text"],"일반 답변")
            self.turn("도구","Fixture 제거해줘",session=room)
            self.ask.return_value={"agent":"담당","text":pending["text"]}
            self.turn("도구","직전 메시지를 그대로 보여 줘",session=room)
            self.turn("도구","승인",session=room)
            self.turn("도구","Fixture 제거해줘",session=room)
            with patch("screen_operations.time.time",return_value=4200000000):
                self.assertIn("만료",self.turn("도구","승인",session=room)["text"])
            adapter.assert_not_called()
