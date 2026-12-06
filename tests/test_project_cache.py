import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import project_templates as templates


class CacheTemplates(unittest.TestCase):
    def test_cache_option_combines_with_database_on_servers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for framework in ("spring", "node", "python"):
                for resource in ("none", "postgres"):
                    path = root / (framework + resource)
                    spec = dict(name="Fixture", framework=framework, resource=resource, cache="redis")
                    templates.scaffold(path, spec)
                    templates.scaffold(path, spec)
                    files = [p.read_text() for p in path.rglob("*") if p.is_file()]
                    self.assertTrue(any("REDIS_URL" in f for f in files))
                    self.assertTrue(any(".ping()" in f for f in files))
                    if framework == "node":
                        deps = json.loads((path/"package.json").read_text())["dependencies"]
                        lock = json.loads((path/"package-lock.json").read_text())["packages"]
                        self.assertEqual(deps, lock[""]["dependencies"])
                        self.assertTrue(all("node_modules/" + dep in lock for dep in deps))
            with self.assertRaises(ValueError):
                templates.scaffold(root / "web", dict(name="Fixture", framework="web", cache="redis"))

    @unittest.skipUnless(os.environ.get("GONGBANG_TEST_CACHE_DOCKER") == "1", "requires local Docker cache integration")
    def test_real_cache_restarts_and_fails_health_when_stopped(self):
        for framework, database in (("python", "postgres"), ("node", "postgres"), ("spring", "none")):
            with self.subTest(framework=framework), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                path = root / "project"
                spec = dict(name="Cache fixture", framework=framework, resource=database, cache="redis")
                templates.scaffold(path, spec)
                key = templates._identity(path)
                with mock.patch.object(Path, "home", return_value=root / "home"):
                    try:
                        self.assertTrue(templates.local_test(path, spec)["passed"])
                        if framework == "python":
                            with mock.patch.object(templates, "_start_application", side_effect=ValueError("fixture")), self.assertRaises(ValueError):
                                templates.local_run(path, spec)
                            self.assertFalse(templates._refs(key, "cache"))
                            self.assertFalse(templates._refs(key, "db"))
                            self.assertFalse(templates._docker("network", "inspect", "--format", "{{.Name}}", key + "-net", check=False))
                        live = templates.local_run(path, spec)
                        self.assertEqual(urlopen(live["health"], timeout=8).status, 200)
                        redis = templates._refs(key, "cache")[0]
                        self.assertEqual(templates._docker("port", redis), "")
                        self.assertIn("NOAUTH", templates._docker("exec", redis, "redis-cli", "PING"))
                        password = (root / "home/.gongbang/local-runs" / key / "redis-password").read_text()
                        def command(*args):
                            return templates._docker("exec", "-e", "REDISCLI_AUTH", redis, "redis-cli", *args,
                                                     env={"REDISCLI_AUTH": password})
                        self.assertEqual(command("SET", "fixture", "ok"), "OK")
                        self.assertIn("NOPERM", command("CONFIG", "GET", "maxmemory"))
                        templates._docker("stop", redis)
                        with self.assertRaises(HTTPError) as response:
                            urlopen(live["health"], timeout=15)
                        self.assertGreaterEqual(response.exception.code, 500)
                        revived = templates.local_run(path, spec)
                        self.assertEqual(urlopen(revived["health"], timeout=8).status, 200)
                        self.assertEqual(command("EXISTS", "fixture"), "0")
                        self.assertEqual(templates._refs(key, "app"), [revived["container"]])
                    finally:
                        templates.local_stop(path, spec)
                        if database == "postgres":
                            templates._docker("volume", "rm", key + "-data", check=False)
                        for stage in ("test", "runtime"):
                            templates._docker("image", "rm", key + ":" + stage, check=False)
                    self.assertFalse(templates._refs(key, "cache"))
                    self.assertFalse(templates._refs(key, "db"))


if __name__ == "__main__":
    unittest.main()
