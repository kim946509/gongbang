import contextlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import delivery
import delivery_host as host
from project_templates import scaffold


def spec(resource="none"):
    return {"name": "delivery-qa", "repository": "gongbang-qa/test-" + secrets.token_hex(6),
            "target": "mac", "branch": "dev", "framework": "python", "resource": resource}


class DeliveryTests(unittest.TestCase):
    def test_redis_selection_is_optional_and_limited_to_new_servers(self):
        source = spec("postgres")
        self.assertEqual(delivery.normalize(source), delivery.normalize(dict(source, cache="none")))
        self.assertNotIn("cache", delivery.normalize(source))
        self.assertEqual(delivery.normalize(dict(source, cache="redis"))["cache"], "redis")
        for extra in (dict(cache="other"), dict(cache="redis", framework="web"), dict(cache="redis", mode="import")):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                delivery.normalize(dict(source, **extra))

    def test_workflow_separates_pr_build_from_protected_branch_promotion(self):
        source = spec()
        doc = delivery.workflow(source)
        self.assertIn("ubuntu-24.04-arm", doc)
        self.assertIn("docker build --target test", doc)
        self.assertIn("docker build --target runtime", doc)
        self.assertIn("github.event_name != 'pull_request' && github.ref == 'refs/heads/dev'", doc)
        self.assertIn("persist-credentials: false", doc)
        self.assertIn('commit-tree "$tree"', doc)
        self.assertIn('git push --force-with-lease="$ref:$previous" origin "$commit:$ref"', doc)
        source["branch"] = "dev\n- run: false"
        with self.assertRaises(ValueError):
            delivery.workflow(source)

    def test_project_key_is_read_only_and_not_returned(self):
        source = spec()
        public = "ssh-ed25519 example example"
        row = {"key": public, "read_only": True}
        with patch.object(delivery, "_host", side_effect=lambda *_: {"publicKey": public, "id": "abc"}):
            with patch.object(delivery, "_gh", side_effect=[[], row]) as gh:
                self.assertNotIn("publicKey", delivery.prepare(source, None))
                self.assertTrue(gh.call_args.args[1]["read_only"])
            with patch.object(delivery, "_gh", return_value=[[row]]) as gh:
                delivery.prepare(source, None)
                gh.assert_called_once()

    def test_failed_rollout_retains_active_revision(self):
        source = spec()
        promotion = {"revision": "a" * 40, "image": "sha256:" + "1" * 64, "run": "123"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            host.save(root / "spec.json", source)
            host.save(root / "state.json", {"status": "deployed", "revision": "b" * 40, "container": "previous"})
            with patch.object(host, "promotion", return_value=promotion), patch.object(host, "deploy", side_effect=ValueError("failed")):
                host.process(root)
            final = host.read(root / "state.json")
            self.assertEqual(final["status"], "failed")
            self.assertEqual(final["revision"], "b" * 40)
            self.assertEqual(final["container"], "previous")

    def test_foreign_resource_is_not_adopted(self):
        with patch.object(host, "label", return_value="other"):
            with self.assertRaises(ValueError):
                host.owned("network", "gb-net-demo", "demo")


@unittest.skipUnless(os.environ.get("GONGBANG_TEST_DELIVERY_DOCKER") == "1", "set GONGBANG_TEST_DELIVERY_DOCKER=1 for real Docker")
class HostDeliveryIntegration(unittest.TestCase):
    def test_redis_is_private_per_environment_and_persists_with_postgres(self):
        left = dict(spec("postgres"), cache="redis")
        right = dict(left, environment="production", resource="none")
        pg = "gb-delivery-qa-" + secrets.token_hex(6)
        items = (left, right)
        names = [host.cache_inventory(item)["cacheContainer"] for item in items]

        def cli(name, password, *args):
            result = host.docker("exec", "-e", "REDISCLI_AUTH", name, "redis-cli", "--raw", *args,
                                 check=False, env=dict(os.environ, REDISCLI_AUTH=password))
            return result.stdout + result.stderr

        with tempfile.TemporaryDirectory() as tmp, patch.object(host, "ROOT", Path(tmp)), patch.object(host, "PG", pg), patch.object(host, "install_agent"):
            try:
                passwords = []
                for item, name in zip(items, names):
                    host.prepare(item, "")
                    envfile = host.project(item) / "cache.env"
                    url = envfile.read_text().splitlines()[0].removeprefix("REDIS_URL=")
                    self.assertEqual(envfile.stat().st_mode & 0o777, 0o600)
                    passwords.append(urlsplit(url).password)
                    network = "gb-net-" + host.identifier(item)
                    self.assertEqual(host.docker("port", name).stdout, b"")
                    self.assertEqual(host.docker("network", "inspect", "--format", "{{.Internal}}", network).stdout.strip(), b"true")
                    self.assertIn(b"NOAUTH", host.docker("exec", name, "redis-cli", "--raw", "PING").stdout)
                    probe = host.docker("run", "--rm", "--network", network, "--env-file", envfile,
                                        host.REDIS_IMAGE, "sh", "-c", 'redis-cli --no-auth-warning -u "$REDIS_URL" --raw PING')
                    self.assertEqual(probe.stdout.strip(), b"PONG")
                self.assertNotEqual(names[0], names[1])
                self.assertTrue(passwords[0] != passwords[1])
                self.assertIn(b"WRONGPASS", cli(names[0], passwords[1], "PING"))
                self.assertEqual(cli(names[0], passwords[0], "SET", "qa:durable", "present").strip(), b"OK")
                self.assertEqual(cli(names[1], passwords[1], "EXISTS", "qa:durable").strip(), b"0")
                self.assertTrue((host.project(left) / "database.env").is_file())
                host.docker("stop", names[0])
                host.docker("container", "rm", names[0])
                host.prepare(left, "")
                self.assertEqual(cli(names[0], passwords[0], "GET", "qa:durable").strip(), b"present")
                rows = host.request("resources", {"target": "mac"}, "")["projects"]
                self.assertEqual({row["cacheContainer"] for row in rows}, set(names))
                self.assertTrue(all(password not in json.dumps(rows) for password in passwords))
            finally:
                host.docker("container", "rm", "-f", pg, check=False)
                for item, name in zip(items, names):
                    host.docker("container", "rm", "-f", name, check=False)
                    host.docker("volume", "rm", name + "-data", check=False)
                    host.docker("network", "rm", "gb-net-" + host.identifier(item), check=False)
                host.docker("volume", "rm", pg + "-data", check=False)

    def test_git_promotion_build_probe_and_previous_revision(self):
        self.check_git_promotion_build_probe(spec())

    def test_promoted_app_authenticates_to_postgres_and_redis(self):
        self.check_git_promotion_build_probe(dict(spec("postgres"), cache="redis"))

    def check_git_promotion_build_probe(self, source):
        ident = host.identifier(source)
        pg = "gb-delivery-qa-" + secrets.token_hex(6)
        with tempfile.TemporaryDirectory() as tmp, patch.object(host, "ROOT", Path(tmp) / "delivery"), patch.object(host, "PG", pg), patch.object(host, "install_agent"), contextlib.ExitStack() as cleanup:
            cleanup.callback(host.docker, "network", "rm", "gb-net-" + ident, check=False)
            if source["resource"] == "postgres":
                cleanup.callback(host.docker, "volume", "rm", pg + "-data", check=False)
                cleanup.callback(host.docker, "container", "rm", "-f", pg, check=False)
            if source.get("cache") == "redis":
                name = host.cache_inventory(source)["cacheContainer"]
                cleanup.callback(host.docker, "volume", "rm", name + "-data", check=False)
                cleanup.callback(host.docker, "container", "rm", "-f", name, check=False)
            host.prepare(source, "")
            checkout = Path(tmp) / "source"
            scaffold(checkout, source)
            def git(*args):
                return subprocess.check_output(["git", "-c", "user.email=qa@localhost", "-c", "user.name=qa",
                                                "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null",
                                                *args], cwd=checkout).decode().strip()
            git("init", "-q", "-b", "dev")
            git("add", ".")
            git("commit", "-qm", "initial test")
            original_git = host.git
            def local_git(d, s, *args, **kwargs):
                args = [str(checkout) if str(a).startswith("git@github.com:") else a for a in args]
                return original_git(d, s, *args, **kwargs)
            def promote(tx):
                old = git("rev-parse", "dev")
                data = json.dumps({"version": 1, "revision": old, "image": "sha256:" + "1" * 64, "run": str(tx)})
                bare = Path(tmp) / "promotion.json"
                bare.write_text(data)
                blob = git("hash-object", "-w", bare)
                listing = subprocess.run(["git", "mktree"], cwd=checkout, check=True, input=f"100644 blob {blob}\tpromotion.json\n", text=True, capture_output=True)
                receipt = git("commit-tree", listing.stdout.strip(), "-m", "Promote")
                git("update-ref", "refs/heads/gongbang-delivery", receipt)
                return old
            d = host.project(source)
            revisions = []
            try:
                with patch.object(host, "git", side_effect=local_git):
                    revisions.append(promote(1))
                    host.process(d)
                    first = host.status(source)
                    self.assertEqual((first["revision"], first["health"]), (revisions[0], "healthy"), first)
                    self.assertEqual(host.request("preview", source, "")["status"], 200)
                    self.assertEqual(host.docker("port", first["container"]).stdout, b"")
                    app = checkout / "app.py"
                    app.write_text(app.read_text().replace('b\'{"status":"ok"}\'', 'b\'{"status":"bad"}\''))
                    git("commit", "-qam", "intentionally broken test")
                    revisions.append(promote(2))
                    host.process(d)
                    failed = host.status(source)
                    self.assertEqual(failed["status"], "failed", failed)
                    self.assertEqual(failed["revision"], revisions[0])
                    self.assertEqual(failed["health"], "healthy")
            finally:
                for rev in revisions:
                    host.docker("container", "rm", "-f", "gb-app-" + ident + "-" + rev[:12], check=False)
                    host.docker("image", "rm", "gongbang-project-" + ident + ":" + rev, check=False)

    def test_project_db_denies_access_to_other_project(self):
        left, right = spec("postgres"), spec("postgres")
        pg = "gb-delivery-qa-" + secrets.token_hex(6)
        with tempfile.TemporaryDirectory() as tmp, patch.object(host, "ROOT", Path(tmp)), patch.object(host, "PG", pg), patch.object(host, "install_agent"):
            try:
                key = host.prepare(left, "")["publicKey"]
                host.prepare(right, "")
                self.assertEqual(host.prepare(left, "")["publicKey"], key)
                name = "gb_" + host.identifier(left)
                env = dict(os.environ, PGPASSWORD=(host.project(left) / "db-password").read_text())
                args = ["exec", "-e", "PGPASSWORD", pg, "psql", "-AtX", "-h", "127.0.0.1", "-U", name]
                self.assertEqual(host.docker(*args, "-d", name, "-c", "select current_user=current_database()", env=env).stdout.strip(), b"t")
                other = "gb_" + host.identifier(right)
                self.assertNotEqual(host.docker(*args, "-d", other, "-c", "select 1", env=env, check=False).returncode, 0)
                self.assertEqual(host.docker("port", pg).stdout, b"")
            finally:
                host.docker("container", "rm", "-f", pg, check=False)
                for item in (left, right):
                    host.docker("network", "rm", "gb-net-" + host.identifier(item), check=False)
                host.docker("volume", "rm", pg + "-data", check=False)
