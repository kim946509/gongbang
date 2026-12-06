import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import monitoring
import project_ops as ops


class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"HOME": str(self.root), "GONGBANG_MINI_SSH": "example-build", "GONGBANG_DATA": str(self.root/"data")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.body = dict(name="example", repository="owner/example", mode="new", branch="dev",
                         framework="node", resource="postgres", target="mini", role="frontend")

    def create(self):
        with patch.object(ops, "submit"):
            result = ops.create(self.body)
        self.assertNotIn("claim", result)
        return ops.get("example")

    def test_restart_and_checkpoint(self):
        spec = self.create()
        self.assertEqual(spec["role"], "frontend")
        self.assertIn("프런트엔드", spec["agent"])
        with patch.object(ops, "submit") as submit:
            ops.resume()
            submit.assert_called_once_with(spec["name"])
        with self.assertRaisesRegex(ValueError, "이미 등록"):
            self.create()
        with ops.lock(spec):
            with self.assertRaisesRegex(ValueError, "진행 중"):
                with ops.lock(spec):
                    pass
        ops.finish_step(spec, "local", lambda: ops.checkout_step(spec))
        ops.finish_step(ops.get("example"), "local", lambda: self.fail("replayed completed checkout"))
        path = ops.workspace(spec)
        self.assertEqual(ops.git(path,"branch","--show-current").stdout.strip(), ops.WORK_BRANCH)
        ops.git(path, "remote", "set-url", "origin", "https://github.com/other/example.git")
        with self.assertRaisesRegex(ValueError, "origin"):
            ops.workspace(spec)

    def test_collision_and_validation(self):
        spec = self.create()
        with patch.object(ops, "command") as command:
            command.return_value.returncode = 0
            command.return_value.stdout = json.dumps({"full_name": "owner/example", "private": True, "description":"other"})
            with self.assertRaisesRegex(ValueError, "이미"):
                ops.repository_step(spec)
        for invalid in ({"branch":"work/gongbang"}, {"branch":"a..b"}, {"repository":"../example"},
                        {"target":"other"}, {"role":"unregistered"}, {"framework":"web"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                ops.validate(dict(self.body, **invalid))

    def test_creation_preview_is_atomic_and_retryable(self):
        import project_views as views
        route=["api","project-views","mac","example"]
        address="https://demo.example/app"
        body=dict(self.body,creationId="a"*32,previewUrl=address)
        with patch.dict(os.environ,GONGBANG_ORIGIN="https://studio.test"),patch.object(ops,"submit") as submit:
            with self.assertRaises(ValueError),patch.object(ops,"validate",side_effect=AssertionError("late validation")):
                ops.create(dict(body,previewUrl="https://user:pw@demo.example"))
            original=views.initial_preview
            def fail_after_insert(connection, name, value):
                original(connection,name,value)
                raise sqlite3.OperationalError("fixture write failure")
            with patch.object(views,"initial_preview",side_effect=fail_after_insert),self.assertRaises(sqlite3.OperationalError):
                ops.create(body)
            self.assertIsNone(ops.get("example"))
            self.assertEqual(views.request("GET",route,{})["revision"],0)
            first=ops.create(body)
            self.assertNotIn("creationId",first)
            self.assertEqual(views.request("GET",route,{}),dict(configured=False,hiddenTabs=[],revision=1,previewUrl=address))
            newer=views.request("POST",route,dict(revision=1,previewUrl="https://changed.example/",hiddenTabs=["logs"]))
            with patch.object(ops,"validate",side_effect=AssertionError("replayed repo lookup")):
                self.assertEqual(ops.create(body),first)
                with self.assertRaisesRegex(ValueError,"이미 등록"):
                    ops.create(dict(body,previewUrl="https://other.example/"))
            self.assertEqual(views.request("GET",route,{}),newer)
            submit.assert_called_once_with("example")

    def test_inventory_is_selectable_with_provisioning_on_demand(self):
        with patch("delivery.resources", return_value={"postgres":None, "projects":[]}):
            hosts = ops.operation_request("GET",["api","operations"],{})["hosts"]
        self.assertEqual([h["id"] for h in hosts], ["mac","mini"])
        for h in hosts:
            self.assertIn("postgres", {r["id"] for r in h["resources"]})

    def test_persistent_measurements_and_project_logs(self):
        def db():
            return sqlite3.connect(self.root/"monitor.sqlite")
        monitoring.initialize(db)
        now = int(time.time())
        row = dict(source="mac", project="example", target="mini", container="a"*64,
                   cpu=3.0, memory=30.5, latency=8)
        monitoring.record(db,[row],now-90000)
        monitoring.record(db,[row],now)
        calls = []
        def logs(target,args):
            calls.append((target,args[-1]))
            return "INFO ready"
        report = monitoring.report(db,logs,"mac","example")
        self.assertEqual(report["samples"], [(now,3.0,30.5,8.0)])
        self.assertEqual(report["logs"], "INFO ready")
        self.assertEqual(calls, [("mini","a"*64)])
        self.assertEqual(monitoring.report(db,logs,"mini","example")["samples"],[])


if __name__ == "__main__":
    unittest.main()
