"""A peer receives a scoped question and its own data. Only the lead gets its answer."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import catalog_live
import codex_session
import manager_capabilities
import manager_room as manager


class ProjectConsultationTest(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.tmp=self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.dict(os.environ,GONGBANG_DATA=self.tmp))
        self.rows=[{"host":"mac","project":name} for name in ("cedar","birch","hidden")]
        self.lead,self.peer,self.hidden=catalog_live.project_agents({"projects":self.rows})
        self.screen=dict(kind="screen",id="git",name="Git 담당",screen="Git",duty="Git 확인")
        self.revoked=None
        def grant(permission,*,agent_id,**kwargs):
            if agent_id==self.revoked:
                raise ValueError("권한이 변경되었습니다.")
            return 0
        self.stack.enter_context(patch.object(manager_capabilities,"require_permission",side_effect=grant))
        self.stack.enter_context(patch.object(manager_capabilities,"roster",return_value=[self.lead,self.peer,self.hidden,self.screen]))
        self.stack.enter_context(patch.object(manager_capabilities,"project_index",return_value={"projects":self.rows}))
        self.observations=[]
        def snapshot(screen,q,*,index,topic):
            self.assertEqual(len(index["projects"]),1)
            name=index["projects"][0]["project"]
            self.assertEqual(screen,"project/mac/"+name)
            self.observations.append(name)
            return {"release-marker":name+"-8712"}
        self.stack.enter_context(patch.object(manager_capabilities,"snapshot",side_effect=snapshot))
        self.session=manager.request("POST",["api","manager","sessions"],{})["id"]
        self.calls=[]

    def consult(self,question="cedar 담당자는 birch 담당자와 협업해서 birch의 release-marker 값을 확인하세요.",topic="정보",run="run",projects=None):
        with manager.database() as con:
            con.execute("INSERT INTO runs(id,session,request_id,question,status,created) VALUES(?,?,?,?,'running',1)",
                        (run,self.session,run,question))
        task=dict(question=question,position=0,topic=topic,peerProjects=projects or self.rows[:2],projectScope=("mac","cedar"))
        return manager.consult(run,self.session,task,self.lead,{"projects":self.rows[:1]},[])

    def events(self):
        return manager.detail(self.session)["runs"][-1]["events"]

    def fake(self,peer=None, revoke=False):
        def invoke(text,env,directory,native,*,schema):
            payload=json.loads(text)
            self.calls.append((payload,native,schema))
            if "peerId" in schema["properties"]:
                return json.dumps(dict(answer="내 확인",peerId=peer or self.peer["id"],focus="evidence")),"lead"
            if payload.get("자료",{}).get("프로젝트")=="cedar":
                return '{"answer":"내 확인"}',"solo"
            if native:
                self.assertEqual(native,"lead")
                self.assertIn("동료 보고",payload)
                return '{"answer":"동료 답변 반영"}',native
            if revoke:
                self.revoked=self.peer["id"]
            return '{"answer":"독립 담당자 보고"}',"native-peer"
        self.stack.enter_context(patch.object(codex_session,"run_session",side_effect=invoke))
        self.stack.enter_context(patch.object(manager,"codex_environment",return_value={"HOME":self.tmp}))

    def test_one_peer_round_trip_and_native_resume(self):
        self.fake()
        result,error=self.consult()
        self.assertIsNone(error)
        self.assertEqual(result["text"],"동료 답변 반영")
        self.assertIsNone(result["projectScope"])
        self.assertEqual(self.observations,["cedar","birch"])
        self.assertEqual([c[1] for c in self.calls],[None,None,"lead"])
        self.assertNotIn("cedar-8712",str(self.calls[1]))
        self.assertNotIn("hidden",str(self.calls))
        events=self.events()
        self.assertEqual([e["kind"] for e in events],["delegated","peer_request","peer_reply","result"])
        self.assertEqual(events[1]["sender"]["id"],self.lead["id"])
        self.assertEqual(events[1]["recipient"]["id"],self.peer["id"])
        self.assertEqual(events[1]["sender"],events[2]["recipient"])
        self.assertEqual(events[1]["recipient"],events[2]["sender"])

    def test_unselected_project_cannot_receive_request(self):
        self.fake(self.hidden["id"])
        result,error=self.consult()
        self.assertIsNone(error)
        self.assertEqual(result["text"],"내 확인")
        self.assertEqual(self.observations,["cedar"])
        self.assertEqual([e["kind"] for e in self.events()],["delegated","result"])

    def test_revoked_peer_response_is_never_shared(self):
        self.fake(revoke=True)
        result,error=self.consult()
        self.assertIsNone(error)
        self.assertIn("내 확인",result["text"])
        self.assertEqual([c[1] for c in self.calls],[None,None,None])
        self.assertEqual([e["kind"] for e in self.events()],["delegated","peer_request","error","result"])
        self.assertNotIn("독립 담당자 보고",str(self.events()))

    def test_read_only_screen_receives_current_project_only(self):
        self.fake(self.screen["id"])
        with patch.object(manager.assistant_chat,"ask",return_value={"text":"Git 조회 결과"}) as ask:
            result,error=self.consult("cedar 담당자는 Git 담당자에게 최신 변경의 릴리스 영향을 문의하세요.",topic="Git")
        self.assertIsNone(error)
        args,kwargs=ask.call_args
        self.assertEqual(args[0],"Git")
        self.assertIn("최신 변경의 릴리스 영향",args[1])
        self.assertIn("cedar-8712",args[2])
        self.assertNotIn("birch",args[2])
        self.assertTrue(kwargs["data_only"])
        self.assertEqual(kwargs["project"],"mac/cedar")
        self.assertEqual(self.events()[2]["sender"]["id"],"git")

    def test_routine_topic_keeps_its_native_thread(self):
        natives=[]
        def invoke(text,env,directory,native,*,schema):
            self.assertIs(schema,manager.REPORT)
            natives.append(native)
            return '{"answer":"Git 상태 확인"}',"same-project"
        with patch.object(codex_session,"run_session",side_effect=invoke):
            self.consult("이 프로젝트 Git 최근 변경 확인","Git","first")
            self.consult("이어서 Git 상태 확인","Git","second")
        self.assertEqual(natives,[None,"same-project"])

    def test_local_screen_consult_resumes_normal_lead_before_and_after(self):
        natives=[]
        def invoke(text,env,directory,native,*,schema):
            natives.append(native)
            if "peerId" in schema["properties"]:
                return json.dumps(dict(answer="조회 중",peerId=self.screen["id"],focus="evidence")),"original"
            return '{"answer":"확인"}',"original"
        with patch.object(codex_session,"run_session",side_effect=invoke), \
                patch.object(manager.assistant_chat,"ask",return_value={"text":"확인했습니다"}):
            for run,question in [("first","이 프로젝트 Git 현재 상태 확인"),
                                 ("second","cedar 담당이 Git 담당과 협업해서 검토해 줘"),
                                 ("third","Git 결과를 다시 설명해줘")]:
                result,error=self.consult(question,"Git",run,self.rows[:1])
                self.assertIsNone(error)
        self.assertEqual(natives,[None,"original","original","original"])

    @unittest.skipUnless(os.getenv("GONGBANG_TEST_REAL_PEER")=="1","opt-in real Codex, synthetic projects only")
    def test_real_codex_returns_to_original_agent(self):
        native=codex_session.run_session
        calls=[]
        def trace(text,env,directory,session,*,schema):
            answer,ident=native(text,env,directory,session,schema=schema)
            calls.append((session,ident))
            return answer,ident
        with patch.object(codex_session,"run_session",side_effect=trace):
            result,error=self.consult()
        self.assertIsNone(error)
        self.assertEqual([e["kind"] for e in self.events()],["delegated","peer_request","peer_reply","result"])
        self.assertEqual(len(calls),3)
        self.assertEqual(calls[0][1],calls[2][0])
        self.assertNotEqual(calls[0][1],calls[1][1])
        self.assertIn("birch-8712",result["text"])
