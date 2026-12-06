import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import agent_permissions as grants
import catalog_live as catalog
import directory_chat as directory


class DirectoryChatTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name).resolve()
        self.root=base/"SSD"/"Developer"
        self.root.mkdir(parents=True)
        self.outside=base/"outside"
        self.outside.mkdir()
        env=patch.dict(os.environ,GONGBANG_IMPORT_ROOTS=str(self.root),GONGBANG_DATA=str(base/"data"))
        env.start()
        self.addCleanup(env.stop)
        for folder in ("lab/iot","other/iot","private","credentials",".hidden"):
            (self.root/folder).mkdir(parents=True)
        (self.root/"linked").symlink_to(self.outside,target_is_directory=True)
        (self.root/"file.txt").write_text("not directory")

    def test_followup_uses_only_named_owner_location_in_same_history(self):
        q="해당경로에 기존 iot폴더가 있을거야"
        history=[("user",f"개발 경로는 `{self.root/'lab'}` 이야"),("assistant",f"{self.root/'other'}")]
        result=directory.handle("personal",q,history,role="웹 조사")
        self.assertIn("lab/iot",result["text"])
        self.assertNotIn("other/iot",result["text"])
        self.assertNotIn(str(self.root.parent.parent),result["text"])
        for kind,extra in [("screen",dict(screen="도구")),("manager",{})]:
            self.assertIn("lab/iot",directory.handle(kind,q,history,**extra)["text"])
        self.assertIsNone(directory.handle("personal","iot 폴더 프로젝트로 등록해줘",role="개발"))
        quoted="적절하게 이름지어주고 연결할 기존 iot폴더가 있을거야. 해당경로에"
        for kind,extra in [("personal",dict(role="개발")),("screen",dict(screen="도구"))]:
            self.assertIn("lab/iot",directory.handle(kind,quoted,history,**extra)["text"])

    def test_list_excludes_hidden_private_unrelated_files_and_links(self):
        with patch("subprocess.run",side_effect=AssertionError("shell called")):
            result=directory.handle("screen","개발 폴더 목록 보여줘",screen="소스")["text"]
        for name in ("lab","other"):self.assertIn(name,result)
        for name in ("private","credentials",".hidden","file.txt","linked"):self.assertNotIn(name,result)

    def test_path_escape_and_prior_assistant_path_never_browsed(self):
        for path in (self.outside,self.root/"..",self.root/".hidden"):
            with self.assertRaises(ValueError):
                directory.handle("manager",f"`{path}` 하위 폴더 목록 보여줘")
        result=directory.handle("personal",f"`{self.root/'linked'}` 하위 폴더 목록 보여줘",role="문서 작성")
        self.assertIn("일부만 확인",result["text"])
        checked=directory.handle("screen","해당경로에 기존 iot폴더가 있을거야",
                                 [("assistant",str(self.outside))],screen="로그")
        self.assertIn("lab/iot",checked["text"])
        self.assertIn("other/iot",checked["text"])

    def test_revoked_role_cannot_access_any_root(self):
        actors=[("personal",dict(role="개발"),grants.personal_actor("개발")),
                ("manager",{},grants.REPRESENTATIVE)]
        with catalog.database() as con:
            actors.append(("screen",dict(screen="정보"),catalog.system_agents(con)["정보"]))
        for kind,extra,actor in actors:
            grants.permission_request(actor,dict(id="folder.find",enabled=False,revision=0))
            with patch("folder_import.roots",side_effect=AssertionError("early access")),self.assertRaisesRegex(ValueError,"권한"):
                directory.handle(kind,"개발 폴더 목록",**extra)

    def test_project_delegate_uses_both_grants(self):
        index={"projects":[{"host":"mac","project":"demo","title":"Demo"}]}
        actor=catalog.project_agents(index)[0]
        self.assertIn("iot",directory.handle("manager","iot 폴더 찾아줘",actor=actor,index=index)["text"])
        grants.permission_request(grants.REPRESENTATIVE,dict(id="manager.delegate",enabled=False,revision=0))
        with self.assertRaisesRegex(ValueError,"권한"):
            directory.handle("manager","iot 폴더 찾아줘",actor=actor,index=index)
