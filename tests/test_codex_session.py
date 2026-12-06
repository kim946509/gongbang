"""Exercise the boundary between an isolated room store and a single Codex invocation."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import codex_session as native


class NativeCodexRoom(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.room=self.root/"room"
        self.owner=self.root/"owner"
        self.owner.mkdir()
        (self.owner/"auth.json").write_text("fixture login")
        (self.owner/"config.toml").write_text("fixture account config")
        self.env={"CODEX_HOME":str(self.owner),"PATH":"/usr/bin","GH_TOKEN":"unrelated","HOME":str(self.root)}
        self.ident=str(uuid.uuid4())
        self.calls=[]
        self.events=[{"type":"thread.started","thread_id":self.ident},{"type":"turn.completed"}]
        execution=patch.object(native,"_execute",side_effect=self.reply)
        self.execute=execution.start()
        self.addCleanup(execution.stop)

    def reply(self,args,prompt,env,cwd):
        home=Path(env["CODEX_HOME"])
        self.assertEqual(home,self.room/"native")
        self.assertEqual(cwd,self.room/"work")
        self.assertFalse((home/"config.toml").exists())
        self.assertNotIn("GH_TOKEN",env)
        if env.get("CODEX_API_KEY"):
            self.assertFalse((home/"auth.json").exists())
        else:
            self.assertTrue((home/"auth.json").is_symlink())
            self.assertEqual((home/"auth.json").readlink(),self.owner/"auth.json")
        self.assertIn("--ignore-user-config",args)
        self.assertIn("--ignore-rules",args)
        self.assertNotIn("--ephemeral",args)
        self.assertNotIn(prompt,args)
        self.calls.append((args,prompt))
        output=Path(args[args.index("-o")+1])
        output.write_text("답변")
        (home/"temporary-cache").mkdir()
        return "\n".join(json.dumps(e) for e in self.events)

    def test_create_resume_and_private_auth_boundary(self):
        result=native.run_session("첫 질문",self.env,self.room,None)
        self.assertEqual(result,("답변",self.ident))
        self.assertFalse(any(p.is_symlink() for p in self.room.rglob("*")))
        self.assertFalse((self.room/"native"/"temporary-cache").exists())
        self.assertEqual(native.run_session("두 번째 질문",self.env,self.room,self.ident),result)
        self.assertEqual([prompt for _,prompt in self.calls],["첫 질문","두 번째 질문"])
        self.assertEqual(self.calls[1][0][:3],["codex","exec","resume"])
        self.assertEqual(self.calls[1][0][-2:],[self.ident,"-"])
        self.assertEqual((self.owner/"auth.json").read_text(),"fixture login")
        for directory,session in ((self.root/"other",self.ident),(self.room,str(uuid.uuid4())),(self.room,None),
                                  (self.root/"other","--last")):
            with self.assertRaisesRegex(ValueError,"이 대화방"):
                native.run_session("다른 요청",self.env,directory,session)
        self.assertEqual(self.execute.call_count,2)

    def test_current_turn_search_and_schema(self):
        schema={"type":"object","properties":{},"additionalProperties":False}
        key_env=dict(self.env,CODEX_API_KEY="fixture-provider-key")
        for event_type in ("item.started","item.completed"):
            self.events.insert(1,{"type":event_type,"item":{"type":"web_search"}})
            if event_type=="item.started":
                with self.assertRaisesRegex(ValueError,"웹 검색"):
                    native.run_session("공개 정보",key_env,self.room,None,web=True,schema=schema)
                self.assertFalse((self.room/"thread-id").exists())
            else:
                native.run_session("새 웹 조회",key_env,self.room,None,web=True,schema=schema)
        self.assertIn("--output-schema",self.calls[-1][0])
        self.assertIn('web_search="live"',self.calls[-1][0])
        self.events=self.events[:1]+self.events[-1:]
        with self.assertRaisesRegex(ValueError,"웹 검색"):
            native.run_session("새 검색을 못한 응답",key_env,self.room,self.ident,web=True,schema=schema)

    def test_general_chat_can_search_and_can_finish_without_a_search(self):
        result=native.run_session("안녕하세요",self.env,self.room,None,web=True,require_search=False)
        self.assertEqual(result,("답변",self.ident))
        self.assertIn('web_search="live"',self.calls[-1][0])

    def test_unfinished_or_invalid_provider_thread_is_rejected(self):
        for events in ([{"type":"turn.completed"}],self.events[:1],
                       [{"type":"thread.started","thread_id":"unknown"},{"type":"turn.completed"}]):
            self.events=events
            with self.assertRaisesRegex(ValueError,"완료"):
                native.run_session("질문",self.env,self.room,None)
            self.assertFalse((self.room/"thread-id").exists())
        self.assertFalse((self.room/"native"/"auth.json").is_symlink())

    def test_refuse_symlink_or_exposed_room_and_secrets_before_process(self):
        self.room.symlink_to(self.owner,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,"소유자"):
            native.run_session("질문",self.env,self.room,None)
        self.room.unlink()
        self.room.mkdir()
        self.room.chmod(0o755)
        with self.assertRaisesRegex(ValueError,"접근 권한"):
            native.run_session("질문",self.env,self.room,None)
        with self.assertRaisesRegex(ValueError,"인증 정보"):
            native.run_session("ghp_"+"x"*36,self.env,self.room,None)
        self.execute.assert_not_called()
