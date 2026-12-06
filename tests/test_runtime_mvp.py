import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import auto_deploy
import projects
import runtime_live


class ProjectWorkflowTests(unittest.TestCase):
    def test_package_metadata_does_not_hide_available_test_or_static_server(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "package.json").write_text('{"name":"demo","type":"module"}')
            (project / "index.html").write_text("<h1>공방</h1>")
            (project / "site.test.js").write_text("")
            archive, paths = runtime_live.snapshot(project)
            self.assertEqual(runtime_live.recipe(paths, True, archive), ("node", ["node", "--test"]))
            self.assertEqual(runtime_live.recipe(paths, False, archive)[0], "python")
            (project / "package.json").write_text('{"scripts":{"test":"node --test","start":"node main.js"}}')
            archive, paths = runtime_live.snapshot(project)
            self.assertEqual(runtime_live.recipe(paths, True, archive)[1], ["npm", "--offline", "test"])
            self.assertEqual(runtime_live.recipe(paths, False, archive)[1], ["npm", "--offline", "start"])

    def test_missing_remote_preserves_local_inventory(self):
        def run(host, args, timeout):
            if host == "mini":
                raise subprocess.TimeoutExpired("ssh", timeout)
            return json.dumps(["local"])

        with patch.dict(os.environ, GONGBANG_MINI_SSH="example-build"):
            local, remote = projects.project_request("GET", ["api", "projects"], {}, run)
        self.assertEqual(local["projects"], ["local"])
        self.assertEqual(remote["projects"], [])
        self.assertIn("error", remote)

    def test_failed_project_initialization_can_be_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            env = dict(os.environ, HOME=str(home), PATH="")

            def run(host, args, timeout):
                return subprocess.check_output([sys.executable, *args[1:]], env=env, timeout=timeout)

            body = {"project": "작업"}
            with self.assertRaises(ValueError):
                projects.invoke(run, "mac", "create", body)
            project = home / ".gongbang" / "projects" / body["project"]
            self.assertFalse(project.exists())
            env["PATH"] = os.environ["PATH"]
            projects.invoke(run, "mac", "create", body)
            self.assertTrue((project / ".git").is_dir())
            self.assertEqual((project / "README.md").read_text(), "# 작업\n")

    def test_disabled_deployment_policy_cancels_only_queued_revisions(self):
        with tempfile.TemporaryDirectory() as directory:
            def db():
                return sqlite3.connect(Path(directory) / "queue.sqlite")

            auto_deploy.initialize(db)
            auto_deploy.policy(db, "mac", "site", {"enabled": True})
            auto_deploy.committed(db, "mac", "site", "1111111")
            with db() as connection:
                connection.execute("update deploy_jobs set status='done'")
            auto_deploy.committed(db, "mac", "site", "2222222")
            auto_deploy.policy(db, "mac", "site", {"enabled": False})
            auto_deploy.committed(db, "mac", "site", "3333333")
            jobs = auto_deploy.policy(db, "mac", "site")["jobs"]
            self.assertEqual([(rev, state) for rev, state, _ in jobs],
                             [("2222222", "skipped"), ("1111111", "done")])


if __name__ == "__main__":
    unittest.main()
