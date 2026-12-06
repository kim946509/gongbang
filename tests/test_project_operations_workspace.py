import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import auto_deploy
import project_groups as groups
import project_ops as ops
import project_templates as templates
import projects
import runtime_live


class OriginalCheckoutTests(unittest.TestCase):
    def setUp(self):
        resources = self.resources = contextlib.ExitStack()
        self.addCleanup(resources.close)
        home = Path(resources.enter_context(tempfile.TemporaryDirectory())).resolve()
        resources.enter_context(patch.object(Path, "home", return_value=home))
        dev = home / "development"
        self.root = dev / "product"
        self.original = self.root / "server"
        self.copy = home / ".gongbang/projects/product"
        resources.enter_context(patch.dict(os.environ, GONGBANG_MINI_SSH="example-build", GONGBANG_DATA=str(home/"state"), GONGBANG_IMPORT_ROOTS=str(dev)))
        for path, repo in [(self.original,"team/backend"), (self.root/"mobile","team/ios"), (self.copy,"team/backend")]:
            path.mkdir(parents=True)
            ops.git(path, "init", "-qb", "feat/live")
            ops.git(path, "remote", "add", "origin", "https://github.com/" + repo + ".git")
        self.spec = ops.validate(dict(name="product", mode="import", target="mini", framework="python",
                                      repository="team/backend", localResource="postgres"))
        self.spec["phase"] = "ready"
        ops.git(self.copy, "config", "--local", "gongbang.project", self.spec["claim"])
        with ops.database() as con:
            con.execute("INSERT INTO projects VALUES(?,?)", ("product", json.dumps(self.spec)))
        self.members = [dict(name="product", kind="server", folder="server"),
                        dict(name="mobile", kind="ios", folder="mobile")]
        self.binding = groups.save("product", dict(revision=0, title="Product", directory=str(self.root), members=self.members))

    def test_operations_and_analysis_use_original_tree(self):
        (self.copy/"old.py").write_text("pass")
        (self.original/"new.py").write_text("pass")
        (self.original/"untracked.py").write_text("pass")
        lookup = ops.operation_request("GET", ["api","operations","product","lookup"], {})
        self.assertEqual((lookup["workspacePath"],lookup["workspaceKind"],lookup["workspaceBranch"],lookup["canDevelop"]),
                         (str(self.original),"member","feat/live",False))
        def run(host, args, timeout):
            self.assertEqual((host, args[-1]), ("mac", str(self.original)))
            return subprocess.check_output(args, timeout=timeout, text=True)
        report = projects.project_request("GET", ["api","projects","mac","product","insights"], {}, run)
        self.assertEqual(report["scanned"], 2)
        for action, fn in [("local-status","local_status"), ("local-test","local_test"), ("local-run","local_run"),
                           ("local-probe","local_preview"), ("local-stop","local_stop")]:
            with self.subTest(action=action),patch.object(templates,fn,return_value={}) as call:
                ops.operation_request("GET" if action=="local-status" else "POST", ["api","operations","product",action],{})
                self.assertEqual(call.call_args.args[0], self.original)
                if action in ("local-run","local-test"):
                    self.assertEqual(call.call_args.args[1]["resource"], "postgres")
        for action in ("push","pr","agent"):
            with self.subTest(action=action),self.assertRaisesRegex(ValueError,"브랜치"):
                ops.operation_request("POST",["api","operations","product",action],{})
        self.assertEqual(ops.git(self.original,"config","--local","--get","gongbang.project",allow_failure=True).returncode,1)
        ops.git(self.original,"symbolic-ref","HEAD","refs/heads/work/gongbang")
        ops.git(self.original,"remote","set-url","--push","origin","https://github.com/other/backend")
        with self.assertRaisesRegex(ValueError,"푸시 대상"):
            ops.operation_request("POST",["api","operations","product","push"],{})
        with patch("project_developer.develop",return_value={}) as develop:
            ops.operation_request("POST",["api","operations","product","agent"],{"brief":"hello"})
            self.assertEqual(develop.call_args.args[0], self.original)

    def test_wrong_origin_and_setup_never_use_duplicate(self):
        with patch.object(ops,"repository_step") as setup,self.assertRaisesRegex(ValueError,"초기 설정"):
            ops.setup(self.spec)
        setup.assert_not_called()
        self.assertEqual(templates._identity(self.original,self.spec), templates._identity(self.copy))
        ops.git(self.original,"remote","set-url","origin","https://github.com/other/backend")
        self.assertIn("workspaceError",ops.workspace_info(self.spec))
        with self.assertRaises(ValueError),patch.object(templates,"local_test") as build:
            ops.operation_request("POST",["api","operations","product","local-test"],{})
        build.assert_not_called()

    def test_branch_switch_during_agent_generation_cancels_edit(self):
        (self.original/"app.py").write_text("value = 1\n")
        ops.git(self.original,"symbolic-ref","HEAD","refs/heads/work/gongbang")
        def switch(*args):
            ops.git(self.original,"symbolic-ref","HEAD","refs/heads/feat/changed")
            return {"summary":"Edit","files":[{"path":"app.py","content":"value = 2\n"},
                                               {"path":"test_app.py","content":"assert True\n"}]}
        with patch("project_developer._generate",side_effect=switch), self.assertRaisesRegex(ValueError,"브랜치"):
            ops.operation_request("POST",["api","operations","product","agent"],{"brief":"Change value"})
        self.assertEqual((self.original/"app.py").read_text(),"value = 1\n")
        self.assertFalse((self.original/"test_app.py").exists())

    def test_agent_cannot_override_registered_resource_or_actor(self):
        (self.original/"app.py").write_text("fixture = True\n")
        ops.git(self.original,"symbolic-ref","HEAD","refs/heads/work/gongbang")
        with patch("project_developer._generate",side_effect=ValueError("fixture")) as generate, \
                patch("project_developer._apply") as apply, self.assertRaisesRegex(ValueError,"fixture"):
            ops.operation_request("POST",["api","operations","product","agent"],
                                  {"brief":"요청한 화면 기능","name":"unregistered","role":"fullstack","repository":"other/repo"})
        self.assertEqual(generate.call_args.args[:2],("백엔드 개발자",{"name":"product","repository":"team/backend","framework":"python"}))
        apply.assert_not_called()

    def test_stale_source_never_previews_or_reports_tests_for_duplicate(self):
        directory = self.resources.enter_context(tempfile.TemporaryDirectory())
        (Path(directory)/"latest-test.json").write_text('{"passed":true}')
        def state(path,spec):
            return contextlib.nullcontext(("gb-local-fixture",Path(directory)))
        with patch.object(templates,"_state",state),patch.object(templates,"_active",return_value="container"),patch.object(
                templates,"_docker",side_effect=lambda *a:"true" if a[2]=="{{.State.Running}}" else "<no value>"):
            status = templates.local_status(self.original,self.spec)
            self.assertEqual((status["sourcePath"],status["sourceMatchesWorkspace"],status["url"],status["test"]),
                             (str(self.copy),False,"",None))
            with self.assertRaisesRegex(ValueError,"다시 실행"):
                templates.local_preview(self.original,self.spec)

    def test_gradle_uses_current_sources_and_identifies_container_tests(self):
        (self.original/"build.gradle").write_text("id 'org.springframework.boot'\ntestImplementation 'org.testcontainers:junit'")
        (self.original/"gradlew").touch()
        build = self.original/"build"
        build.mkdir()
        with (build/"app.jar").open("wb") as jar:
            jar.truncate(runtime_live.LIMIT+1)
        src = self.original/"src/test/java/com/example"
        src.mkdir(parents=True)
        (src/"ContainerTest.java").write_text("package com.example;\n@Import(TestcontainersConfiguration.class) class ContainerTest { @Test void integration() {} }")
        (src/"UnitTest.java").write_text("package com.example;\nclass UnitTest { @Test void ordinary() {} }")
        def inspect_build(*args, data, timeout):
            with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                self.assertNotIn("build/app.jar",archive.getnames())
                self.assertIn("src/test/java/com/example/UnitTest.java",archive.getnames())
                init = archive.extractfile(".gongbang-local-tests.gradle").read().decode()
                self.assertIn("excludeTestsMatching 'com.example.ContainerTest'",init)
                self.assertNotIn("UnitTest",init)
                self.assertIn("--init-script .gongbang-local-tests.gradle test bootJar",
                              archive.extractfile("Gongbang.local.Dockerfile").read().decode())
            return "Gradle completed"
        with patch.object(templates,"_docker",side_effect=inspect_build):
            _, result = templates._build(self.original,"fixture","test")
            self.assertIn("클래스 1개 제외 · com.example.ContainerTest",result)

    def test_bound_source_rejects_old_commands_and_queued_deployments(self):
        dispatch = Mock(side_effect=AssertionError("copy command dispatched"))
        db = lambda: sqlite3.connect(ops.data_dir()/"jobs.sqlite")
        auto_deploy.initialize(db)
        for action in ("files","read","save","git","diff","history","commit"):
            with self.subTest(action=action),self.assertRaisesRegex(ValueError,"실제 개발 경로"):
                projects.invoke(dispatch,"mac",action,{"project":"product"})
        for method in ("GET","POST"):
            with self.assertRaisesRegex(ValueError,"로컬 실행"):
                runtime_live.runtime_request(method,["api","runtime","mac","product"],{"action":"deploy"},dispatch)
        with self.assertRaises(ValueError):
            auto_deploy.policy(db,"mac","product",{"enabled":True})
        with db() as con:
            con.execute("INSERT INTO policies VALUES('mac','product',1)")
            con.execute("INSERT INTO deploy_jobs(host,project,revision,status,detail) VALUES('mac','product','abc','queued','')")
        auto_deploy.committed(db,"mac","product","next")
        class StopWorker(Exception):
            pass
        with patch.object(auto_deploy,"Thread") as thread,patch.object(auto_deploy.wake,"wait",side_effect=StopWorker):
            auto_deploy.start(db,dispatch)
            with self.assertRaises(StopWorker):
                thread.call_args.kwargs["target"]()
        with db() as con:
            self.assertEqual(con.execute("SELECT revision,status FROM deploy_jobs").fetchall(),[("abc","skipped")])
        dispatch.assert_not_called()
