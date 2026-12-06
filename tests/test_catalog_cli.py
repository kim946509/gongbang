"""Native Codex registration tests run against a disposable user profile."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import catalog_live as catalog


class RegistrationTests(unittest.TestCase):
    def test_only_explicit_https_mcp_and_named_plugins(self):
        for value in ("http://server.invalid", "https://u:p@server.invalid",
                      "https://server.invalid/?token=demo", "https://server.invalid/#key",
                      "npx example", "https://server.invalid:65536/mcp"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                catalog.registration("mcp", value)
        for value in ("fixture", "../example@market", "example@/tmp/market", "-v@market", "a@x;b"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                catalog.registration("plugin", value)


@unittest.skipUnless(shutil.which("codex"), "requires Codex CLI")
class NativeCatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.profile = self.home / ".codex"
        self.profile.mkdir(parents=True)
        env = mock.patch.dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.profile),
                              GONGBANG_DATA=str(self.root / "data"))
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args):
        return subprocess.check_output(["codex", *args], cwd=self.home,
                                       stderr=subprocess.DEVNULL, timeout=20)

    def shell(self, host, args):
        self.assertEqual(host, "mac")
        return subprocess.check_output(args, cwd=self.home, stderr=subprocess.DEVNULL, timeout=20)

    def api(self, route, body):
        return catalog.catalog_request("POST", ["api", "catalog", "tools", *route], body, self.shell)

    def define(self, kind, registration):
        return self.api([], dict(kind=kind, name="fixture", registration=registration))["id"]

    def action(self, ident, action, host="mac"):
        return self.api([ident, host], dict(action=action))["state"]

    def listed(self):
        return catalog.list_section("tools", self.shell)["hosts"][0]

    def get_mcp(self, name):
        return json.loads(self.cli("mcp", "get", name, "--json"))

    def add_market(self):
        market = self.root / "market"
        cache = market / "plugins/fixture/.codex-plugin"
        cache.mkdir(parents=True)
        (cache / "plugin.json").write_text(json.dumps(dict(name="fixture", version="1.0.0",
                                                           description="Demo fixture")))
        path = market / ".agents/plugins"
        path.mkdir(parents=True)
        (path / "marketplace.json").write_text(json.dumps(dict(name="qa", plugins=[
            dict(name="fixture", source=dict(source="local", path="./plugins/fixture"))])))
        self.cli("plugin", "marketplace", "add", str(market))

    def test_mcp_lifecycle_real_profile_and_drift(self):
        endpoint = "https://example.invalid/mcp"
        ident = self.define("mcp", endpoint)
        name = "gongbang-" + ident
        with self.assertRaises(ValueError):
            self.action(ident, "install", "mini")
        for op, state in (("install", "active"), ("install", "active"),
                          ("disable", "disabled"), ("disable", "disabled"), ("enable", "active")):
            self.assertEqual(self.action(ident, op), state)
            result = self.get_mcp(name)
            self.assertEqual(result["transport"]["url"], endpoint)
            self.assertEqual(result["enabled"], state == "active")
        listed = self.listed()
        self.assertEqual(listed["managed"][ident]["state"], "active")
        self.assertFalse(any(item["name"] == name for item in listed["items"]))
        self.assertEqual(self.action(ident, "remove"), "absent")
        self.assertEqual(self.action(ident, "remove"), "absent")
        self.assertEqual(self.action(ident, "install"), "active")
        external = "https://external.invalid/new"
        self.cli("mcp", "add", name, "--url", external)
        listed = self.listed()
        self.assertEqual(listed["managed"][ident]["state"], "conflict")
        self.assertTrue(any(item["name"] == name for item in listed["items"]))
        for op in ("install", "disable", "remove"):
            with self.assertRaises(ValueError):
                self.action(ident, op)
            self.assertEqual(self.get_mcp(name)["transport"]["url"], external)
        self.assertEqual(self.action(ident, "forget"), "absent")
        self.assertNotIn(ident, self.listed()["managed"])
        with self.assertRaises(ValueError):
            self.action(ident, "install")
        self.assertEqual(self.get_mcp(name)["transport"]["url"], external)

    def test_plugin_named_market_cache_and_ownership(self):
        selector = "fixture@qa"
        ident = self.define("plugin", selector)
        with self.assertRaises(ValueError):
            self.action(ident, "install")
        self.add_market()
        self.cli("plugin", "add", selector, "--json")
        with self.assertRaises(ValueError):
            self.action(ident, "install")
        self.cli("plugin", "remove", selector, "--json")
        for op, state in (("install", "active"), ("install", "active"), ("disable", "disabled"),
                          ("disable", "disabled"), ("enable", "active"), ("remove", "absent"),
                          ("remove", "absent"), ("install", "active")):
            self.assertEqual(self.action(ident, op), state)
        installed = next((self.profile / "plugins/cache/qa/fixture").glob("*/.codex-plugin/plugin.json"))
        modified = installed.read_bytes() + b"\n"
        installed.write_bytes(modified)
        self.assertEqual(self.listed()["managed"][ident]["state"], "conflict")
        with self.assertRaises(ValueError):
            self.action(ident, "remove")
        self.action(ident, "forget")
        self.assertEqual(installed.read_bytes(), modified)

    def native(self,row):
        return self.api(["native"],dict(action=row["operation"],revision=row["revision"],target=row["target"]))

    def test_existing_skill_removal_restore_and_conflicting_destination(self):
        folder=self.profile/"skills"/"sample"
        folder.mkdir(parents=True)
        md=folder/"SKILL.md"
        md.write_text("---\nname: Sample\ndescription: Example\n---\nTest")
        (folder/"asset.txt").write_text("companion")
        builtin=self.profile/"skills"/".system"/"protected"
        builtin.mkdir(parents=True)
        (builtin/"SKILL.md").write_text("Builtin")
        rows=self.listed()["items"]
        self.assertNotIn("operation",next(r for r in rows if ".system/" in r["path"]))
        row=next(r for r in rows if r["name"]=="Sample")
        self.assertEqual(row["operation"],"remove")
        md.write_text(md.read_text()+"more")
        with self.assertRaises(ValueError):
            self.native(row)
        row=next(r for r in self.listed()["items"] if r["name"]=="Sample")
        self.native(row)
        self.assertFalse(folder.exists())
        restore=next(r for r in self.listed()["items"] if r["state"]=="removed")
        folder.mkdir()
        with self.assertRaises(ValueError):
            self.native(restore)
        folder.rmdir()
        self.native(restore)
        self.assertEqual((folder/"asset.txt").read_text(),"companion")
        self.assertTrue(md.read_text().endswith("more"))
        self.assertTrue((builtin/"SKILL.md").exists())

    def test_removing_relative_skill_link_keeps_target_and_reinstalls_link(self):
        root=self.profile/"skills"
        target=root/".package"
        target.mkdir(parents=True)
        (target/"SKILL.md").write_text("---\nname: linked\ndescription: example\n---\n")
        (root/"shortcut").symlink_to(".package")
        self.native(next(r for r in self.listed()["items"] if r["path"].endswith("/shortcut/SKILL.md")))
        self.assertTrue((target/"SKILL.md").exists())
        archived=next(r for r in self.listed()["items"] if r["state"]=="removed")
        self.native(archived)
        self.assertEqual(os.readlink(root/"shortcut"),".package")

    def test_remove_preexisting_mcp_registration(self):
        self.cli("mcp","add","fixture-unmanaged","--url","https://example.invalid/mcp")
        row=next(r for r in self.listed()["items"] if r["name"]=="fixture-unmanaged")
        self.native(row)
        self.assertFalse(any(r["name"]=="fixture-unmanaged" for r in self.listed()["items"]))
        with self.assertRaises(ValueError):
            self.native(row)

    def test_marketplace_install_delete_reinstall(self):
        self.add_market()
        def fetch(mode):
            return self.api(["marketplace"],dict(mode=mode,query="fixture@qa"))["items"]
        target=fetch("available")[0]
        self.assertEqual(target["selector"],"fixture@qa")
        self.native(target)
        installed=fetch("installed")[0]
        self.assertEqual(installed["operation"],"remove")
        self.assertEqual(len([r for r in self.listed()["items"] if r.get("selector")=="fixture@qa"]),1)
        self.native(installed)
        self.assertFalse(fetch("installed"))
        self.assertFalse((self.profile/"plugins/cache/qa/fixture").exists())
        self.native(fetch("available")[0])
        self.assertEqual(len(fetch("installed")),1)

    def test_interrupted_install_preserves_unknown_registration_on_retry(self):
        endpoint = "https://example.invalid/mcp"
        ident = self.define("mcp", endpoint)
        rpc = catalog._rpc

        def interrupted(method, params):
            result = rpc(method, params)
            if method == "config/value/write":
                raise OSError("fixture lost reply")
            return result

        with mock.patch.object(catalog, "_rpc", side_effect=interrupted), self.assertRaises(OSError):
            self.action(ident, "install")
        with self.assertRaises(ValueError):
            self.action(ident, "install")
        self.assertEqual(self.listed()["managed"][ident]["state"], "conflict")
        self.action(ident, "forget")
        self.assertEqual(self.get_mcp("gongbang-" + ident)["transport"]["url"], endpoint)


if __name__ == "__main__":
    unittest.main()
