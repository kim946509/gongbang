from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import agent_permissions
import assistant_chat
import catalog_live
import manager_capabilities
import manager_room


class DelegatedScreenRooms(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        temp=stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.dict("os.environ",GONGBANG_DATA=temp))
        with catalog_live.database() as con:
            ident=catalog_live.system_agents(con)["로그"]
            self.agent=dict(catalog_live.get(con,"agents",ident),screen="로그")
        stack.enter_context(patch.object(assistant_chat,"chat_problem",return_value=""))
        stack.enter_context(patch.object(assistant_chat,"engine_status",return_value={}))
        self.calls=[]
        def invoke(text,folder,old):
            self.calls.append((text,old,Path(folder)))
            return "담당 보고",old or str(len(self.calls))
        stack.enter_context(patch("hermes_session.prepare_session",return_value=("fixture-account",invoke)))
        stack.enter_context(patch.object(manager_capabilities,"snapshot",
                                         side_effect=lambda screen,q,index,topic:index["projects"][0]))
        stack.enter_context(patch.object(manager_capabilities,"observed_targets",return_value=[]))
        self.consultant=invoke

    def ask(self,question,project="alpha",session="one",revision=1):
        ident=uuid.uuid4().hex
        with manager_room.database() as con:
            con.execute("INSERT OR IGNORE INTO sessions VALUES(?,?,?)",(session,"방",0))
            con.execute("INSERT INTO runs VALUES(?,?,?,?,?,NULL,NULL,1)",(ident,session,ident,question,"running"))
        task={"question":question,"position":0,"projectScope":("mac",project)}
        index={"projects":[{"host":"mac","project":project,"revision":revision}]}
        result,error=manager_room.consult(ident,session,task,self.agent,index,[])
        self.assertIsNone(error)
        self.assertEqual(result["text"],"담당 보고")

    def test_resume_and_isolate_project_conversation_and_permission_revisions(self):
        self.ask("첫 질문")
        self.ask("다음 질문")
        self.assertEqual(self.calls[1][:2],("다음 질문","1"))
        self.ask("다른 프로젝트",project="beta")
        self.assertIsNone(self.calls[-1][1])
        self.assertNotIn("alpha",self.calls[-1][0])
        self.ask("기존 프로젝트로 돌아왔습니다")
        self.assertEqual(self.calls[-1][1],"1")
        self.ask("다른 대표 대화",session="two")
        self.assertIsNone(self.calls[-1][1])
        self.ask("같은 이름으로 프로젝트 재등록",revision=2)
        self.assertIsNone(self.calls[-1][1])
        agent_permissions.permission_request(agent_permissions.REPRESENTATIVE,dict(id="manager.delegate",enabled=False,revision=0))
        agent_permissions.permission_request(agent_permissions.REPRESENTATIVE,dict(id="manager.delegate",enabled=True,revision=1))
        self.ask("권한 변경 이후 질문",revision=2)
        self.assertIsNone(self.calls[-1][1])
        self.assertEqual(json.loads(self.calls[-1][0])["이전 대화"],[])

    def test_codex_data_only_room_resumes_and_ephemeral_calls_do_not_share_it(self):
        with catalog_live.database() as con:
            agent=catalog_live.get(con,"agents",self.agent["id"])
            catalog_live.put(con,"agents",dict(agent,engine="Codex CLI"))
        with patch("codex_session.run_session",side_effect=lambda p,env,d,n:self.consultant(p,d,n)), \
             patch.object(assistant_chat,"codex_reply",return_value="독립 작업") as ephemeral:
            self.ask("수집")
            self.ask("후속")
            self.assertEqual(self.calls[1][:2],("후속","1"))
            self.assertEqual(assistant_chat.ask("로그","독립 질문","",[],data_only=True)["text"],"독립 작업")
            ephemeral.assert_called_once()
            self.assertEqual(len(self.calls),2)
