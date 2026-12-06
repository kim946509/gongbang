"""Use the studio gateway and a disposable, previously-created personal workspace."""
import http.client
import importlib.util
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


LIVE = Path(__file__).resolve().parents[1] / "live"
sys.path.insert(0, str(LIVE))


class PersonalChatManagement(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with sqlite3.connect(Path(temp.name) / "studio.sqlite") as con:
            con.execute("CREATE TABLE chats(id TEXT PRIMARY KEY, title TEXT, role TEXT)")
            con.execute("INSERT INTO chats VALUES ('keep','기존 대화','일반')")
            con.execute("CREATE TABLE messages(id INTEGER PRIMARY KEY,chat TEXT,role TEXT,body TEXT)")
            con.execute("INSERT INTO messages(chat,role,body) VALUES('keep','assistant','기존 답변')")
        spec = importlib.util.spec_from_file_location("personal_fixture", LIVE / "server.py")
        self.gateway = importlib.util.module_from_spec(spec)
        env=patch.dict(os.environ, GONGBANG_DATA=temp.name, GONGBANG_ORIGIN="https://studio.test", GONGBANG_OWNER="test")
        env.start()
        self.addCleanup(env.stop)
        spec.loader.exec_module(self.gateway)

    def request(self, path, body=None):
        client, server = socket.socketpair()
        def serve():
            with server:
                self.gateway.Handler(server, ("local", 0), None)
        worker = threading.Thread(target=serve)
        worker.start()
        try:
            conn = http.client.HTTPConnection("studio.test")
            conn.sock = client
            conn.request("GET" if body is None else "POST", "/api/chats"+path,
                         body=None if body is None else json.dumps(body),
                         headers={"Host":"studio.test", "Origin":"https://studio.test",
                                  "Tailscale-User-Login":"test", "Content-Type":"application/json", "Connection":"close"})
            reply = conn.getresponse()
            return reply.status, json.load(reply)
        finally:
            client.close()
            worker.join(5)

    def wait_state(self,path,status):
        until=time.monotonic()+3
        while time.monotonic()<until:
            response,doc=self.request(path)
            self.assertEqual(response,200)
            if doc["turn"]["status"]==status:return doc
            time.sleep(.02)
        self.fail("reply state "+status)

    def test_async_receipt_duplicate_role_and_deleted_chat(self):
        path="/"+("a"*32)+"/turns"
        started=threading.Event();finish=threading.Event()
        body=dict(requestId="token-1",text="출처 찾아줘",createRole="자동",expectedRole="자동")
        def answer(role,msg,history,address,**options):
            self.assertEqual((role,history,address),("웹 조사",[],""))
            started.set();self.assertTrue(finish.wait(4));return "출처 https://example.org"
        with patch("research.research",side_effect=answer) as engine:
            self.assertEqual(self.request(path,body)[0],202)
            self.assertTrue(started.wait(2))
            self.assertEqual(self.request(path,body)[0],202)
            self.assertEqual(self.request(path,dict(body,text="충돌"))[0],400)
            snapshot=self.request(path)[1]
            self.assertEqual(snapshot["messages"],[["user",body["text"],None]])
            self.assertEqual(snapshot["turn"]["status"],"running")
            room=path.rsplit("/",1)[0]
            self.request(room+"/role",dict(role="일반"))
            self.assertEqual(self.request(path,dict(requestId="another",text="겹치는 질문"))[0],400)
            finish.set()
            done=self.wait_state(path,"completed")
            self.assertEqual(done["role"],"일반")
            self.assertEqual(done["messages"][1][1],"출처 https://example.org")
            self.assertEqual(done["messages"][1][2]["name"],"웹 조사")
            self.assertEqual(self.request(path,body)[1]["status"],"completed")
            self.assertEqual(engine.call_count,1)
        self.assertEqual(self.request(room+"/delete",{})[0],200)
        self.assertEqual(self.request(path,body)[0],400)
        self.assertEqual(self.request(room)[0],404)

    def test_personal_roles_answer_general_questions_without_a_classification_call(self):
        def engine(prompt,env,directory,native_id,*,web=False,schema=None,**kw):
            self.assertTrue(web)
            self.assertIn("계절",prompt)
            return (json.dumps({"answer":"계절 설명","sources":["https://example.org/science"]})
                    if schema else "계절 설명"),"fixture"
        with patch("codex_session.run_session",side_effect=engine) as run:
            for role in ("문서 작성","상품 비교","웹 조사"):
                path="/"+self.request("",{"role":role})[1]["id"]
                receipt=self.request(path+"/turns",{"text":"계절이 생기는 이유는?","requestId":role.encode().hex()})
                self.assertEqual(receipt[0],202)
                state=self.wait_state(path+"/turns","completed")
                self.assertIn("계절 설명",state["messages"][-1][1])
                self.assertEqual(state["messages"][-1][2]["name"],role)
                self.assertFalse(state["messages"][-1][2]["automatic"])
        self.assertEqual(run.call_count,3)

    def test_native_personal_web_and_plain_routes_share_only_the_matching_room(self):
        calls=[]
        def engine(prompt,env,directory,native_id,*,web=False,schema=None,require_search=True):
            calls.append((prompt,native_id,web,schema))
            self.assertTrue(web)
            if not require_search:
                self.assertIsNone(schema)
                return "일반 답변","plain-session"
            sources=["http://example.org/"] if len(calls)==2 else ["https://example.org/"]
            return json.dumps({"answer":"공개 조사 결과","sources":sources}),"web-session"

        path="/"+("f"*32)
        def send(token,text,**other):
            self.assertEqual(self.request(path+"/turns",dict(requestId=token,text=text,**other))[0],202)
        with patch.dict(os.environ,CODEX_HOME=str(self.gateway.DATA/"test-auth")), \
                patch("codex_session.run_session",side_effect=engine):
            send("r1","첫 공개 조사",createRole="웹 조사")
            self.assertIn("https://example.org/",self.wait_state(path+"/turns","completed")["messages"][-1][1])
            send("r2","두 번째 조사")
            self.assertIn("출처",self.wait_state(path+"/turns","failed")["turn"]["error"])
            send("r2","두 번째 조사",retry=True)
            self.wait_state(path+"/turns","completed")
            self.request(path+"/workspace",{"revision":0,"address":"https://example.org/public"})
            send("r3","다른 공개 자료")
            self.wait_state(path+"/turns","completed")
            self.assertEqual([r[1] for r in calls],[None,"web-session","web-session","web-session"])
            self.assertTrue(all(web and schema["required"]==["answer","sources"] for _,_,web,schema in calls))
            self.assertNotIn("이전 대화",json.loads(calls[1][0]))
            self.assertNotIn("참고 주소",json.loads(calls[1][0]))
            self.assertEqual(json.loads(calls[3][0])["참고 주소"],"https://example.org/public")
            self.assertEqual(self.request(path+"/role",{"role":"일반"})[0],200)
            send("p1","일반 질문")
            self.wait_state(path+"/turns","completed")
            send("p2","이어서")
            self.wait_state(path+"/turns","completed")
            self.assertEqual([r[1] for r in calls[-2:]],[None,"plain-session"])
            self.assertEqual(json.loads(calls[-2][0])["이전 대화"],[])
            self.assertEqual(calls[-1][0],"이어서")
            self.assertTrue(all(web for _,_,web,_ in calls[-2:]))

    def test_auto_research_and_development_resume_one_actual_adapter_room(self):
        calls=[]
        def engine(prompt,env,directory,native_id,*,web=False,schema=None,**kw):
            calls.append((native_id,schema is not None))
            return (json.dumps({"answer":"근거","sources":["https://example.org"]})
                    if schema else "답변"),"auto-thread"
        with patch("codex_session.run_session",side_effect=engine):
            path="/"+self.request("",{"role":"자동"})[1]["id"]+"/turns"
            for n,msg in enumerate(("함수를 설명해줘","공식 출처를 찾아줘","소스 코드 검토해줘")):
                self.assertEqual(self.request(path,{"text":msg,"requestId":"auto-role-"+str(n)})[0],202)
                self.wait_state(path,"completed")
        self.assertEqual(calls,[(None,False),("auto-thread",True),("auto-thread",False)])

    def test_native_generations_and_deletion_while_model_works(self):
        runs=[]
        entered,release=threading.Event(),threading.Event()
        def reply(question,role,effective,history,address,room):
            def invoke(prompt,directory,native_id):
                runs.append((room.generation,list(history),native_id,prompt))
                if question=="느린 작업":
                    entered.set()
                    self.assertTrue(release.wait(4))
                return "저장한 답변","native-"+str(room.generation)
            answer=room.reply("Codex CLI",{"role":role},history,
                              lambda rows:json.dumps(rows,ensure_ascii=False),invoke,followup=lambda changed:question)
            return answer,{"name":effective,"engine":"Codex CLI"}
        path="/keep/turns"
        def send(token,question):
            self.assertEqual(self.request(path,dict(requestId=token,text=question))[0],202)
            return self.wait_state(path,"completed")
        with patch.object(self.gateway.personal_jobs,"answer",side_effect=reply):
            send("first","첫 질문")
            send("second","둘째 질문")
            self.assertEqual([r[2] for r in runs],[None,"native-0"])
            self.assertEqual(runs[-1][3],"둘째 질문")
            for role in ("개발","일반"):
                self.assertEqual(self.request("/keep/role",{"role":role})[0],200)
            send("third","새 세션")
            self.assertEqual(runs[-1][:3],(2,[],None))
            self.request("/keep/role",{"role":"자동"})
            send("role1","소스 코드 검토")
            send("role2","공식 출처를 찾아줘")
            send("role3","소스 코드 검토")
            self.assertEqual([r[0] for r in runs[-3:]],[3,3,3])
            self.assertEqual([r[2] for r in runs[-3:]],[None,"native-3","native-3"])
            self.assertEqual(self.request(path,dict(requestId="slow",text="느린 작업"))[0],202)
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(self.request("/keep/delete",{})[0],200)
                self.assertEqual(self.request("/keep/delete",{})[0],200)
            finally:release.set()
            limit=time.monotonic()+4
            while time.monotonic()<limit and (self.gateway.personal_jobs.workers or
                    any((self.gateway.DATA/"engine-rooms").iterdir())):
                time.sleep(.025)
            self.assertFalse(self.gateway.personal_jobs.workers)
            self.assertFalse(list((self.gateway.DATA/"engine-rooms").iterdir()))
            self.assertEqual(self.request("/keep")[0],404)

    def test_editing_custom_agent_engine_cannot_reopen_its_previous_native_generation(self):
        import catalog_live as catalog
        agent=catalog.new_agent("작가","글을 씁니다.","dialogue","Codex CLI")
        with catalog.database() as con:catalog.put(con,"agents",agent)
        selected="agent/"+agent["id"]
        path="/"+self.request("",{"role":selected})[1]["id"]+"/turns"
        calls=[]
        def answer(screen,question,context,history,*,agent_id,room):
            calls.append((room.generation,history))
            return {"text":"답변","agent":agent["name"],"engine":agent["engine"]}
        with patch("assistant_chat.ask",side_effect=answer):
            for i,engine in enumerate(("Codex CLI","Claude Code","Codex CLI")):
                agent["engine"]=engine
                with catalog.database() as con:catalog.put(con,"agents",agent)
                self.assertEqual(self.request(path,dict(requestId="p"+str(i),text="글쓰기 "+str(i)))[0],202)
                self.wait_state(path,"completed")
        self.assertEqual(calls,[(0,[]),(1,[]),(2,[])])

    def test_migrate_old_turns_by_recorded_role_and_effective_assignment(self):
        import personal_turns
        with sqlite3.connect(":memory:") as con:
            con.execute("CREATE TABLE chats(id TEXT PRIMARY KEY, role TEXT)")
            con.execute("INSERT INTO chats VALUES('old','일반')")
            con.execute("""CREATE TABLE personal_turns(token TEXT PRIMARY KEY,chat TEXT,question INTEGER,answer INTEGER,
                        role TEXT,effective TEXT,address TEXT,status TEXT,error TEXT)""")
            rows=[("one",1,"자동","웹 조사"),("two",3,"자동","웹 조사"),("three",5,"자동","상품 비교"),("four",7,"자동","웹 조사")]
            con.executemany("INSERT INTO personal_turns VALUES(?,'old',?,NULL,?,?,'','failed','')",rows)
            personal_turns.initialize(con)
            personal_turns.initialize(con)
            self.assertEqual(list(con.execute("SELECT generation FROM personal_turns ORDER BY question")),[(0,),(0,),(1,),(2,)])
            self.assertEqual(con.execute("SELECT room_generation FROM chats").fetchone(),(3,))

    def test_secret_is_not_saved_in_new_personal_chat(self):
        path = "/" + "e" * 32
        secret = "ghp_" + "a" * 36
        with patch.object(self.gateway.personal_jobs, "schedule") as schedule:
            status, result = self.request(path + "/turns", dict(requestId="s", text=secret, createRole="일반"))
            self.assertEqual(status, 400)
            self.assertEqual(result["code"], "sensitive_input")
            self.assertNotIn(secret, str(result))
            schedule.assert_not_called()
        self.assertEqual(self.request(path)[0], 404)

    def test_failed_retry_and_recover_after_restart(self):
        jobs=self.gateway.personal_jobs
        body=dict(requestId="retry",text="질문")
        def generate(*_):
            raise ValueError("테스트 실패")
        with patch.object(jobs,"answer",side_effect=generate):
            self.assertEqual(self.request("/keep/turns",body)[0],202)
            failed=self.wait_state("/keep/turns","failed")
            self.assertEqual(failed["turn"]["error"],"테스트 실패")
            self.assertEqual(self.request("/keep/turns",body)[1]["status"],"failed")
        with patch.object(jobs,"answer",return_value=("완료",{"name":"일반"})) as model:
            self.assertEqual(self.request("/keep/turns",dict(body,retry=True))[0],202)
            done=self.wait_state("/keep/turns","completed")
            self.assertEqual([m[1] for m in done["messages"]],["기존 답변","질문","완료"])
            self.assertEqual(model.call_count,1)
            jobs.accept("keep",dict(requestId="restart",text="중단될 질문"))
            with self.gateway.db() as con:
                con.execute("UPDATE personal_turns SET status='running' WHERE token='restart'")
            jobs.resume()
            self.assertIn("재시작",self.wait_state("/keep/turns","failed")["turn"]["error"])
            self.assertEqual(model.call_count,1)
            jobs.accept("keep",dict(requestId="queued",text="대기 중이던 질문"))
            jobs.resume()
            self.assertEqual(self.wait_state("/keep/turns","completed")["messages"][-1][1],"완료")
            self.assertEqual(model.call_count,2)

    def test_rename_delete_and_late_reply(self):
        with self.gateway.db() as con:
            con.execute("INSERT INTO messages(chat,role,body) VALUES('screen-foreign','user','화면 질문')")
        self.assertEqual(self.request("/screen-foreign/delete",{})[0],400)
        with self.gateway.db() as con:
            self.assertEqual(con.execute("SELECT body FROM messages WHERE chat='screen-foreign'").fetchone()[0],"화면 질문")
        _, created = self.request("", {"role":"웹 조사"})
        chat = created["id"]
        path = "/" + chat
        self.assertEqual(self.request(path+"/rename", {"title":"   "})[0], 400)
        self.assertEqual(self.request(path+"/rename", {"title":" 새 대화 "}), (200, {"title":"새 대화"}))
        with patch("research.research", return_value="응답"):
            self.assertEqual(self.request(path, {"text":"첫 질문"})[1]["title"], "새 대화")
        self.assertEqual(self.request(path+"/workspace", {"notes":"작업 기록","address":"","revision":0})[0], 200)
        self.assertEqual(self.request(path+"/rename", {"title":"운영 책"})[0], 200)
        self.assertEqual(self.request("")[1][0]["title"], "운영 책")
        def delete_during_reply(*_, **options):
            self.assertEqual(self.request(path+"/delete", {})[0], 200)
            return "뒤늦은 답변"
        with patch("research.research", side_effect=delete_during_reply):
            self.assertGreaterEqual(self.request(path, {"text":"추가 질문"})[0], 400)
        self.assertEqual(self.request(path)[0], 404)
        self.assertEqual([c["id"] for c in self.request("")[1]], ["keep"])
        with self.gateway.db() as con:
            for table in ("chat_roles", "messages", "chat_workspace"):
                self.assertEqual(con.execute(f"SELECT COUNT(*) FROM {table} WHERE chat=?", (chat,)).fetchone()[0], 0)

    def test_dispatch_attribution_history_and_change_mid_reply(self):
        import catalog_live as catalog
        self.assertEqual(self.request("/keep?with=responder")[1], [["assistant","기존 답변",None]])
        self.assertEqual(self.request("/keep")[1], [["assistant","기존 답변"]])
        with catalog.database() as con:
            system=catalog.system_agents(con)["도구"]
            worker=next(a["id"] for a in catalog.records(con,"agents") if a["type"]=="worker")
            custom=catalog.new_agent("내 편집자","초안을 편집합니다.","dialogue","Hermes")
            catalog.put(con,"agents",custom)
        path="/"+self.request("",{"role":"자동"})[1]["id"]
        self.assertEqual(self.request("",{"role":"agent/"+system})[0],400)
        self.assertEqual(self.request(path+"/role",{"role":"agent/"+system})[0],400)
        self.assertEqual(self.request("",{"role":"agent/"+worker})[0],201)
        selected="agent/"+custom["id"]
        def switching(role, question, history, address, **options):
            self.assertEqual((role,history),("웹 조사",[]))
            self.assertEqual(self.request(path+"/role",{"role":selected})[0],200)
            self.assertEqual(self.request(path,{"text":"겹치는 질문"})[0],400)
            return "조회 결과"
        with patch("research.research",side_effect=switching):
            reply=self.request(path,{"text":"출처를 찾아줘","expectedRole":"자동"})[1]
        auto={"name":"웹 조사","engine":"Codex CLI","automatic":True}
        self.assertEqual(reply["responder"],auto)
        self.assertEqual(self.request(path,{"text":"이전 창","expectedRole":"자동"})[0],400)
        with patch("assistant_chat.ask",return_value={"text":"편집 결과","agent":"내 편집자","engine":"Hermes"}) as ask:
            result=self.request(path,{"text":"그 결과를 이어서","expectedRole":selected})[1]
            self.assertEqual(ask.call_args.args[3],[])
            self.assertEqual(ask.call_args.kwargs["room"].generation,1)
            self.assertEqual(ask.call_args.kwargs["agent_id"],custom["id"])
        self.assertEqual(result["responder"],{"automatic":False,"name":"내 편집자","engine":"Hermes"})
        with catalog.database() as con:
            catalog.put(con,"agents",dict(custom,name="수정한 이름"))
        history=self.request(path+"?with=responder")[1]
        self.assertEqual([item[2] for item in history],[None,auto,None,result["responder"]])
