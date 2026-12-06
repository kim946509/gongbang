import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import project_developer as developer
import project_templates as templates


class DevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        settings = mock.patch.dict(os.environ, GONGBANG_DATA=str(Path(self.temp.name)/"data"))
        settings.start()
        self.addCleanup(settings.stop)
        self.path = Path(self.temp.name).resolve() / "project"
        self.spec = {"name": "공방", "framework": "python", "resource": "none", "agent": "backend"}
        templates.scaffold(self.path, self.spec)

    def test_project_grant_revoked_during_generation_prevents_writes(self):
        import agent_permissions
        actor = developer.developer_actor(self.spec)
        def revoke(*args):
            agent_permissions.permission_request(actor["agent_id"], {"id":"project.develop","revision":0,"enabled":False})
            return {"summary":"개발 요청", "files":[{"path":"app.py","content":"# changed\n"},
                                                {"path":"tests/test_new.py","content":"assert True\n"}]}
        original = (self.path/"app.py").read_text()
        with mock.patch("manager_capabilities.project_index",return_value=actor["index"]), \
                mock.patch.object(developer,"_generate",side_effect=revoke) as generate:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,"권한"):
                    developer.develop(self.path,self.spec,"기능 추가")
            generate.assert_called_once()
        self.assertEqual((self.path/"app.py").read_text(),original)
        self.assertFalse((self.path/"tests/test_new.py").exists())

    def test_scaffold_resumes_missing_files_and_preserves_modified_source(self):
        test = self.path / "tests/test_app.py"
        original = test.read_text()
        test.unlink()
        templates.scaffold(self.path, self.spec)
        self.assertEqual(test.read_text(), original)
        source = self.path / "app.py"
        source.write_text("print('내 수정')\n")
        with self.assertRaises(ValueError):
            templates.scaffold(self.path, self.spec)
        self.assertEqual(source.read_text(), "print('내 수정')\n")

    def test_all_starters_export_build_and_health_contract(self):
        for framework in ("spring", "python", "node", "web"):
            for resource in (("none",) if framework == "web" else ("none", "postgres")):
                root = self.path.parent / (framework + "-" + resource)
                templates.scaffold(root, dict(self.spec, framework=framework, resource=resource))
                dockerfile = (root / "Dockerfile").read_text()
                for value in ("AS test", "AS runtime", "COPY --from=test", "EXPOSE 8080", "curl"):
                    self.assertIn(value, dockerfile)
                if framework == "node" and resource == "postgres":
                    lock = json.loads((root / "package-lock.json").read_text())
                    self.assertTrue(all(k == "" or k.startswith("node_modules/") for k in lock["packages"]))
        with self.assertRaises(ValueError):
            templates.scaffold(self.path.parent / "bad", dict(self.spec, framework="web", resource="postgres"))

    def test_existing_spring_wrapper_tests_use_isolated_jdk_and_clean_context(self):
        project = self.path.parent / "existing"
        project.mkdir()
        (project / "Dockerfile").write_text("FROM eclipse-temurin:25-jre\nCOPY build/libs/app.jar app.jar\n")
        (project / "build.gradle").write_text("id 'org.springframework.boot'\nJavaLanguageVersion.of(25)\ntasks.register('unitTest', Test)")
        (project / "gradlew").write_text("#!/bin/sh\n")
        (project / "private.pem").write_text("test")
        (project / ".env").write_text("test")
        def capture(*args, data, timeout):
            self.assertEqual(args[:3], ("build", "--target", "test"))
            with tarfile.open(fileobj=io.BytesIO(data)) as context:
                recipe = context.extractfile("Gongbang.local.Dockerfile").read().decode()
                self.assertIn("eclipse-temurin:25-jdk AS test", recipe)
                self.assertIn("unitTest bootJar", recipe)
                self.assertNotIn("/var/run/docker.sock", recipe)
                self.assertNotIn("private.pem", context.getnames())
                self.assertNotIn(".env", context.getnames())
            return "ok"
        with mock.patch.object(templates, "_docker", side_effect=capture):
            tag, _ = templates._build(project, "test-key", "test")
        self.assertEqual(tag, "test-key:test")

    def test_developer_applies_only_proposed_source_and_test(self):
        protected = self.path / "ops"
        protected.mkdir()
        (protected / "release.py").write_text("print('release')\n")
        (self.path / "credential.py").write_text('password = "test-literal-secret"\n')
        (self.path / "linked.py").symlink_to(self.path / "app.py")
        def model(role, project, brief, files):
            self.assertEqual(role, "백엔드 개발자")
            self.assertEqual(project, {"framework":"python", "name":"공방"})
            self.assertNotIn("ops/release.py", files)
            self.assertNotIn("credential.py", files)
            self.assertNotIn("linked.py", files)
            return {"summary": "소스와 테스트를 추가했습니다.", "files": [
                {"path": "src/new.py", "content": "def feature():\n    return 42\n"},
                {"path": "tests/test_new.py", "content": "from src.new import feature\nassert feature() == 42\n"}]}
        with mock.patch.object(developer, "_generate", side_effect=model):
            result = developer.develop(self.path, self.spec, "기능을 추가하세요.")
        self.assertEqual(result["files"], ["src/new.py", "tests/test_new.py"])
        self.assertEqual((protected / "release.py").read_text(), "print('release')\n")
        self.assertFalse((self.path / ".git").exists())

    def test_protected_or_concurrently_changed_paths_reject_entire_result(self):
        src = self.path / "app.py"
        saved = src.read_text()
        (self.path / "linked").symlink_to(self.path.parent, target_is_directory=True)
        for name in ("../escape.py", "ops/update.py", ".github/workflows/build.py", ".git/hook.py", "linked/out.py"):
            files = [{"path": "app.py", "content": "# change\n"},
                     {"path": "tests/test_new.py", "content": "assert True\n"},
                     {"path": name, "content": "# denied\n"}]
            with mock.patch.object(developer, "_generate", return_value={"summary": "change", "files": files}):
                with self.assertRaises((OSError, ValueError)):
                    developer.develop(self.path, self.spec, "요청")
            self.assertEqual(src.read_text(), saved)
            self.assertFalse((self.path / "tests/test_new.py").exists())
        def external_edit(*args):
            src.write_text("# editor saved concurrently\n")
            return {"summary": "change", "files": [
                {"path": "app.py", "content": "# overwrite\n"},
                {"path": "tests/test_new.py", "content": "assert True\n"}]}
        with mock.patch.object(developer, "_generate", side_effect=external_edit):
            with self.assertRaises(ValueError):
                developer.develop(self.path, self.spec, "요청")
        self.assertEqual(src.read_text(), "# editor saved concurrently\n")

    def test_developer_can_implement_ui_and_test_outside_role_specialty(self):
        changes=[{"path":"src/page.css","content":"main { color: navy; }"},
                 {"path":"tests/page.spec.ts","content":"expect(page).toHaveTitle('Example')"}]
        with mock.patch.object(developer,"_generate",return_value={"files":changes,"summary":"화면 개선"}) as model:
            developer.develop(self.path,self.spec,"페이지 스타일을 개선하세요.")
        model.assert_called_once()
        self.assertEqual((self.path/"src/page.css").read_text(),"main { color: navy; }")

    def test_explicit_registration_overrides_framework_default(self):
        for role,label in (("frontend","프런트엔드"),("fullstack","풀스택"),("backend","백엔드")):
            with self.subTest(role=role), mock.patch.object(developer,"_generate",side_effect=ValueError("fixture")) as run, \
                    self.assertRaisesRegex(ValueError,"fixture"):
                developer.develop(self.path,dict(self.spec,role=role),"담당 기능 점검")
            self.assertEqual(run.call_args.args[0],label+" 개발자")
        with mock.patch("project_developer._context") as scan, self.assertRaisesRegex(ValueError,"역할"):
            developer.develop(self.path, dict(self.spec, role="기기 관리자"), "담당 기능 점검")
        scan.assert_not_called()

    def test_oversized_proposal_is_never_partially_reviewed_or_applied(self):
        files = [{"path":name, "content":"#"+("x"*72_000)} for name in ("a.py","b.py","test_c.py")]
        with \
                mock.patch.object(developer, "_generate", return_value={"files":files,"summary":"change"}), \
                mock.patch.object(developer, "_apply") as apply, self.assertRaisesRegex(ValueError,"210 KB"):
            developer.develop(self.path, self.spec, "테스트를 추가하세요.")
        apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()
