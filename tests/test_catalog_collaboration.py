from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import agent_permissions as grants
import assistant_chat
import catalog_collaboration as collab
import catalog_live as catalog
import manager_capabilities as caps
import manager_room as manager


class CatalogCollaborationTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        temp=self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.dict("os.environ",GONGBANG_DATA=temp))
        with catalog.database() as con:
            self.staff=[]
            for name in ("문안 검토자","회사 편집자"):
                actor=catalog.new_agent(name,"문의 내용을 검토합니다.","worker","Hermes")
                catalog.put(con,"agents",actor)
                self.staff.append(dict(actor,kind="custom",screen="agent/"+actor["id"]))
            sid=catalog.system_agents(con)["로그"]
            self.log=dict(catalog.get(con,"agents",sid),kind="screen",screen="로그")
        self.projects=[{"host":"mac","project":name,"revision":1} for name in ("alpha","beta")]
        self.stack.enter_context(patch.object(caps,"project_index",return_value={"projects":self.projects}))
        self.snapshot=self.stack.enter_context(patch.object(caps,"snapshot",
              side_effect=lambda screen,q,index,topic:{"scopedData":sorted(p["project"] for p in index["projects"])}))
        self.stack.enter_context(patch.object(assistant_chat,"engine_status",return_value={}))
        self.stack.enter_context(patch.object(assistant_chat,"chat_problem",return_value=""))
        self.calls=[]
        self.stage_hook=lambda stage:None
        def prepare(env,*,agent,**kwargs):
            def invoke(prompt,folder,native):
                n = len(self.calls)
                stage=n%3
                self.calls.append((agent["name"],str(folder),native,prompt))
                self.stage_hook(stage)
                return ["현황을 어떻게 검증했나요?","확인한 서버 자료입니다.","동료 답변을 종합한 최종 보고입니다."][stage],native or str(n+1)
            return agent["name"],invoke
        self.stack.enter_context(patch("hermes_session.prepare_session",side_effect=prepare))
        self.stack.enter_context(patch.object(manager,"manager_plan",side_effect=AssertionError("planner substituted participants")))

    def run_case(self,text,session="session"):
        run=uuid4().hex
        with manager.database() as con:
            con.execute("INSERT OR IGNORE INTO sessions VALUES(?,?,0)",(session,"대표실"))
            con.execute("INSERT INTO runs VALUES(?,?,?,?,?,NULL,NULL,?)",(run,session,run,text,"running",len(self.calls)+1))
        manager.respond(run)
        return next(r for r in manager.detail(session)["runs"] if r["id"]==run)

    def test_real_actors_and_routed_events_and_native_continuity(self):
        q="문안 검토자가 로그 담당에게 alpha 상태에 대해 물어보고 답을 종합해줘"
        run=self.run_case(q)
        self.assertEqual(run["status"],"completed")
        self.assertEqual([e["kind"] for e in run["events"]],["planning","delegated","peer_request","peer_reply","result","completed"])
        ask,reply=run["events"][2:4]
        self.assertEqual((ask["sender"]["id"],ask["recipient"]["id"]),(self.staff[0]["id"],self.log["id"]))
        self.assertEqual((reply["sender"]["id"],reply["recipient"]["id"]),(self.log["id"],self.staff[0]["id"]))
        self.assertEqual(ask["text"],"현황을 어떻게 검증했나요?")
        self.assertIn(ask["text"],self.calls[1][3])
        self.assertIn(reply["text"],self.calls[2][3])
        self.assertNotIn("beta",self.calls[1][3])
        self.assertEqual([c[2] for c in self.calls],[None,None,"1"])
        self.assertEqual(self.calls[0][1],self.calls[2][1])
        self.assertNotEqual(self.calls[0][1],self.calls[1][1])
        self.run_case(q)
        self.assertEqual([c[2] for c in self.calls[3:]],["1","2","1"])
        self.run_case(q.replace("alpha","beta"))
        self.assertEqual([c[2] for c in self.calls[6:]],[None,None,"7"])
        self.assertNotIn("alpha",self.calls[7][3])

    def test_screen_lead_and_custom_peer_and_distinct_permission_revision(self):
        q="로그 담당이 문안 검토자한테 문의해서 함께 답변해줘"
        self.run_case(q)
        self.assertEqual([c[0] for c in self.calls],[self.log["name"],self.staff[0]["name"],self.log["name"]])
        grants.permission_request(self.staff[0]["id"],dict(id="chat.reply",enabled=False,revision=0))
        with self.assertRaisesRegex(ValueError,"권한"):self.run_case(q)
        self.assertEqual(len(self.calls),3)
        grants.permission_request(self.staff[0]["id"],dict(id="chat.reply",enabled=True,revision=1))
        self.run_case(q)
        self.assertEqual([c[2] for c in self.calls[3:]],[None,None,"4"])

    def test_custom_to_custom_does_not_read_screen_and_failure_cannot_become_report(self):
        self.stage_hook=lambda stage: grants.permission_request(self.staff[1]["id"],dict(id="chat.reply",enabled=False,revision=0)) if stage==1 else None
        with self.assertRaisesRegex(ValueError,"권한"):
            self.run_case("문안 검토자와 회사 편집자가 상태 문구를 협의해줘")
        self.snapshot.assert_not_called()
        self.assertEqual(len(self.calls),2)
        with manager.database() as con:
            events=[r[0] for r in con.execute("SELECT kind FROM events ORDER BY id")]
        self.assertEqual(events,["planning","delegated","peer_request","error"])

    def test_independent_negated_ambiguous_and_reverse_grammar(self):
        actors=[*self.staff,self.log]
        self.assertIsNone(collab.select("문안 검토자와 로그 담당이 각각 조사해줘",actors))
        self.assertIsNone(collab.select("문안 검토자와 로그 담당에게 의견을 물어봐",actors))
        self.assertIsNone(collab.select("문안 검토자와 로그 담당은 협업하지 말고 보고해줘",actors))
        self.assertEqual(collab.select("로그 담당에게 문안 검토자가 물어봐",actors),(self.staff[0],self.log))
        with self.assertRaisesRegex(ValueError,"겹치는"):
            collab.select("문안 검토자와 로그 담당이 협의해줘",[dict(self.staff[0],id="duplicate"),*actors])
