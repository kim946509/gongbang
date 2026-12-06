import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
from engine_rooms import EngineRoom, drop_room, recover_deleted_rooms


class NativeRooms(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.calls = []

    def invoke(self, prompt, folder, native):
        log = folder / "dialog"
        previous = log.read_text() if log.exists() else ""
        self.calls.append((prompt, previous, native))
        log.write_text(previous + prompt)
        return "응답 " + prompt, native or "generated-id"

    def room(self, slot, token):
        return EngineRoom("screen", slot, token, self.data)

    def turn(self, slot, token, role="소스", context="자료", run=None):
        return self.room(slot, token).reply("Codex CLI", role, ["이전 메시지"],
                                          lambda seed: json.dumps(seed,ensure_ascii=False)+token,
                                          run or self.invoke, context=context,
                                          followup=lambda changed: token + (context if changed else ""))

    def test_reopen_new_room_and_role_rotation(self):
        self.turn("A","1")
        self.turn("B","2")
        self.turn("A","3")
        self.assertEqual(self.calls[-1],("3",'["이전 메시지"]1',"generated-id"))
        self.turn("A","4",context="새 자료")
        self.assertEqual(self.calls[-1][0],"4새 자료")
        self.turn("A","5",role="다른 담당")
        self.assertEqual(self.calls[-1],("[]5","",None))
        self.turn("A","6",role="소스")
        self.assertEqual(self.calls[-1],("[]6","",None))
        self.turn("B","7")
        self.assertEqual(self.calls[-1][1],'["이전 메시지"]2')
        self.assertEqual(self.turn("B","7"),"응답 7")
        self.assertEqual(len(self.calls),7)

    def test_tool_upgrade_only_seeds_history_for_the_exact_previous_binding(self):
        for slot,old,expected in (("A","owner-old",["질문"]),("B","other-account",[])):
            self.turn(slot,"first",role=old)
            self.room(slot,"next").reply("Codex CLI","owner-new",["질문"],json.dumps,self.invoke,
                                         previous_binding="owner-old")
            prompt,previous,native=self.calls[-1]
            self.assertEqual((json.loads(prompt),previous,native),(expected,"",None))

    def test_partial_engine_failure_and_crash_restore_last_commit(self):
        self.turn("A","1")
        def broken(prompt, folder, native):
            (folder/"dialog").write_text("partial")
            raise ValueError("중단")
        with self.assertRaisesRegex(ValueError,"중단"):
            self.turn("A","2",run=broken)
        area = self.room("A","2").storage.home
        (area / "current").rename(area / "last-good")
        (area/"current"/"engine").mkdir(parents=True)
        (area/"current"/"engine"/"dialog").write_text("unfinished")
        self.turn("A","2")
        self.assertEqual(self.calls[-1],("2",'["이전 메시지"]1',"generated-id"))
        self.assertFalse((area/"last-good").exists())

    def test_identity_rotation_starts_a_fresh_native_turn_without_old_history(self):
        seeds=[]
        def submit(token,account,history):
            def prompt(seed):
                seeds.append(seed)
                return token
            return self.room("A",token).reply("Codex CLI",account,history,prompt,self.invoke,followup=lambda _:token)
        submit("1","old",["legacy"])
        submit("2","new",["old question","old answer"])
        submit("3","new",["old question","old answer","new question","new answer"])
        self.assertEqual(seeds,[["legacy"],[]])

    def test_previous_prompt_rules_are_not_resumed(self):
        import assistant_chat
        env={"CODEX_HOME":str(self.data/"fixture-auth")}
        def run(turn):
            binding=assistant_chat.codex_room_binding({"role":"일반"},env,web=True)
            self.room("A",turn).reply("Codex CLI",binding,["기존 화면 기록"],lambda seed:json.dumps(seed),
                                      self.invoke,followup=lambda _:turn)
        with patch.object(assistant_chat,"AGENT_SECURITY_RULES","이전 역할 지침"):
            run("old")
        run("fresh")
        self.assertEqual(self.calls[-1],("[]","",None))
        run("continue")
        self.assertEqual(self.calls[-1],("continue","[]","generated-id"))

    def test_manager_restarts_from_visible_history_after_an_unaccepted_plan(self):
        def dispatch(turn, previous):
            room = EngineRoom("manager","room",turn,self.data)
            return room.reply("Codex CLI","planner",["accepted"],lambda seed:" ".join(seed),self.invoke,
                              followup=lambda _:turn,previous_turn=previous)
        dispatch("accepted-id","")
        dispatch("failed-downstream","accepted-id")
        dispatch("next","accepted-id")
        self.assertEqual(self.calls[-1],("accepted","",None))

    def test_deleting_during_engine_execution_cannot_publish_or_resume(self):
        started, release = threading.Event(), threading.Event()
        def pending(prompt, folder, native):
            started.set()
            self.assertTrue(release.wait(5))
            return "late","id"
        def run():
            with self.assertRaisesRegex(ValueError,"삭제"):
                self.turn("A","1",run=pending)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(1) as pool:
            result=pool.submit(run)
            self.assertTrue(started.wait(5))
            drop_room("screen","A",self.data)
            release.set()
            result.result()
        home = self.room("A","1").storage.home
        deadline = time.monotonic() + 5
        while home.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(home.exists())
        with self.assertRaisesRegex(ValueError,"삭제"):
            self.turn("A","1")

    def test_restart_finishes_committed_personal_deletion(self):
        with closing(sqlite3.connect(self.data / "studio.sqlite")) as db, db:
            db.execute("CREATE TABLE deleted_personal_chats(chat TEXT PRIMARY KEY)")
            db.execute("INSERT INTO deleted_personal_chats VALUES('A')")
        room = EngineRoom("personal", "A", "turn", self.data)
        room.reply("Codex CLI", "role", [], lambda seed: "msg", self.invoke)
        self.turn("B","keep")
        recover_deleted_rooms(self.data)
        self.assertFalse(room.storage.home.exists())
        self.assertTrue(self.room("B","keep").storage.home.is_dir())
        with self.assertRaisesRegex(ValueError, "삭제"):
            room.reply("Codex CLI", "role", [], lambda seed: "msg", self.invoke)
