"""Exercise representative and project browser claims without live browser, catalog or remote hosts."""
from contextlib import closing,ExitStack
from pathlib import Path
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import agent_permissions
import browser_dispatch as dispatch
import browser_rooms as br
import catalog_live
import manager_room


class ManagerBrowsers(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        folder=Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch.dict(os.environ,GONGBANG_DATA=str(folder)))
        self.db=lambda:sqlite3.connect(folder/"chat.sqlite")
        with closing(self.db()) as con:
            con.execute("CREATE TABLE chats(id TEXT PRIMARY KEY)")
            con.execute("INSERT INTO chats VALUES ('personal-only')")
            con.commit()
        with manager_room.database() as con:
            con.execute("INSERT INTO sessions VALUES ('manager-only','fixture',0)")
        self.addCleanup(br.discard,("manager","manager-only"))
        self.pop=self.stack.enter_context(patch.object(br.subprocess,"Popen"))
        self.pop.return_value.poll.return_value=None
        self.stack.enter_context(patch.object(br.shutil,"which",return_value="/fixture/node"))
        self.ops=[]
        def rpc(s,op,**args):
            self.ops.append((op,args))
            if op=="open":
                s.origin="https://"+args["url"].split("/")[2]
                return {"origin":s.origin}
            if op=="links": return {"sensitive":False,"title":"Fixture","links":[]}
            if op=="composeState":return {"available":False}
            raise AssertionError(op)
        self.stack.enter_context(patch.object(br.Session,"rpc",rpc))
        self.index={"projects":[{"host":"mac","project":"atlas","title":"아틀라스","directory":"/fixtures/atlas"},{"host":"mini","project":"other"}]}
        self.inventory=self.stack.enter_context(patch("manager_capabilities.project_index",return_value=self.index))
        self.plan=self.stack.enter_context(patch("assistant_chat.codex_reply",return_value='{"action":"answer","text":"테스트 페이지"}'))
        self.stack.enter_context(patch("research.codex_environment",return_value={}))
        self.staff=catalog_live.project_agents(self.index)[0]

    def say(self,text,room="manager-only"):
        return dispatch.browser_reply("manager",room,text)
    def test_manager_database_isolated_from_chat_membership_and_human_api(self):
        with self.assertRaisesRegex(ValueError,"대화방"):
            br.request(self.db,"manager","personal-only",{"action":"open","url":"https://example.org"})
        with self.assertRaisesRegex(ValueError,"대화방"):
            self.say("브라우저에서 example.org 열어줘","personal-only")
        with self.assertRaisesRegex(ValueError,"대화방"):
            br.request(self.db,"personal","manager-only",{"action":"state"})
        self.assertIsNone(self.say("안녕하세요"))
        self.inventory.assert_not_called()
        self.pop.assert_not_called()
        self.assertEqual(br.request(None,"manager","manager-only",{"action":"state"}),{"active":False})

    def test_representative_grant_and_identity(self):
        with patch("agent_permissions.require_permission",return_value=0) as grant:
            result=self.say("example.org 문서를 읽어줘")
            self.assertEqual(result["actorId"],agent_permissions.REPRESENTATIVE)
            self.assertEqual(result["agent"],manager_room.MANAGER)
            self.assertEqual(result["text"],"테스트 페이지")
            grant.assert_called_with("browser.use",agent_id=agent_permissions.REPRESENTATIVE)
        self.inventory.assert_not_called()
        br.request(None,"manager","manager-only",{"action":"close"})
        with patch("agent_permissions.require_permission",side_effect=ValueError("권한")),self.assertRaisesRegex(ValueError,"권한"):
            self.say("example.org 문서를 읽어줘")
        self.assertNotIn(("manager","manager-only"),br.rooms)

    def test_project_delegation_checks_read_actual_roster_and_permission_on_resume(self):
        with patch("agent_permissions.require_permission",return_value=0) as grant:
            result=self.say("아틀라스 담당에게 인스타 스토리를 올려줘")
            self.assertEqual((result["actorId"],result["screen"]),(self.staff["id"],self.staff["screen"]))
            args=dict(agent_id=self.staff["id"],screen=self.staff["screen"],index=self.index)
            grant.assert_any_call("manager.delegate",agent_id=agent_permissions.REPRESENTATIVE)
            grant.assert_any_call("project.consult",**args)
            grant.assert_any_call("browser.use",**args)
            self.assertEqual(br.rooms["manager","manager-only"].paused_actor,self.staff["id"])
            br.request(None,"manager","manager-only",{"action":"control","mode":"agent"})
        def deny(op,**actor):
            if op=="browser.use" and actor["agent_id"]==self.staff["id"]:
                raise ValueError("프로젝트 권한")
            return 0
        with patch("agent_permissions.require_permission",side_effect=deny),self.assertRaisesRegex(ValueError,"프로젝트 권한"):
            self.say("이어서")
        self.assertEqual([r[0] for r in self.ops],["open"])
        self.index["projects"].clear()
        with self.assertRaisesRegex(ValueError,"등록되어"):
            self.say("이어서")
        self.plan.assert_not_called()

    def test_real_catalog_denial_and_english_routing(self):
        result=self.say("Ask the Atlas project agent to open example.org")
        self.assertEqual(result["actorId"],self.staff["id"])
        br.request(None,"manager","manager-only",{"action":"close"})
        agent_permissions.permission_request(self.staff["id"],{"id":"browser.use","revision":0,"enabled":False})
        with self.assertRaisesRegex(ValueError,"권한"):
            self.say("atlas 담당에게 example.org 열어줘")
        self.assertNotIn(("manager","manager-only"),br.rooms)
        with self.assertRaisesRegex(ValueError,"등록된"):
            self.say("미등록 담당에게 example.org 열어줘")
        result=self.say("example.org 열어줘\n> atlas 담당에게 진행")
        self.assertEqual(result["actorId"],agent_permissions.REPRESENTATIVE)

    def test_ambiguous_target_and_registration_replacement_deny_before_browser_creation(self):
        with self.assertRaisesRegex(ValueError,"한 명"):
            self.say("atlas 담당과 other 담당이 example.org 읽어줘")
        self.pop.assert_not_called()
        changed={"projects":[dict(self.index["projects"][0],directory="/fixtures/replacement")]}
        self.inventory.side_effect=[self.index,changed]
        with patch("agent_permissions.require_permission",return_value=0),self.assertRaisesRegex(ValueError,"변경"):
            self.say("atlas 프로젝트 담당이 example.org 읽어줘")
        self.pop.assert_not_called()


if __name__=="__main__":unittest.main()
