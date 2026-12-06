"""Automatic owner-requested fresh browsers; tests never start Chrome or contact a website."""
from contextlib import ExitStack,nullcontext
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


class AutoBrowser(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        folder=Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch.dict(os.environ,GONGBANG_DATA=str(folder)))
        self.db=lambda:sqlite3.connect(folder/"rooms.db")
        with self.db() as con:
            for table in ["chats","screen_sessions"]:
                con.execute("CREATE TABLE "+table+"(id TEXT PRIMARY KEY)")
                con.execute("INSERT INTO "+table+" VALUES('test-room')")
        self.addCleanup(br.discard,("personal","test-room"))
        self.addCleanup(br.discard,("screen","test-room"))
        self.pop=self.stack.enter_context(patch.object(br.subprocess,"Popen"))
        self.pop.return_value.poll.return_value=None
        self.stack.enter_context(patch.object(br.shutil,"which",return_value="/fixture/node"))
        self.calls=[]
        def rpc(s,op,**args):
            self.calls.append((op,args))
            if op=="open":
                s.origin="https://"+args["url"].split("/")[2]
                return {"origin":s.origin}
            if op=="links": return {"sensitive":False,"title":"Fixture","links":[]}
            raise AssertionError(op)
        self.stack.enter_context(patch.object(br.Session,"rpc",rpc))
        self.grant=self.stack.enter_context(patch("agent_permissions.require_permission",return_value=0))
        self.plan=self.stack.enter_context(patch("assistant_chat.codex_reply",return_value='{"action":"answer","text":"페이지 요약"}'))
        self.stack.enter_context(patch("research.codex_environment",return_value={}))
    def say(self,msg,kind="personal"):
        return dispatch.browser_reply(kind,"test-room",msg,role="일반" if kind=="personal" else None,screen="Git" if kind=="screen" else None,db=self.db)
    def test_simple_url_and_instagram_open_only_once_in_owner_mode(self):
        result=self.say("브라우저에서 https://example.org/guide 열어줘")
        self.assertIn("열었습니다",result["text"])
        self.assertEqual(self.calls,[("open",{"url":"https://example.org/guide"})])
        state=br.request(self.db,"personal","test-room",{"action":"state"})
        self.assertEqual((state["mode"],state["openedBy"]),("owner","chat"))
        self.assertTrue(state["instanceId"])
        self.assertIn("직접 조작",self.say("다른 사이트 www.example.com으로 열어줘")["text"])
        self.assertEqual(len(self.calls),1)
        self.assertIsNone(self.say("안녕하세요"))
        br.request(self.db,"personal","test-room",{"action":"close"})
        self.assertIn("Instagram",self.say("인스타에 스토리를 올려줘")["text"])
        self.assertEqual(self.calls[-1],("open",{"url":"https://www.instagram.com/"}))
        self.assertEqual(br.rooms["personal","test-room"].paused_task,"인스타에 스토리를 올려줘")
        self.assertNotEqual(br.rooms["personal","test-room"].instance_id,state["instanceId"])
        self.plan.assert_not_called()

    def test_fresh_public_reading_and_screen_actor_are_bound_to_room(self):
        self.assertEqual(self.say("www.example.org 문서 요약해줘")["text"],"페이지 요약")
        self.assertEqual(self.calls[0],("open",{"url":"https://www.example.org","publicReading":True}))
        self.assertNotIn("example.org",self.plan.call_args.args[0])
        self.grant.assert_any_call("browser.use",agent_id=agent_permissions.personal_actor("일반"))
        with patch("catalog_live.database",return_value=nullcontext(None)),patch("catalog_live.system_agents",return_value={"Git":"fixed-git"}),patch("catalog_live.get",return_value={"name":"Git 담당","engine":"Hermes"}):
            result=self.say("인스타그램 로그인해줘","screen")
        self.assertEqual(result["agent"],"Git 담당")
        self.grant.assert_any_call("screen.consult",screen="Git",agent_id="fixed-git")
        self.grant.assert_any_call("browser.use",screen="Git",agent_id="fixed-git")
        self.assertNotIn("publicReading",self.calls[-1][1])

    def test_denied_or_unregistered_and_ordinary_topics_never_open(self):
        for msg in ("인스타그램 스토리 올리는 방법 알려줘","브라우저 열지 마","README.md를 열어줘","일상에 관한 글을 써줘"):
            self.assertIsNone(self.say(msg))
        self.assertIn("주소",self.say("브라우저 열어줘")["text"])
        self.assertIn("하나",self.say("https://one.example.org https://two.example.org 열어줘")["text"])
        for msg in ("https://[::1]/ 열어줘","https://localhost/private 열어줘","http://example.org 열어줘","https://example.org/?access_token=private 열어줘"):
            with self.assertRaises(ValueError):self.say(msg)
        self.grant.side_effect=ValueError("권한")
        with self.assertRaisesRegex(ValueError,"권한"):self.say("인스타그램 열어줘")
        self.grant.side_effect=None
        with self.db() as con:con.execute("DELETE FROM chats")
        with self.assertRaisesRegex(ValueError,"대화방"):self.say("example.org 열어줘")
        self.pop.assert_not_called()

    def test_already_delegated_session_reads_the_explicit_new_path(self):
        self.say("https://example.org/first 읽어줘")
        self.say("https://example.org/second 읽어줘")
        opened=[args for op,args in self.calls if op=="open"]
        self.assertEqual(opened,[{"url":"https://example.org/first","publicReading":True},{"url":"https://example.org/second"}])
        self.assertEqual(self.pop.call_count,1)
        self.assertIsNone(dispatch.opening_intent("메시지를 설명해줘\n> https://example.org 열어줘"))
        self.assertIsNone(dispatch.opening_intent("메시지를 설명해줘\n```\nhttps://example.org 열어줘\n```"))

    def test_owner_url_and_reading_phrases(self):
        for msg in ("브라우저로 https://example.org 열고 내용을 알려줘","https://example.org 요약해줘",
                    "example.org 열고 핵심을 설명해줘","www.example.org 요약해줘"):
            with self.subTest(msg=msg):
                result=dispatch.opening_intent(msg)
                self.assertTrue(result[2])
                self.assertNotIn("example.org",result[1])

    def test_grant_revoked_while_navigation_is_running_closes_new_worker(self):
        self.grant.side_effect=[0,0,ValueError("권한이 변경되었습니다")]
        with self.assertRaisesRegex(ValueError,"권한"):
            self.say("https://example.org 읽어줘")
        self.assertEqual(br.request(self.db,"personal","test-room",{"action":"state"}),{"active":False})
        self.pop.return_value.stdin.close.assert_called_once()
        self.plan.assert_not_called()

    def test_takeover_before_delegation_revokes_fresh_lease(self):
        from browser_agent import TAKEOVER
        def take_over(*args,**kwargs):
            br.request(self.db,"personal","test-room",{"action":"control","mode":"owner"})
            return '{"action":"answer","text":"stale report"}'
        self.plan.side_effect=take_over
        self.assertEqual(self.say("https://example.org 살펴보고 요약해줘")["text"],TAKEOVER)
        self.assertEqual(br.rooms["personal","test-room"].mode,"owner")
        self.assertNotIn("follow",[op for op,_ in self.calls])
