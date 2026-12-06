"""Verify Hermes profile selection, native room ownership, and the tool-free SDK boundary."""
import base64
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import hermes_session as hermes


class NativeHermesRoom(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.room = self.root / "room"
        self.env = {"HOME": str(self.root), "PATH": "/usr/bin", "UNRELATED_SECRET": "fixture"}
        self.route = {"home": str(self.root / "profile"), "model": "selected-model", "provider": "openai-codex"}
        self.options = dict(agent={"runnerProfile": "named"}, screen_route=self.route, provider="", auth={})
        self.ident = "20261203_123456_ae23f0"
        self.calls = []
        self.addCleanup(patch.stopall)
        patch.object(hermes, "_worker_command", return_value=["installed-sdk"]).start()
        patch.object(hermes, "_call", side_effect=self.call).start()

    def call(self, cmd, mode, data, env, cwd):
        self.calls.append((mode, data, env, cwd))
        self.assertNotIn("UNRELATED_SECRET", env)
        if mode == "credentials":
            self.assertNotIn("prompt", data)
            self.assertEqual(env["HERMES_HOME"], self.route["home"])
            return {"binding": "fixture-digest", "credentials": {"api_key": "short-lived-access"}}
        self.assertEqual(env["HOME"], cwd)
        self.assertEqual(env["HERMES_HOME"], str(Path(cwd) / "hermes"))
        self.assertEqual(env["HERMES_SAFE_MODE"], "1")
        self.assertEqual(env["HERMES_IGNORE_RULES"], "1")
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertEqual(Path(data["database"]), self.room.resolve() / "state.db")
        Path(data["database"]).touch(mode=0o600)
        return dict(session=self.ident, answer="답변")

    def test_first_resume_and_cross_room_rejection(self):
        first = hermes.run_session("첫 질문", self.env, self.room, None, **self.options)
        self.assertEqual(first, ("답변", self.ident))
        self.assertEqual(hermes.run_session("내 표식", self.env, self.room, self.ident, **self.options), first)
        self.assertEqual(self.calls[0][1], {"model": "selected-model", "provider": "openai-codex",
                                            "profile": "named", "key": ""})
        self.assertEqual(self.calls[3][1]["session"], self.ident)
        self.assertFalse(Path(self.calls[1][3]).exists())
        for directory, ident in ((self.root / "other", self.ident), (self.room, None),
                                 (self.room, "--latest"), (self.room, self.ident + "0")):
            with self.assertRaisesRegex(ValueError, "이 대화방"):
                hermes.run_session("회상", self.env, directory, ident, **self.options)
        self.assertEqual(len(self.calls), 4)

    def test_explicit_credential_only_enters_resolver_and_native_store_rejects_symlink(self):
        self.options.update(provider="OpenAI", auth={"method": "env"})
        hermes.run_session("질문", dict(self.env, OPENAI_API_KEY="fixture"), self.room, None, **self.options)
        self.assertEqual(self.calls[0][1]["provider"], "openai-api")
        self.assertEqual(self.calls[0][2]["OPENAI_API_KEY"], "fixture")
        self.assertNotIn("OPENAI_API_KEY", self.calls[1][2])
        (self.room / "state.db-wal").symlink_to(self.root / "foreign.db-wal")
        with self.assertRaisesRegex(ValueError, "이 대화방"):
            hermes.run_session("질문", self.env, self.room, self.ident, **self.options)
        with self.assertRaisesRegex(ValueError, "인증 정보"):
            hermes.run_session("ghp_" + "x"*36, self.env, self.room, None, **self.options)
        self.assertEqual(len(self.calls), 2)

    def test_worker_refuses_offered_tools_and_tool_history(self):
        policy = MagicMock()
        db = MagicMock()
        db.get_messages_as_conversation.return_value = [{"role": "assistant", "content": "답변"}]
        session_db = MagicMock()
        session_db.return_value.__enter__.return_value = db
        worker = MagicMock()
        worker.session_id = self.ident
        agent = MagicMock(return_value=worker)
        modules = {
            "agent.safe_worker_policy": types.SimpleNamespace(_bind_safe_worker_policy=policy),
            "hermes_state": types.SimpleNamespace(SessionDB=session_db),
            "hermes_state_ids": types.SimpleNamespace(new_session_id=lambda: self.ident),
            "run_agent": types.SimpleNamespace(AIAgent=agent),
        }
        data = {"session": None, "database": str(self.root / "test.db"), "credentials": {}, "prompt": "질문"}
        with patch.dict(sys.modules, modules):
            worker.tools, worker.valid_tool_names = [{"function": {"name": "shell"}}], {"shell"}
            with self.assertRaisesRegex(ValueError, "도구"):
                hermes._turn(data)
            worker.run_conversation.assert_not_called()
            policy.assert_called_once_with(safe_mode=True, ignore_user_config=True, config={})
            options = agent.call_args.kwargs
            self.assertEqual(options["enabled_toolsets"], [])
            self.assertTrue(all(options[key] for key in ("skip_context_files", "skip_memory", "skip_background_review")))
            worker.tools, worker.valid_tool_names = [], set()
            worker.run_conversation.return_value = {"final_response": "답변"}
            db.get_messages_as_conversation.return_value = [{"role": "tool"}, {"role": "assistant"}]
            with self.assertRaisesRegex(ValueError, "일반 대화"):
                hermes._turn(data)


class EffectiveRoute(unittest.TestCase):
    @staticmethod
    def token(subject, workspace, epoch):
        claims = {"iss":"provider", "sub":subject, "iat":epoch, "exp":epoch + 60,
                  "https://api.openai.com/auth":{"chatgpt_account_id": workspace}}
        data = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        return "header." + data + ".signature"

    def test_effective_profile_model_account_and_refresh(self):
        token = self.token("member", "space", 1)
        runtime = {"api_key":token, "api_mode":"codex_responses", "provider":"openai-codex", "base_url":"https://a"}
        digest = lambda **opts: hermes._route_digest(opts.get("profile", "/auth/work"), opts.get("model", "m"),
                                                    dict(runtime, **opts.get("runtime", {})), opts.get("state"))
        expected = digest()
        self.assertRegex(expected, r"^[0-9a-f]{64}$")
        self.assertEqual(digest(runtime={"api_key":self.token("member", "space", 99)}), expected)
        for options in ({"profile":"/auth/other"}, {"model":"m2"}, {"runtime":{"provider":"another"}},
                        {"runtime":{"base_url":"https://b"}}, {"runtime":{"api_mode":"chat_completions"}},
                        {"runtime":{"api_key":self.token("member2","space",1)}},
                        {"runtime":{"api_key":self.token("member","space2",1)}}):
            self.assertNotEqual(digest(**options), expected)
        for key in ("opaque-1", "opaque-2"):
            # Provider ID token belongs to the exact resolved opaque access token.
            state = {"tokens":{"access_token":key, "id_token":token}}
            self.assertEqual(digest(runtime={"api_key":key}, state=state), expected)
            self.assertNotEqual(digest(runtime={"api_key":"other"}, state=state), expected)
        self.assertNotEqual(digest(runtime={"api_key":"key-one"}),digest(runtime={"api_key":"key-two"}))

    def test_one_model_turn_per_question_and_isolation_on_account_change(self):
        import assistant_chat
        from engine_rooms import EngineRoom
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, GONGBANG_DATA=temp):
            data = Path(temp)
            identity = ["first-account"]
            calls = []
            def worker(command, mode, request, env, cwd):
                if mode == "credentials":
                    calls.append(("resolve",))
                    return {"binding":identity[0], "credentials":{"api_key":"fixture"}}
                text = request["prompt"]
                folder = Path(request["database"]).parent
                native = request["session"]
                calls.append(("model", text, folder, native))
                Path(request["database"]).touch(mode=0o600)
                return dict(answer="응답", session=native or "20261203_123456_012341")
            def ask(i):
                return assistant_chat.ask("Git", "커밋 설명", "", [("user", "이전 계정 질문")],
                                          room=EngineRoom("screen","test",str(i),data))
            with patch.object(hermes, "_worker_command", return_value=["sdk"]), patch.object(hermes, "_call", side_effect=worker), \
                    patch.object(assistant_chat,"chat_problem",return_value=""), patch.object(assistant_chat,"routed_reply") as old:
                for turn in (1, 2):
                    self.assertEqual(ask(turn)["text"], "응답")
                identity[0] = "second-account"
                self.assertEqual(ask(3)["text"], "응답")
                old.assert_not_called()
            self.assertEqual([c[0] for c in calls], ["resolve", "model"] * 3)
            first, resumed, switched = calls[1::2]
            self.assertEqual([c[3] for c in (first, resumed, switched)], [None, "20261203_123456_012341", None])
            self.assertIn("이전 계정 질문", first[1])
            self.assertEqual(resumed[1], "커밋 설명")
            self.assertNotIn("이전 계정 질문", switched[1])


@unittest.skipUnless(os.environ.get("GONGBANG_TEST_HERMES_ROUTE"), "실제 모델 경로를 명시한 경우에만 실행")
class LiveHermesRoom(unittest.TestCase):
    def test_native_recall_isolation_and_streamed_fragments(self):
        route = json.loads(os.environ["GONGBANG_TEST_HERMES_ROUTE"])
        options = dict(agent={}, screen_route=route, provider="", auth={})
        execute = hermes._call
        stats = []

        def record(*args):
            result = execute(*args)
            if args[1] == "turn":
                stats.append(result["deltaCount"])
            return result

        with tempfile.TemporaryDirectory() as temp, patch.object(hermes, "_call", side_effect=record):
            a, b = Path(temp) / "a", Path(temp) / "b"
            marker = "LEAF-" + uuid.uuid4().hex[:14]
            _, ident = hermes.run_session("Remember this room's private marker " + marker +
                         ". Describe a pine forest in five sentences. Omit the marker.", os.environ, a, None, **options)
            recall = "Give only the exact private marker supplied earlier in this chat, or NONE if there wasn't one."
            self.assertEqual(hermes.run_session(recall, os.environ, a, ident, **options), (marker, ident))
            answer, fresh_id = hermes.run_session(recall, os.environ, b, None, **options)
            self.assertEqual(answer, "NONE")
            self.assertNotEqual(fresh_id, ident)
            self.assertGreater(stats[0], 1)
            with self.assertRaisesRegex(ValueError, "이 대화방"):
                hermes.run_session(recall, os.environ, b, ident, **options)
            for room, expected in ((a, 4), (b, 2)):
                with sqlite3.connect(str(room / "state.db")) as db:
                    self.assertEqual(db.execute("select count(*) from sessions").fetchone()[0], 1)
                    self.assertEqual(db.execute("select count(*) from messages").fetchone()[0], expected)
