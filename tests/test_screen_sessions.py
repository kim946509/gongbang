from contextlib import closing
import hashlib
import json
from pathlib import Path
import select
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import time
from threading import Event, Thread
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import screen_chat


class ScreenSessions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name)/"studio.sqlite"
        self.scope = {"screen":"Git","scope":"mac/a/git"}
        self.calls = []
        with closing(self.db()) as con, con:
            con.execute("CREATE TABLE messages(id INTEGER PRIMARY KEY, chat TEXT, role TEXT, body TEXT)")
            screen_chat.initialize(con)

    def db(self):
        return sqlite3.connect(self.file)

    def ask(self, screen, question, context, history):
        self.calls.append((question,history))
        return {"agent":"Git 에이전트", "text":"답변 "+question}

    def request(self, **body):
        return screen_chat.request({**self.scope,**body},self.db,self.ask)

    def test_general_question_uses_registered_screen_and_bound_project(self):
        import assistant_chat
        def native(prompt, folder, native_id):
            data=json.loads(prompt)
            self.assertEqual(data["프로젝트"],"mac/a")
            self.assertEqual(data["질문"],"계절이 생기는 이유는?")
            self.assertIsNone(native_id)
            return "계절 설명","native-turn"
        with patch.dict("os.environ",GONGBANG_DATA=str(self.file.parent)), \
                patch.object(assistant_chat,"chat_problem",return_value=""),patch.object(assistant_chat,"engine_status",return_value={}), \
                patch("hermes_session.prepare_session",return_value=("profile",native)) as runner:
            response=screen_chat.request(dict(self.scope,text="계절이 생기는 이유는?",context="화면 자료",
                                               project="other",role="다른 역할"),self.db)
            self.assertEqual(response["text"],"계절 설명")
            self.assertEqual(self.request(action="history")[-1],("assistant","계절 설명"))
            with self.assertRaisesRegex(ValueError,"프로젝트를 다시"):
                screen_chat.request(dict(self.scope,scope="mac/a/deploy",text="설명"),self.db)
            with self.assertRaises(ValueError):
                screen_chat.request(dict(self.scope,scope="mac/b/git",session=response["session"],text="설명"),self.db)
            runner.assert_called_once()

    def test_known_key_in_editor_context_is_rejected_before_persistence(self):
        with self.assertRaisesRegex(ValueError, "인증 정보"):
            self.request(action="submit", text="이 파일 설명해 줘", context="ghp_" + "a" * 36)
        self.assertFalse(self.calls)
        with closing(self.db()) as con:
            for table in ("screen_requests", "messages", "screen_sessions"):
                self.assertEqual(con.execute("SELECT count(*) FROM " + table).fetchone()[0], 0)

    def test_adopts_existing_history_in_place_and_recalls_selected_chat(self):
        legacy = "screen-"+hashlib.sha256(json.dumps(["Git","mac/a/git"]).encode()).hexdigest()
        with closing(self.db()) as con, con:
            con.executemany("INSERT INTO messages(chat,role,body) VALUES(?,?,?)",
                            [(legacy,"user","기존 질문"),(legacy,"assistant","기존 답변")])
        self.assertEqual(self.request(action="sessions"),{"active":legacy,"sessions":[{"id":legacy,"title":"기존 질문"}]})
        new = self.request(action="new")["active"]
        self.assertNotEqual(new,legacy)
        self.assertEqual(self.request(action="history",session=new),[])
        self.request(session=new,text="새 주제")
        self.assertEqual(self.calls[-1][1],[])
        result = self.request(action="open",session=legacy)
        self.assertEqual(result["active"],legacy)
        self.assertEqual(self.request(action="history"),[("user","기존 질문"),("assistant","기존 답변")])
        self.assertEqual(self.request(action="sessions")["active"],legacy)

    def test_no_opening_other_scope_or_leaking_history(self):
        self.assertIsNone(self.request(action="sessions")["active"])
        start=self.request(text="과거").get("session")
        for other in ({"scope":"mac/b/git"},{"scope":"mini/a/git"},{"screen":"배포"}):
            self.assertEqual(self.request(action="sessions",**other)["sessions"],[])
            for action in ("history","snapshot","open","submit","send"):
                with self.subTest(other=other,action=action), self.assertRaises(ValueError):
                    self.request(action=action, session=start, text="분리", **other)
        for i in range(9):
            self.request(session=start,text=str(i))
        self.assertEqual(len(self.calls[-1][1]),8)
        self.assertEqual(len(self.request(action="history",session=start)),20)

    def test_two_tabs_starting_on_blank_screen_open_separate_topics(self):
        one=self.request(text="첫 창",session=None,requestId="one")
        two=self.request(text="두 번째 창",session=None,requestId="two")
        self.assertNotEqual(one["session"],two["session"])
        self.assertEqual(self.calls[-1][1],[])
        self.assertEqual(self.request(text="첫 창",session=None,requestId="one"),one)

    def test_duplicate_send_after_switch_returns_original_response(self):
        old=self.request(text="첫 질문",requestId="first")
        new=self.request(action="new")["active"]
        self.assertEqual(self.request(text="첫 질문",requestId="first"),old)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.request(action="sessions")["active"],new)
        with self.assertRaises(ValueError):
            self.request(text="다른 질문",requestId="first")
        with self.assertRaises(ValueError):
            self.request(text="첫 질문",session=new,requestId="first")
        self.assertEqual(len(self.request(action="history",session=old["session"])),2)

    def test_in_flight_answer_stays_in_original_conversation(self):
        old=self.request(action="new")["active"]
        entered, release=Event(),Event()
        result=[]
        def slow(*args):
            entered.set()
            self.assertTrue(release.wait(4))
            return self.ask(*args)
        thread=Thread(target=lambda:result.append(screen_chat.request(
            dict(self.scope,text="기다려",session=old,requestId="slow"),self.db,slow)))
        thread.start()
        try:
            self.assertTrue(entered.wait(3))
            with self.assertRaisesRegex(ValueError,"작성 중"):
                self.request(session=old,text="같은 대화",requestId="after")
            new=self.request(action="new")["active"]
            self.assertNotEqual(new,old)
            self.request(session=new,text="병렬 작업")
        finally:
            release.set()
            thread.join(5)
        self.assertEqual(result[0]["session"],old)
        self.assertEqual(self.request(action="sessions")["active"],new)
        self.request(session=old,text="같은 대화",requestId="after")
        self.assertEqual(self.calls[-1][1][0],("user","기다려"))

    def test_model_failure_can_be_retried_without_extra_messages(self):
        def fail(*args):
            raise ValueError("실행 오류")
        body=dict(self.scope,text="다시",requestId="stable")
        with self.assertRaisesRegex(ValueError,"실행 오류"):
            screen_chat.request(body,self.db,fail)
        self.assertEqual(self.request(action="history"),[("user","다시")])
        self.request(text="다시",requestId="stable")
        self.assertEqual(len(self.request(action="history")),2)

    def wait_for_turn(self, session):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = self.request(action="snapshot", session=session)
            if not result["pending"]:
                return result
            time.sleep(0.01)
        self.fail("화면 채팅 응답이 완료되지 않았습니다.")

    def test_async_turn_survives_navigation_and_duplicate_submissions(self):
        entered, release = Event(), Event()
        body = dict(self.scope, action="submit", text="같은 문장", requestId="first", session=None)
        def slow(*args):
            entered.set()
            self.assertTrue(release.wait(5))
            return self.ask(*args)
        snapshot = self.request(action="snapshot")
        self.assertEqual(snapshot, {"session":None, "messages":[], "answers":[], "failure":None, "pending":None})
        receipt = screen_chat.request(body, self.db, slow)
        session = receipt["session"]
        try:
            self.assertTrue(entered.wait(3))
            self.assertEqual(receipt, {"session":session, "requestId":"first", "status":"pending"})
            self.assertEqual(screen_chat.request(body, self.db, slow), receipt)
            self.assertEqual(screen_chat.request(dict(body, retry=True), self.db, slow), receipt)
            with self.assertRaisesRegex(ValueError,"작성 중"):
                self.request(action="submit",text="다른 질문",requestId="second",session=session)
            other = self.request(action="new")["active"]
            self.request(text="다른 대화", session=other)
            snapshot = self.request(action="snapshot", session=session)
            self.assertEqual(snapshot["pending"], {"requestId":"first", "text":"같은 문장"})
            self.assertEqual(snapshot["messages"], [("user","같은 문장")])
            self.assertEqual(snapshot["answers"], [])
            self.assertIsNone(snapshot["failure"])
        finally:
            release.set()
            self.wait_for_turn(session)
        self.assertEqual(self.request(action="sessions")["active"], other)
        self.assertEqual(screen_chat.request(body, self.db, slow)["status"], "completed")
        self.assertEqual(self.calls, [("다른 대화",[]), ("같은 문장",[])])
        self.request(action="submit", text=body["text"], session=session, requestId="second")
        snapshot = self.wait_for_turn(session)
        self.assertEqual(snapshot["answers"], [{"requestId":"first","index":1},{"requestId":"second","index":3}])
        self.assertEqual(snapshot["messages"], [("user","같은 문장"),("assistant","답변 같은 문장")]*2)
        self.assertIsNone(snapshot["failure"])
        with self.assertRaisesRegex(ValueError,"식별자"):
            self.request(action="submit", text="다른 문장", session=session, requestId="first")

    def test_async_failure_requires_explicit_retry_with_original_context(self):
        calls = []
        def ask(screen, question, context, history):
            calls.append((question,context,history))
            if len(calls) == 1:
                raise ValueError("프로필 인증을 확인하세요.")
            return {"text":"재시도 답변","agent":"Git 에이전트","engine":"Codex CLI"}
        body = dict(self.scope, action="submit", text="다시", context="원래 화면 자료", requestId="retry")
        session = screen_chat.request(body, self.db, ask)["session"]
        error = self.wait_for_turn(session)
        self.assertEqual(error["failure"], {"requestId":"retry","text":"다시","error":"프로필 인증을 확인하세요."})
        self.assertEqual(error["messages"], [("user","다시")])
        self.assertEqual(screen_chat.request(body, self.db, ask)["status"],"error")
        retry_body = dict(body, retry=True, context="다른 화면 자료", session=session)
        self.assertEqual(screen_chat.request(retry_body, self.db, ask)["status"],"pending")
        done = self.wait_for_turn(session)
        self.assertIsNone(done["failure"])
        self.assertEqual(done["messages"],[("user","다시"),("assistant","재시도 답변")])
        self.assertEqual(calls, [("다시","원래 화면 자료",[])]*2)
        cached = self.request(text="다시", requestId="retry")
        self.assertEqual(cached, {"session":session,"text":"재시도 답변","agent":"Git 에이전트","engine":"Codex CLI"})

    def test_restart_preserves_accepted_message_and_allows_retry(self):
        program = textwrap.dedent("""
            import sqlite3, sys, threading
            import screen_chat
            def db():
                return sqlite3.connect(sys.argv[1])
            def wait(*args):
                print("pending", flush=True)
                threading.Event().wait(30)
            screen_chat.request({"action":"submit","screen":"Git","scope":"mac/a/git",
                                 "text":"재시작","requestId":"lost"}, db, wait)
            threading.Event().wait(30)
        """)
        with subprocess.Popen([sys.executable, "-c", program, str(self.file)], cwd=Path(screen_chat.__file__).parent,
                              stdout=subprocess.PIPE, text=True) as child:
            try:
                self.assertTrue(select.select([child.stdout], [], [], 4)[0])
                self.assertEqual(child.stdout.readline().strip(), "pending")
                self.assertEqual(self.request(action="snapshot")["pending"]["requestId"], "lost")
            finally:
                child.terminate()
                child.wait(4)
        with closing(self.db()) as con, con:
            screen_chat.initialize(con)
        restored = self.request(action="snapshot")
        self.assertEqual(restored["messages"], [("user","재시작")])
        self.assertIsNone(restored["pending"])
        self.assertIn("재시작",restored["failure"]["error"])
        receipt = self.request(action="submit",text="재시작",requestId="lost",retry=True)
        self.assertEqual(receipt["session"], restored["session"])
        self.assertEqual(self.wait_for_turn(restored["session"])["answers"], [{"requestId":"lost","index":1}])

    def test_thread_start_failure_and_superseded_failed_turn(self):
        with patch.object(screen_chat.Thread,"start",side_effect=RuntimeError("no thread")):
            receipt = self.request(action="submit",text="첫째",requestId="first")
        self.assertEqual(receipt["status"],"error")
        failed = self.request(action="snapshot")
        self.assertEqual(failed["failure"]["requestId"], "first")
        self.request(text="둘째",requestId="second")
        self.assertIsNone(self.request(action="snapshot")["failure"])
        self.assertEqual(self.request(action="submit",text="첫째",requestId="first")["status"],"error")
        with self.assertRaisesRegex(ValueError,"최근에 실패"):
            self.request(action="submit",text="첫째",requestId="first",retry=True)

    def test_migrates_legacy_answer_and_unfinished_reservation(self):
        old = self.request(text="이전 답변",requestId="old")
        session = old["session"]
        with closing(self.db()) as con, con:
            con.execute("ALTER TABLE screen_requests RENAME TO upgraded_requests")
            con.execute("""CREATE TABLE screen_requests(scope TEXT, token TEXT, session TEXT, digest TEXT,
                answer_id INTEGER, agent TEXT, PRIMARY KEY(scope,token))""")
            con.execute("""INSERT INTO screen_requests SELECT scope,token,session,digest,answer_id,agent
                FROM upgraded_requests""")
            con.execute("""INSERT INTO screen_requests(scope,token,session,digest)
                SELECT scope,'unfinished',session,? FROM upgraded_requests""",
                        (hashlib.sha256("미완료".encode()).hexdigest(),))
            con.execute("DROP TABLE upgraded_requests")
            screen_chat.initialize(con)
        self.assertEqual(self.request(action="snapshot")["answers"],[{"requestId":"old","index":1}])
        self.assertEqual(self.request(text="이전 답변",requestId="old"),old)
        self.request(action="submit",text="미완료",requestId="unfinished",session=session)
        done = self.wait_for_turn(session)
        self.assertEqual(done["messages"][-2:],[("user","미완료"),("assistant","답변 미완료")])
        self.assertEqual(done["answers"][-1],{"requestId":"unfinished","index":3})
