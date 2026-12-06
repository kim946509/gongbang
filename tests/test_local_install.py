"""Exercise the real installer control flow without installing apps or starting launchd."""
from contextlib import ExitStack,redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import runpy
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch,Mock

LIVE=Path(__file__).resolve().parents[1]/"live"
sys.path.insert(0,str(LIVE))
import local_ingress


class LocalInstallerTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.tmp=Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.data=self.tmp/"profile-db"
        self.conf=self.tmp/"setup"
        self.conf.write_text("GONGBANG_PORT=19312\nGONGBANG_DATA="+str(self.data)+"\n")
        self.conf.chmod(0o600)
        remove={k:v for k,v in os.environ.items() if not k.startswith('GONGBANG_')}
        self.stack.enter_context(patch.dict(os.environ,{**remove,"HOME":str(self.tmp),"GONGBANG_CONFIG_FILE":str(self.conf)},clear=True))
        self.stack.enter_context(patch("workspace_bundle.code_identity",return_value="fixtureidentity"))
        self.stack.enter_context(patch("workspace_bundle.resources",return_value=[]))
        self.stack.enter_context(patch("workspace_bundle.install_bundle",return_value=self.tmp/"Workspace"))
        self.run=self.stack.enter_context(patch("subprocess.run",return_value=Mock(returncode=0)))
        self.check=self.stack.enter_context(patch("subprocess.check_output",side_effect=AssertionError("unexpected Tailscale call")))
        self.plist=self.tmp/"Library/LaunchAgents/local.gongbang.studio.plist"

    def install(self):
        out=io.StringIO()
        with redirect_stdout(out):
            runpy.run_path(str(LIVE/"install.py"),run_name="__main__")
        return out.getvalue()

    def test_new_default_is_local_and_cli_uses_same_private_data(self):
        self.install()
        env=plistlib.loads(self.plist.read_bytes())["EnvironmentVariables"]
        self.assertEqual(env["GONGBANG_ACCESS"],"local")
        self.assertEqual(env["GONGBANG_ORIGIN"],"http://127.0.0.1:19312")
        self.assertEqual(env["GONGBANG_DATA"],str(self.data))
        self.assertNotIn("GONGBANG_INGRESS",env)
        self.assertNotIn("GONGBANG_SOCKET",env)
        self.assertEqual(self.plist.stat().st_mode&0o777,0o600)
        self.assertTrue(os.access(self.tmp/".local/bin/gongbang-open",os.X_OK))
        self.assertFalse(any("serve" in c.args[0] for c in self.run.call_args_list))
        del os.environ["GONGBANG_DATA"]
        out=io.StringIO()
        with redirect_stdout(out),patch.object(sys,"argv",["local_ingress.py","--terminal-code"]):
            runpy.run_path(str(LIVE/"local_ingress.py"),run_name="__main__")
        code=out.getvalue().strip().split()[-1]
        self.assertEqual(len(code),6)
        with sqlite3.connect(self.data/"terminal-unlock.sqlite") as con:
            self.assertEqual(con.execute("SELECT digest FROM challenge").fetchone()[0],hashlib.sha256(code.encode()).hexdigest())

    def test_local_refuses_plist_link(self):
        self.plist.parent.mkdir(parents=True)
        victim=self.tmp/"unrelated"
        victim.write_text("preserve")
        self.plist.symlink_to(victim)
        with self.assertRaisesRegex(ValueError,"심볼릭"): self.install()
        self.assertEqual(victim.read_text(),"preserve")

    def test_explicit_tailscale_retains_route_and_local_transition_does_not_remove_others(self):
        os.environ.update(GONGBANG_ACCESS="tailscale",GONGBANG_HTTPS_PORT="9447",GONGBANG_TAILSCALE_BIN="/opt/test/tailscale")
        self.check.side_effect=None
        self.check.return_value=json.dumps({"Self":{"DNSName":"fixture.ts.net.","UserID":1},"User":{"1":{"LoginName":"owner@example.test"}}}).encode()
        self.install()
        env=plistlib.loads(self.plist.read_bytes())["EnvironmentVariables"]
        self.assertEqual(env["GONGBANG_ORIGIN"],"https://fixture.ts.net:9447")
        calls=[c.args[0] for c in self.run.call_args_list if "serve" in c.args[0]]
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0][:4],["/opt/test/tailscale","serve","--bg","--https=9447"])
        self.assertNotIn("reset",calls[0])
        self.run.reset_mock()
        os.environ["GONGBANG_ACCESS"]="local"
        self.assertIn("--https=9447 off",self.install())
        self.assertFalse(any("serve" in c.args[0] for c in self.run.call_args_list))
