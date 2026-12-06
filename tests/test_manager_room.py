from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import manager_room as room
import manager_capabilities as real_caps


class ManagerRoomTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.dict(os.environ,GONGBANG_DATA=tmp))
        self.caps = Mock()
        self.caps.require_permission.return_value = 0
        self.caps.roster.return_value = [
            {"screen":"프로젝트","id":"project-agent","name":"프로젝트 담당","duty":"프로젝트를 확인"},
            {"screen":"로그","id":"log-agent","name":"로그 담당","duty":"로그를 확인"}]
        self.project={"project":"web","host":"mac","revision":2,"title":"Web"}
        self.caps.project_index.return_value = {"projects":[self.project]}
        self.caps.snapshot.side_effect = lambda screen,text,**kw: {"projects":[self.project],"screen":screen,"observed":"fixture fact"}
        self.caps.action_specs.side_effect=real_caps.action_specs
        self.caps.proposal_permissions.side_effect=real_caps.proposal_permissions
        self.caps.authorized_target.side_effect=real_caps.authorized_target
        self.caps.observed_targets.side_effect=real_caps.observed_targets
        self.caps.TOPICS=real_caps.TOPICS
        self.caps.execute.return_value = {"title":"새 이름","updated":True}
        stack.enter_context(patch.object(room,"caps",return_value=self.caps))
        self.ask = stack.enter_context(patch.object(room.assistant_chat,"ask",side_effect=self.delegate))
        self.model = stack.enter_context(patch.object(room,"model",side_effect=self.plan))
        stack.enter_context(patch.object(room,"manager_plan",side_effect=lambda instruction,context,*_:
                                         self.model(instruction,context,room.PLAN)))
        stack.enter_context(patch.object(room,"project_report",side_effect=lambda sid,turn,actor,index,grants,data,previous:
                                         room.answer_of(self.model("",dict(data,**{"이전 보고":previous}),room.REPORT))))
        self.targets = ["프로젝트","로그"]
        self.proposal = False
        self.session = self.new()["id"]

    def plan(self,instruction,data,schema):
        if schema is room.PLAN:
            return {"tasks":[{"screen":s,"question":s+"에서 web 확인"} for s in self.targets], "answer":"안녕하세요"}
        return {"answer":"담당자 자료를 확인했습니다.","action":"rename_project" if self.proposal else "",
                "argsJson":json.dumps({"project":"web","revision":2,"title":"새 이름"})}

    def delegate(self,screen,question,context,history,*,data_only,project=None,room=None):
        self.assertTrue(data_only)
        self.assertIn("fixture fact",context)
        if screen=="로그":
            self.assertNotIn("프로젝트 보고",context)
        return {"agent":screen+" 담당","engine":"Hermes","text":screen+" 보고"}

    def new(self):
        return room.request("POST",["api","manager","sessions"],{})

    def test_register_existing_project_via_representative_and_revoke_delegation(self):
        import agent_permissions
        import project_groups
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,GONGBANG_IMPORT_ROOTS=folder), \
                patch.object(room,"caps",return_value=real_caps):
            source = Path(folder).resolve()/"sampleDiary"
            source.mkdir()
            question = "sampleDiary 프로젝트 추가해줘. 이미 developer 폴더에 있어."
            offer=self.wait(self.send(text=question)["id"],"completed")
            report=next(e for e in offer["events"] if e["kind"]=="result")
            self.assertEqual(report["screen"],"프로젝트")
            self.assertIn(str(source),report["text"])
            agent_permissions.permission_request("office:representative",{"id":"manager.delegate","enabled":False,"revision":0})
            refused=self.wait(self.send("denied","응 그걸 프로젝트로 추가해줘")["id"],"failed")
            self.assertIn("권한",refused["events"][-1]["text"])
            with project_groups.database() as con:
                self.assertIsNone(project_groups.group(con,source.name))
            agent_permissions.permission_request("office:representative",{"id":"manager.delegate","enabled":True,"revision":1})
            self.wait(self.send("fresh",question)["id"],"completed")
            answer=self.wait(self.send("confirmed","응 그걸 프로젝트로 추가해줘")["id"],"completed")
            self.assertIn("등록했습니다",answer["events"][-1]["text"])
            self.assertEqual(project_groups.workspace_directory(source.name),source)
            self.model.assert_not_called()

    def test_representative_registers_user_agent_through_fixed_manager(self):
        import catalog_live
        with patch.object(room,"caps",return_value=real_caps):
            draft=self.wait(self.send(text="인스타그램 게시물과 스토리 에이전트 하나 추가해줘")["id"],"completed")
            result=next(e for e in draft["events"] if e["kind"]=="result")
            self.assertEqual(result["screen"],"에이전트")
            done=self.wait(self.send("approve","추가해줘")["id"],"completed")
            self.assertIn("추가했습니다",done["events"][-1]["text"])
            with catalog_live.database() as con:
                matches=[a for a in catalog_live.records(con,"agents") if a["name"]=="인스타그램 도우미"]
            self.assertEqual(len(matches),1)
            self.model.assert_not_called()

    def test_sensitive_question_is_rejected_before_delegation_or_recording(self):
        with self.assertRaisesRegex(ValueError, "인증 정보"):
            self.send(text="ghp_" + "x" * 36)
        with room.database() as con:
            self.assertEqual(con.execute("SELECT count(*) FROM runs").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT count(*) FROM messages").fetchone()[0], 0)
        self.model.assert_not_called()

    def test_screen_improvement_reaches_the_fixed_screen_without_project_data_or_actions(self):
        actor=dict(screen="ERD",id="erd-agent",kind="screen",name="ERD 담당",duty="테이블 관계 설명")
        self.caps.roster.return_value.append(actor)
        index=room.request("GET",["api","manager"],{})
        self.assertEqual(index["representative"]["engine"],"Codex CLI")
        self.caps.project_index.return_value={"projects":[]}
        question="ERD화면이 전체적으로 erd diagram처럼 한눈에 보이는것에서 시작했으면 좋겠어."
        self.model.return_value={"tasks":[{"screen":"ERD","topic":"화면 개선","question":"ERD 첫 화면 개선 기준 검토"}]}
        self.model.side_effect=None
        self.ask.side_effect=None
        self.ask.return_value={"agent":actor["name"],"text":"첫 진입 시 전체 관계도를 맞춥니다."}
        run=self.wait(self.send(text=question)["id"],"completed")
        self.assertEqual([e.get("agentId") for e in run["events"] if e["kind"] in ("delegated","result")],
                         ["erd-agent","erd-agent"])
        self.assertIn("ERD 담당에게 요청을 전달",run["events"][-1]["text"])
        self.assertIn(self.ask.return_value["text"],run["events"][-1]["text"])
        self.assertTrue(self.ask.call_args.kwargs["data_only"])
        self.caps.snapshot.assert_not_called()
        self.caps.observed_targets.assert_not_called()
        self.caps.execute.assert_not_called()
        self.model.assert_called_once()

    def detail(self,sid=None):
        return room.request("GET",["api","manager","sessions",sid or self.session],{})

    def send(self,key="request-1",text="web 확인해줘",sid=None):
        return room.request("POST",["api","manager","sessions",sid or self.session,"messages"],dict(requestId=key,text=text))

    def confirm(self,run,approved=True,sid=None,**extra):
        return room.request("POST",["api","manager","sessions",sid or self.session,"confirm"],
                            dict(runId=run,approve=approved,**extra))

    def wait(self,ident,status):
        deadline = time.monotonic()+6
        while time.monotonic()<deadline:
            turn=next(r for r in self.detail()["runs"] if r["id"]==ident)
            if turn["status"]==status:
                return turn
            if turn["status"] in ("failed","interrupted") and turn["status"]!=status:
                self.fail(str(turn))
            time.sleep(.01)
        self.fail("Expected "+status+"; got "+str(turn))

    def test_tag_and_attachment_reach_only_the_selected_worker_and_survive_reopen(self):
        import base64
        import chat_attachments
        import chat_extras
        log=dict(self.caps.roster.return_value[1],kind="screen")
        self.caps.roster.return_value=[log]
        self.model.side_effect=lambda instruction,data,schema: (
            {"answer":"","tasks":[{"screen":"프로젝트","question":"다른 업무","topic":"정보"}]} if schema is room.PLAN
            else {"answer":"확인했습니다.","action":"","argsJson":"{}"})
        upload=chat_attachments.upload({"name":"note.txt","data":base64.b64encode(b"sapphire-102").decode()})
        payload={"text":"첨부를 봐줘","requestId":"tagged","mentions":[log["id"]],"attachmentIds":[upload["id"]]}
        with patch.object(chat_extras,"capabilities",self.caps):
            accepted=room.submit(self.session,payload)
            run=self.wait(accepted["id"],"completed")
        self.assertIn("sapphire-102",self.ask.call_args.args[2])
        self.assertEqual([e["agentId"] for e in run["events"] if e["kind"]=="delegated"],[log["id"]])
        message=self.detail()["messages"][0]
        self.assertEqual((message["attachments"][0]["name"],message["mentions"][0]["id"]),("note.txt",log["id"]))
        self.assertEqual(room.submit(self.session,payload)["id"],accepted["id"])
        with self.assertRaises(ValueError):
            room.submit(self.session,dict(payload,mentions=[]))
        with self.assertRaises(ValueError):
            chat_attachments.raw(upload["id"],"manager",self.new()["id"])

    def test_routes_to_fixed_agents_with_snapshots_and_durable_context(self):
        index = room.request("GET",["api","manager"],{})
        self.assertEqual(index["agents"],self.caps.roster())
        first=self.send()["id"]
        run=self.wait(first,"completed")
        self.assertEqual([e["kind"] for e in run["events"]],["queued","planning","delegated","result","delegated","result","completed"])
        reports=[(e["screen"],e["agentId"],e["text"]) for e in run["events"] if e["kind"]=="result"]
        self.assertEqual(reports,[("프로젝트","project-agent","프로젝트 보고"),("로그","log-agent","로그 보고")])
        self.assertEqual([m["runId"] for m in self.detail()["messages"]],[first,first])
        self.assertEqual(self.detail()["title"],"web 확인해줘")
        self.assertEqual(self.detail(self.new()["id"])["messages"],[])
        self.assertEqual(self.send()["id"],first)
        with self.assertRaisesRegex(ValueError,"식별자"):
            self.send(text="다른 요청")
        second=self.send("request-2","이전 결과 다시 확인")["id"];self.wait(second,"completed")
        self.assertEqual(self.ask.call_args.args[3],[])
        self.caps.execute.assert_not_called()

    def test_running_worker_owns_lease_during_simultaneous_retries(self):
        entered,release = threading.Event(),threading.Event()
        def wait_plan(*args):
            entered.set()
            release.wait(5)
            return self.plan(*args)
        self.model.side_effect=wait_plan
        try:
            first=self.send()["id"]
            self.assertTrue(entered.wait(2))
            with ThreadPoolExecutor(4) as pool:
                rows=list(pool.map(lambda _:self.send(),range(4)))
            self.assertEqual({r["id"] for r in rows},{first})
            self.assertEqual(self.detail()["runs"][0]["status"],"running")
            with self.assertRaisesRegex(ValueError,"진행 중"):
                self.send("other","또 확인")
        finally:
            release.set()
        self.wait(first,"completed")
        self.assertEqual(self.ask.call_count,2)

    def test_approval_binds_saved_args_and_executes_once(self):
        self.proposal=True
        first=self.send(text="web 이름을 새 이름으로 변경해줘")["id"]
        run=self.wait(first,"awaiting_confirmation")
        self.assertEqual(run["proposal"]["args"],{"project":"web","revision":2,"title":"새 이름"})
        self.caps.execute.assert_not_called()
        with self.assertRaises(ValueError):
            self.confirm(first,**{"args":{"title":"wrong"}})
        with self.assertRaises(ValueError):
            self.confirm(first,sid=self.new()["id"])
        with self.assertRaisesRegex(ValueError,"승인"):
            self.send("another","다른 질문")
        entered,release=threading.Event(),threading.Event()
        def execute(action,args):
            entered.set()
            release.wait(5)
            return {"title":"새 이름"}
        self.caps.execute.side_effect=execute
        try:
            with ThreadPoolExecutor(3) as pool:
                rows=list(pool.map(lambda _:self.confirm(first),range(3)))
            self.assertEqual({r["status"] for r in rows},{"applying"})
            self.assertTrue(entered.wait(2))
        finally:
            release.set()
        run=self.wait(first,"completed")
        self.assertEqual([e["kind"] for e in run["events"]][-3:],["proposal","applying","applied"])
        self.assertEqual(self.confirm(first)["status"],"completed")
        with self.assertRaises(ValueError):
            self.confirm(first,False)
        self.caps.execute.assert_called_once_with("rename_project",{"project":"web","revision":2,"title":"새 이름"})

    def test_decline_failure_and_unassigned_action(self):
        self.proposal=True
        first=self.send(text="web 이름 바꿔줘")["id"];self.wait(first,"awaiting_confirmation")
        self.assertEqual(self.confirm(first,False)["status"],"declined")
        self.assertEqual(self.confirm(first,False)["status"],"declined")
        self.targets=["로그"]
        self.ask.side_effect=lambda *a,**k:{"text":"기록이 있습니다."}
        second=self.send("second")["id"]
        self.assertIn("담당자",self.wait(second,"failed")["events"][-1]["text"])
        self.ask.side_effect=ValueError("소스 조회 실패")
        third=self.send("third")["id"]
        run=self.wait(third,"failed")
        self.assertTrue(any(e.get("screen")=="로그" and e["kind"]=="error" for e in run["events"]))
        self.caps.execute.assert_not_called()

    def test_old_proposal_expires_when_permission_is_toggled_off_and_on(self):
        import agent_permissions
        self.proposal=True
        ident=self.send(text="web 이름 변경")["id"]
        self.wait(ident,"awaiting_confirmation")
        for revision,enabled in enumerate((False,True)):
            agent_permissions.permission_request("office:representative",
                {"id":"manager.delegate","revision":revision,"enabled":enabled})
        self.confirm(ident)
        result=self.wait(ident,"failed")
        self.assertIn("권한이 변경", result["events"][-1]["text"])
        self.caps.execute.assert_not_called()

    def test_restart_does_not_reapply_uncertain_action(self):
        self.proposal=True
        ident=self.send(text="web 이름 변경")["id"];self.wait(ident,"awaiting_confirmation")
        with room.database() as con:
            con.execute("UPDATE runs SET status='applying',approved=1 WHERE id=?",(ident,))
        run=self.wait(ident,"interrupted")
        self.assertIn("변경 결과",run["events"][-1]["text"])
        self.assertEqual(self.confirm(ident)["status"],"interrupted")
        self.assertEqual(self.detail()["runs"][0]["events"],run["events"])
        self.caps.execute.assert_not_called()

    def test_parallel_project_employees_receive_only_their_project_and_retain_identity(self):
        actors=[dict(id="p-"+host,screen="project/"+host+"/app",name="앱 담당",kind="project",
                     host=host,project="app",title="앱",duty="자문") for host in ("mac","mini")]
        self.caps.roster.return_value=actors
        self.caps.project_index.return_value={"projects":[{"host":a["host"],"project":"app"} for a in actors]}
        self.caps.snapshot.side_effect=lambda screen,q,**kwargs:{"evidence":screen.split("/")[1]+"-only"}
        meet=threading.Barrier(2)
        selected=list(actors)
        def consultant(instruction,data,schema):
            if schema is room.PLAN:
                return {"answer":"","tasks":[{"screen":a["screen"],"question":"이 프로젝트의 Git 상태를 요약",
                                               "topic":"Git","afterPrevious":False} for a in selected]}
            if schema is room.REPORT:
                host=data["호스트"]
                self.assertIn(host+"-only",data["자료"])
                other="mini" if host=="mac" else "mac"
                self.assertNotIn(other+"-only",json.dumps(data,ensure_ascii=False))
                if len(selected)==2:
                    meet.wait(timeout=3)
                else:
                    self.assertIn(host+"-only",str(data["이전 보고"]))
                return {"answer":host+"-only 보고"}
            self.assertEqual(schema,room.SUMMARY)
            self.assertEqual([r["screen"] for r in data["results"]],[a["screen"] for a in selected])
            return {"answer":"두 담당자의 확인 결과입니다.","action":"","argsJson":"{}"}
        self.model.side_effect=consultant
        turn=self.wait(self.send(text="mac과 mini의 app 프로젝트 Git 상태를 각각 비교해줘")["id"],"completed")
        actual=[(e["kind"],e.get("agentId")) for e in turn["events"]]
        self.assertEqual({actor for kind,actor in actual if kind=="result"},{"p-mac","p-mini"})
        self.assertEqual([kind for kind,actor in actual][:4],["queued","planning","delegated","delegated"])
        self.assertEqual(self.detail()["messages"][-1]["agent"],"공방 대표")
        self.caps.project_index.assert_called_once()
        self.ask.assert_not_called()
        selected.pop()
        self.wait(self.send("again","이어서 검토")["id"],"completed")

    def test_all_project_reports_cover_inventory_even_if_plan_selects_one(self):
        projects=[{"host":"mac","project":"sample"+str(i)} for i in range(10)]
        actors=[dict(p,id=p["project"],screen="project/mac/"+p["project"],kind="project",name=p["project"],duty="개발")
                for p in projects]
        self.caps.project_index.return_value={"projects":projects}
        self.caps.roster.return_value=actors
        def model(instruction,data,schema):
            if schema is room.PLAN:
                return {"answer":"","tasks":[{"screen":actors[0]["screen"],"topic":"Git","question":"Git 상태를 보고해줘"}]}
            return {"answer":"조회 결과","action":"","argsJson":"{}"}
        self.model.side_effect=model
        result=self.wait(self.send(text="모든 프로젝트의 Git 상태를 각각 보고해줘")["id"],"completed")
        self.assertEqual({e["agentId"] for e in result["events"] if e["kind"]=="result"},
                         {a["id"] for a in actors})

    def test_proposal_attaches_owner_catalog_name(self):
        self.caps.proposal_target.return_value="검토 도우미"
        specs=[{"action":"update_agent_duty","screen":"에이전트","args":{"id":"ID","revision":"현재","duty":"역할"}}]
        args={"id":"test-id","revision":"rev-1","duty":"review"}
        target={"action":"update_agent_duty","id":"test-id","revision":"rev-1"}
        p=room.proposal_of({"action":"update_agent_duty","argsJson":json.dumps(args)},specs,
                           [{"screen":"에이전트","kind":"screen","actor":"a","event":3,"targets":[target]}])
        self.assertEqual(p["targetName"],"검토 도우미")
        self.assertEqual(p["args"],args)
        self.caps.proposal_target.assert_called_once_with(p["action"],args)

    def projects(self):
        configured=patch.dict(os.environ,GONGBANG_PROJECT_ALIASES='{"atlas":["아틀라스"]}')
        configured.start()
        self.addCleanup(configured.stop)
        projects=[{"project":x,"title":x.capitalize(),"host":"mac"} for x in ("atlas","other")]
        actors=[{"id":"id-"+p["project"],"kind":"project","screen":"project/mac/"+p["project"],"host":"mac",
                 "project":p["project"],"name":p["title"]+" 담당","duty":"프로젝트 자문"} for p in projects]
        self.caps.roster.return_value+=actors
        self.caps.project_index.return_value={"projects":projects}
        return actors

    def test_owner_directed_korean_alias_cannot_be_reassigned_or_expand(self):
        people=self.projects()
        self.targets=["로그"]
        first=self.send(text="아틀라스 에이전트가 내 PC 문서를 열어줘")["id"]
        self.assertIn("넘길 수 없습니다",self.wait(first,"failed")["events"][-1]["text"])
        self.caps.snapshot.assert_not_called()
        self.targets=[people[1]["screen"]]
        second=self.send("b","아틀라스 전체 로그를 요약해줘")["id"]
        self.assertIn("지정한 프로젝트",self.wait(second,"failed")["events"][-1]["text"])
        self.caps.snapshot.assert_not_called()

    def test_ambiguous_workshop_name_needs_project_qualifier(self):
        projects=[{"host":"mac","project":"gongbang","title":"공방"},{"host":"mac","project":"atlas"}]
        for text in ("공방 전체 프로젝트","공방 대표","공방 도구"):
            self.assertFalse(room.mentioned_projects(text,projects))
        self.assertEqual(room.mentioned_projects("Atlas와 공방 프로젝트",projects),
                         {("mac","gongbang"),("mac","atlas")})

    def test_korean_alias_receives_legitimate_single_project_topic(self):
        people=self.projects()
        def answer(instruction,data,schema):
            if schema is room.PLAN:
                self.assertNotIn(people[1]["screen"],[a["screen"] for a in data["agents"]])
                return {"tasks":[{"screen":people[0]["screen"],"topic":"로그","question":"이 프로젝트 전체 로그 설명"}]}
            if schema is room.REPORT:
                return {"answer":"확인한 로그 요약"}
            return {"answer":"아틀라스 로그 요약","action":"","argsJson":"{}"}
        self.model.side_effect=answer
        self.wait(self.send(text="아틀라스 담당에게 전체 로그를 물어봐")["id"],"completed")
        idx=self.caps.snapshot.call_args.kwargs["index"]
        self.assertEqual([p["project"] for p in idx["projects"]],["atlas"])

    def test_followup_uses_last_completed_report_across_failures_direct_replies_and_rooms(self):
        people=self.projects()
        actor=people[0]
        original="Atlas 개발 항목이 얼마나 남았지?"
        report="등록 정보만 조회해서 계획 문서와 최근 변경 이력을 확인하지 못했습니다."
        def planner(instruction,data,schema):
            if schema is room.PLAN:
                if data["question"]==original:
                    return {"tasks":[{"screen":actor["screen"],"topic":"정보","question":"등록 상태 확인"}]}
                if data["question"]=="실패 재현":
                    raise ValueError("임시 오류")
                if data["question"]=="other 프로젝트 확인":
                    self.assertEqual(data["history"],[])
                elif data["question"]=="처음 질문":
                    self.assertFalse(data["history"] or data["previousAssignments"])
                else:
                    self.assertIn(report,str(data["history"]))
                    self.assertNotIn("임시 오류",str(data["history"]))
                    self.assertEqual(data["previousAssignments"][0][:2],[actor["screen"],"정보"])
                    self.assertNotIn(people[1],data["agents"])
                return {"tasks":[],"answer":"이전 보고를 설명합니다."}
            if schema is room.REPORT:
                return {"answer":report}
            return {"answer":report,"action":"","argsJson":"{}"}
        self.model.side_effect=planner
        def send(key,text):
            return self.wait(self.send(key,text)["id"],"completed")
        send("before",original)
        self.wait(self.send("failure","실패 재현")["id"],"failed")
        follow=send("after","왜 제공되지 않는데?")
        self.assertEqual([e["kind"] for e in follow["events"]],["queued","planning","completed"])
        send("more","그게 어떤 의미야?")
        send("switch","other 프로젝트 확인")
        self.session=self.new()["id"]
        send("new","처음 질문")
        self.caps.execute.assert_not_called()

    def test_unseen_targets_read_request_and_old_or_stale_proposals(self):
        self.proposal=True
        ident=self.send(text="web 상태만 알려줘")["id"]
        self.assertIn("이번 요청",self.wait(ident,"failed")["events"][-1]["text"])
        self.project["project"]="other"
        ident=self.send("wrong","web 이름 변경")["id"]
        self.assertIn("확인한 대상",self.wait(ident,"failed")["events"][-1]["text"])
        self.project["project"]="web"
        ident=self.send("stale","web 이름 변경")["id"];self.wait(ident,"awaiting_confirmation")
        self.project["revision"]=3
        self.confirm(ident);self.wait(ident,"failed")
        self.project["revision"]=2
        ident=self.send("old","web 이름 변경")["id"];turn=self.wait(ident,"awaiting_confirmation")
        proposal=turn["proposal"]
        del proposal["authority"]
        with room.database() as con:
            con.execute("UPDATE runs SET proposal=? WHERE id=?",(json.dumps(proposal),ident))
        self.confirm(ident)
        self.assertIn("이전 제안",self.wait(ident,"failed")["events"][-1]["text"])
        self.caps.execute.assert_not_called()

    def test_dependent_consult_receives_only_reports_from_same_authorized_project(self):
        a,b=self.projects()
        def answer(instruction,data,schema):
            if schema is room.PLAN:
                return {"tasks":[{"screen":x["screen"],"question":q,"topic":"Git","afterPrevious":dep}
                                 for x,q,dep in [(a,"첫 확인",False),(b,"별도 확인",False),(a,"후속 확인",True)]]}
            if schema is room.REPORT:
                deps=data["같은 프로젝트의 선행 보고"]
                if data["업무"]=="후속 확인":
                    self.assertEqual([d["보고"] for d in deps],["atlas 전용"])
                else:
                    self.assertFalse(deps)
                self.assertNotIn("other 전용",json.dumps(data,ensure_ascii=False))
                return {"answer": data["프로젝트"]+" 전용"}
            return {"answer":"비교","action":"","argsJson":"{}"}
        self.model.side_effect=answer
        self.wait(self.send(text="아틀라스와 other 프로젝트의 Git을 각각 확인하고 비교해 줘")["id"],"completed")

    def test_sensitive_report_is_never_forwarded_or_saved_as_result(self):
        self.targets=["프로젝트"]
        self.ask.side_effect=None
        self.ask.return_value={"agent":"프로젝트 담당","text":"ghp_"+"x"*36}
        ident=self.send()["id"]
        self.assertNotIn("result",[e["kind"] for e in self.wait(ident,"failed")["events"]])
        self.assertEqual(self.model.call_count,1)
