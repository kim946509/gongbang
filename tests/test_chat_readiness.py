"""Check catalog readiness and the credential passed to each chat subprocess."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import assistant_chat
import catalog_live


class ChatReadinessTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, {"GONGBANG_DATA": directory.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        binary = patch("catalog_live.shutil.which", return_value="/fixture/bin")
        binary.start()
        self.addCleanup(binary.stop)
        self.request("settings", {"provider": "OpenAI", "method": "env", "ref": "TEST_AUTH"})

    def request(self, section, body=None):
        return catalog_live.catalog_request("GET" if body is None else "POST",
                                            ["api", "catalog", section], body, None)

    def agent(self, engine, credential=""):
        return self.request("agents", {"type": "dialogue", "name": engine,
                                       "duty": "테스트", "engine": engine, "credential": credential})

    def test_revoked_chat_permission_blocks_a_new_turn_before_model_invocation(self):
        from agent_permissions import permission_request
        import assistant_chat
        custom=self.agent("Codex CLI")
        with catalog_live.database() as con:
            fixed=catalog_live.system_agents(con)["Git"]
        for screen, ident, operation in (("Git",fixed,"screen.consult"),("",custom["id"],"chat.reply")):
            permission_request(ident,{"id":operation,"enabled":False,"revision":0})
            with patch("assistant_chat.routed_reply") as runner, self.assertRaisesRegex(ValueError,"권한"):
                assistant_chat.ask(screen,"다시 알려줘","",[],agent_id=None if screen else ident)
            runner.assert_not_called()

    def test_readiness_tracks_configured_secret_and_unsupported_runner(self):
        agent = self.agent("Codex CLI", "OpenAI")
        self.agent("OpenCode")
        agents = {a["id"]: a for a in self.request("agents")["agents"]}
        self.assertTrue(agents[agent["id"]]["chatProblem"])
        self.assertTrue(self.request("agents")["engines"]["OpenCode"])
        self.assertFalse(self.request("settings")["providers"]["OpenAI"]["present"])
        with patch.dict(os.environ, TEST_AUTH="fixture-value"):
            settings = self.request("settings")
            self.assertTrue(settings["providers"]["OpenAI"]["present"])
            self.assertNotIn("fixture-value", json.dumps(settings))
            agents = {a["id"]: a for a in self.request("agents")["agents"]}
            self.assertFalse(agents[agent["id"]]["chatProblem"])

    def test_selected_credential_is_scoped_to_cli(self):
        for engine, variable in (("Codex CLI", "CODEX_API_KEY"), ("Hermes", "OPENAI_API_KEY")):
            agent = self.agent(engine, "OpenAI")
            with self.subTest(engine=engine), patch.dict(os.environ, TEST_AUTH="fixture-value",
                                                          SSH_AUTH_SOCK="/other", GH_TOKEN="unrelated"), \
                    patch("assistant_chat.subprocess.run") as execute:
                execute.return_value.returncode = 0
                execute.return_value.stdout = json.dumps({"type":"result","exit_code":0,"text":"확인"})
                if engine == "Codex CLI":
                    def model_output(args, **kwargs):
                        Path(args[args.index("-o")+1]).write_text("확인")
                        return execute.return_value
                    execute.side_effect = model_output
                reply = assistant_chat.ask("", "안녕", "", [], agent["id"])
                self.assertEqual(reply["text"], "확인")
                self.assertEqual(execute.call_args.kwargs["env"][variable], "fixture-value")
                for unrelated in ("TEST_AUTH","GONGBANG_DATA","SSH_AUTH_SOCK","GH_TOKEN"):
                    self.assertNotIn(unrelated, execute.call_args.kwargs["env"])
                self.assertNotIn(variable, os.environ)
                self.assertEqual(json.loads(execute.call_args.kwargs["input"])["보안 기준"],
                                 assistant_chat.AGENT_SECURITY_RULES)
                if engine == "Hermes":
                    args = execute.call_args.args[0]
                    self.assertEqual(args[args.index("--provider")+1], "openai-api")

    def test_credential_in_screen_material_stops_before_process(self):
        secret = "ghp_" + "X"*34
        with patch("assistant_chat.subprocess.run") as execute, self.assertRaises(ValueError) as denied:
            assistant_chat.ask("도구", "설명해줘", "로그 "+secret, [])
        self.assertNotIn(secret,str(denied.exception))
        execute.assert_not_called()

    def test_chat_codex_limits_and_claude_mcp(self):
        flags = assistant_chat.codex_tool_limits()
        for required in ("shell_tool","apps","view_image","computer_use","hooks","plugins","skill_search",
                         "skip_host_skill_discovery",'web_search="disabled"', "agents.enabled=false"):
            self.assertIn(required, flags)
        web = assistant_chat.codex_tool_limits(web=True)
        self.assertIn('web_search="live"', web)
        self.assertEqual(web[web.index("code_mode_host")-1],"--enable")
        self.assertEqual(flags[flags.index("code_mode_host")-1],"--disable")
        agent = self.agent("Claude Code")
        with patch("assistant_chat.subprocess.run") as execute:
            execute.return_value.returncode = 0
            execute.return_value.stdout = "답변"
            assistant_chat.ask("", "안녕", "", [], agent["id"])
        args = execute.call_args.args[0]
        self.assertEqual(args[args.index("--tools")+1], "")
        self.assertIn("--safe-mode",args)
        self.assertIn("--strict-mcp-config",args)
        self.assertEqual(json.loads(args[args.index("--mcp-config")+1]), {"mcpServers":{}})

    def test_unrelated_question_reaches_each_selected_provider_once(self):
        for engine,provider in (("Codex CLI","OpenAI"),("Claude Code",""),("Hermes","OpenAI")):
            agent=self.agent(engine,provider)
            with self.subTest(engine=engine), patch.dict(os.environ,TEST_AUTH="fixture"), \
                    patch.object(assistant_chat,"routed_reply",return_value="한 문단 요약") as run:
                result=assistant_chat.ask("","일기 문장을 요약해줘","대상 문장",[],agent["id"])
            self.assertEqual(result["text"],"한 문단 요약")
            run.assert_called_once()
            payload=json.loads(run.call_args.args[-1])
            self.assertEqual(payload["역할"],agent["duty"])
            self.assertEqual(payload["화면 자료"],"대상 문장")
            self.assertEqual(payload["질문"],"일기 문장을 요약해줘")

    def test_hermes_only_returns_completed_turn(self):
        result = json.dumps({"type":"result", "exit_code":0, "text":"최종 답변"})
        self.assertEqual(assistant_chat.hermes_result('{"type":"text","text":"부분"}\n'+result),"최종 답변")
        for output in ("plain output",'{"type":"result","exit_code":1,"text":"failed"}',
                       '{"type":"tool_use"}\n'+result):
            with self.assertRaisesRegex(ValueError,"일반 대화"):
                assistant_chat.hermes_result(output)

    def test_catalog_is_managed_on_mac_only(self):
        calls = []
        def inventory(host, argv):
            calls.append(host)
            return '{"items": [], "managed": {}, "warnings": []}'
        view = catalog_live.catalog_request("GET", ["api","catalog","tools"], {}, inventory)
        self.assertEqual(calls, ["mac"])
        self.assertEqual([h["id"] for h in view["hosts"]], ["mac"])
        tool = self.request("tools", {"name":"테스트", "kind":"skill", "description":"설명", "content":"검증"})
        with self.assertRaisesRegex(ValueError, "Mac"):
            catalog_live.catalog_request("POST", ["api","catalog","tools",tool["id"],"mini"], {"action":"install"}, inventory)
        self.assertEqual(calls, ["mac"])


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("codex"), "requires installed Codex on macOS")
class CodexPermissionsTest(unittest.TestCase):
    def test_installed_cli_inventory_and_file_access(self):
        flags = assistant_chat.codex_tool_limits()
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            work = home/"chat"
            work.mkdir()
            inside, outside = work/"inside",home/"outside"
            for path in (inside,outside):
                path.write_text("fixture")
            def run(command):
                return subprocess.run(["codex", *command], cwd=work, env={**os.environ,"HOME":directory,
                                      "CODEX_HOME":directory},text=True,capture_output=True,timeout=15)
            rendered = run(["debug","prompt-input",*flags,"test"])
            self.assertEqual(rendered.returncode,0,rendered.stderr)
            tools = next(item["tools"] for item in json.loads(rendered.stdout) if item.get("type")=="additional_tools")
            nested = {name for group in tools for tool in group.get("tools",[])
                      for name in re.findall(r"declare const tools: \{ ([^(: ]+)",tool.get("description",""))}
            self.assertLessEqual(nested,{"apply_patch","list_mcp_resource_templates","list_mcp_resources",
                                         "read_mcp_resource","clock__curr_time"})
            self.assertNotIn("collaboration",[tool.get("name") for tool in tools])
            sandbox = ["sandbox",*flags,"-P","gongbang_chat","--"]
            self.assertEqual(run([*sandbox,"/bin/cat",str(inside)]).stdout,"fixture")
            self.assertNotEqual(run([*sandbox,"/bin/cat",str(outside)]).returncode,0)
            self.assertNotEqual(run([*sandbox,"/usr/bin/touch",str(work/"edit")]).returncode,0)
            self.assertFalse((work/"edit").exists())


if __name__ == "__main__":
    unittest.main()
