"""Exercise fixed assignments against new and pre-migration catalog databases."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import assistant_chat
import catalog_live as catalog
from test_project_ui import CHROME, browser_output


class SystemAgents(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        env = patch.dict(os.environ, GONGBANG_DATA=directory.name)
        env.start()
        self.addCleanup(env.stop)

    def agents(self, route=(), body=None):
        return catalog.catalog_request("GET" if body is None else "POST",
                                       ["api", "catalog", "agents", *route], body, None)

    def test_migration_freezes_legacy_ids_and_repairs_only_missing_rows(self):
        original = catalog.new_agent("기존 담당", "기존 지침", "dialogue", "Hermes")
        original.update(runnerProfile="fixture", credential="OpenAI")
        custom = catalog.new_agent("내 대화", "개인 작업", "dialogue", "Codex CLI")
        missing = "f" * 32
        with sqlite3.connect(self.data / "catalog.sqlite") as con:
            con.execute("CREATE TABLE records(section TEXT,id TEXT,doc TEXT NOT NULL,PRIMARY KEY(section,id))")
            catalog.put(con, "settings", {"id":"account", "name":"기존 이름", "providers":{"OpenAI":{"method":"cli","ref":""}}})
            for agent in (original, custom):
                catalog.put(con, "agents", agent)
            for screen, ident in (("소스", original["id"]), ("배포", original["id"]), ("Git", missing)):
                catalog.put(con, "bindings", {"id":screen, "agent":ident})
        first = self.agents()
        self.assertEqual(set(first["bindings"]), set(catalog.SCREENS))
        self.assertEqual(first["bindings"]["소스"], original["id"])
        self.assertEqual(first["bindings"]["배포"], original["id"])
        self.assertEqual(first["bindings"]["Git"], missing)
        with catalog.database() as con:
            self.assertEqual(catalog.get(con, "agents", original["id"]), original)
            self.assertEqual(catalog.get(con, "agents", custom["id"]), custom)
            self.assertEqual(catalog.get(con, "settings", "account")["name"], "기존 이름")
            con.execute("DELETE FROM records WHERE section='bindings' AND id='소스'")
            catalog.put(con, "bindings", {"id":"배포", "agent":custom["id"]})
        self.assertEqual(self.agents()["bindings"], first["bindings"])
        states = {row["id"]:row["system"] for row in first["agents"]}
        self.assertTrue(states[original["id"]])
        self.assertFalse(states[custom["id"]])

    def test_fixed_identity_cannot_be_reassigned_edited_or_deleted(self):
        system = self.agents()["bindings"]["도구"]
        custom = self.agents(body=dict(name="개인 담당", duty="작업", engine="Codex CLI", type="dialogue"))
        with self.assertRaises(ValueError):
            self.agents(["bind"], {"screen":"도구", "id":custom["id"]})
        for change in ({"name":"변경"}, {"type":"worker"}, {"write":False}):
            with self.assertRaisesRegex(ValueError, "고정"):
                self.agents([system], change)
        with self.assertRaisesRegex(ValueError, "고정"):
            self.agents([system, "delete"], {})
        self.assertEqual(self.agents()["bindings"]["도구"], system)
        worker = self.agents([custom["id"]], {"type":"worker", "name":"작업 담당"})
        self.assertEqual(worker["type"], "worker")
        self.agents([custom["id"], "delete"], {})
        self.assertNotIn(custom["id"], [row["id"] for row in self.agents()["agents"]])

    def test_chat_uses_screen_identity_and_keeps_private_selection_and_hermes_flags(self):
        fixed = self.agents()["bindings"]["도구"]
        personal = self.agents(body=dict(name="개인 담당", duty="다른 지침", engine="Hermes", type="dialogue", runnerProfile="fixture"))
        with catalog.database() as con:
            catalog.put(con, "settings", dict(id="system_hermes_route", provider="openai-codex", model="gpt-6.1-terra",
                                              home="/fixture/screen-profile", executable="/fixture/hermes"))
        with patch("catalog_live.shutil.which", return_value="/fixture/bin"), \
                patch("assistant_chat.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps({"type":"result","exit_code":0,"text":"응답"})
            with self.assertRaises(ValueError):
                assistant_chat.ask("도구", "테스트", "", [], personal["id"])
            run.assert_not_called()
            screen = assistant_chat.ask("도구", "테스트", "", [])
            args = run.call_args.args[0]
            self.assertEqual(args[0], "/fixture/hermes")
            self.assertEqual(run.call_args.kwargs["env"]["HERMES_HOME"], "/fixture/screen-profile")
            self.assertEqual(args[args.index("--provider")+1], "openai-codex")
            self.assertEqual(args[args.index("--model")+1], "gpt-6.1-terra")
            with catalog.database() as con:
                expected = catalog.get(con, "agents", fixed)
            self.assertEqual(screen["agent"], expected["name"])
            self.assertEqual(json.loads(run.call_args.kwargs["input"])["역할"], expected["duty"])
            private = assistant_chat.ask("", "테스트", "", [], personal["id"])
            self.assertEqual(private["agent"], personal["name"])
            args = run.call_args.args[0]
            self.assertEqual(args[:4], ["hermes", "-p", "fixture", "chat"])
            self.assertEqual(run.call_args.kwargs["env"].get("HERMES_HOME"), os.environ.get("HERMES_HOME"))
            self.assertNotIn("--provider", args)
            self.assertNotIn("--model", args)
            self.assertEqual(args[args.index("--source")+1], "tool")
            self.assertIn("--oneshot", args)
            self.assertIn("--ignore-rules", args)
            self.assertNotIn("--safe-mode", args)
            self.assertEqual(args[args.index("--toolsets")+1], "")
            self.assertEqual(args[args.index("--format")+1], "stream-json")

    @unittest.skipUnless(CHROME and shutil.which("node"), "requires Chromium and Node")
    def test_catalog_exposes_fixed_cards_and_editable_custom_groups(self):
        self.agents(body=dict(name="개인 담당", duty="개인 작업", engine="Codex CLI", type="dialogue"))
        catalog_js = (Path(catalog.__file__).parent / "catalog_live.js").read_text()
        checks = """
const main = document.querySelector('main');
const button = (root, label) => [...root.querySelectorAll('button')].find(b => b.textContent === label);
async function verify() {
  renderCatalog('agents', main);
  await new Promise(r => setTimeout(r, 0));
  if (button(main,'설정') || button(main,'삭제') || button(main,'화면 담당 설정')) throw Error('system action');
  button(main,'상세 · 권한').click();
  if (!main.querySelector('dialog').textContent.includes('담당 화면')) throw Error('system details');
  main.querySelector('dialog').close();
  for (const label of ['개인 대화 에이전트','작업 에이전트']) {
    button(main,label).click();
    if (!button(main,'설정') || !button(main,'삭제')) throw Error('missing editable controls ' + label);
  }
  button(main,'에이전트 추가').click();
  const types=[...main.querySelector('dialog[open] select').options].map(o=>o.value);
  if (types.join(',') !== 'dialogue,worker') throw Error('new system identity');
  document.querySelector('output').textContent='PASS';
}
verify().catch(e => document.querySelector('output').textContent='FAIL '+e.message);
"""
        page = self.data / "agents.html"
        page.write_text("<meta charset=utf-8><main></main><output></output><script>async function api(){return "+
                        json.dumps(self.agents()) + "}\n" + catalog_js + "\n" + checks + "</script>")
        self.assertEqual(browser_output(page.as_uri(), self.data / "chrome", ["PASS"]).strip(), "PASS")


if __name__ == "__main__":
    unittest.main()
