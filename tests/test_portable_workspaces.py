import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import delivery
import files
import folder_import
import insights
import installation_settings as settings
import project_graphs
import project_groups
import project_ops
import project_templates
import projects
import runtime_live
import terminal_live


class InstallationWorkspaces(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.managed = self.home / "project storage"
        environment = patch.dict(os.environ, HOME=str(self.home), GONGBANG_PROJECT_ROOT=str(self.managed),
                                 GONGBANG_DATA=str(self.home/"state"), GONGBANG_MINI_SSH="")
        environment.start()
        self.addCleanup(environment.stop)

    def test_alternate_root_shared_by_creation_terminal_operations_runtime_and_analysis(self):
        name = "sample"
        def local(host, args, timeout):
            self.assertEqual(host, "mac")
            return subprocess.check_output([sys.executable, *args[1:]], text=True, timeout=timeout)

        created = projects.invoke(local, "mac", "create", {"project":name})
        self.assertEqual(created["name"], name)
        checkout = self.managed / name
        (checkout/"main.py").write_text("class Example: pass\n")
        listing = projects.project_request("GET", ["api","projects"], {}, local)
        self.assertEqual(listing, [{"host":"mac","root":str(self.managed),"projects":[name]}])
        self.assertEqual(terminal_live._project(name), checkout)
        self.assertEqual(project_groups.root(), self.managed)
        spec = {"name":name,"claim":"fixture"}
        self.assertEqual(project_ops.workspace(spec, check=False), checkout)
        self.assertEqual(project_templates._legacy_source(self.home/"bound", spec), checkout)
        self.assertEqual(runtime_live.Runtime("mac", name).source, checkout)
        self.assertEqual(insights.insights("mac", name, local)["scanned"], 1)
        self.assertFalse((self.home/".gongbang/projects").exists())
        def remote_fixture(host,args,timeout):
            self.assertEqual(host, "mini")
            return subprocess.check_output([sys.executable,*args[1:]], text=True,timeout=timeout)
        self.assertIn("main.py", project_graphs.remote(name, remote_fixture, "flow")["files"])

    def test_unsafe_configured_root_rejected_before_file_access(self):
        self.managed.mkdir()
        link = self.home/"alias"
        link.symlink_to(self.managed, target_is_directory=True)
        for root in (link, self.home, Path("/"), Path("relative")):
            with self.subTest(root=root), patch.dict(os.environ, GONGBANG_PROJECT_ROOT=str(root)):
                for getter in (settings.project_root,files.host_project_root,insights.host_project_root,runtime_live.host_project_root):
                    with self.assertRaises(ValueError):
                        getter()

    def test_import_roots_follow_settings_and_never_expand_beyond_configured_directories(self):
        external = self.home/"other drive"/"development"
        external.mkdir(parents=True)
        first = self.home/"Developer"
        first.mkdir()
        with patch.dict(os.environ):
            os.environ.pop("GONGBANG_IMPORT_ROOTS",None)
            self.assertEqual(folder_import.roots(),[first])
        with patch.dict(os.environ,GONGBANG_IMPORT_ROOTS=os.pathsep.join(map(str,(first,external)))):
            self.assertEqual(folder_import.roots(),[first,external])
        link = self.home/"alias"
        link.symlink_to(external,target_is_directory=True)
        with patch.dict(os.environ,GONGBANG_IMPORT_ROOTS=str(link)):
            self.assertEqual(folder_import.roots(),[])
        with patch.dict(os.environ,GONGBANG_IMPORT_ROOTS="/"), self.assertRaises(ValueError):
            folder_import.roots()

    def test_optional_mini_inventory_and_both_ssh_entry_points(self):
        spec = importlib.util.spec_from_file_location("portable_gateway", Path(settings.__file__).with_name("server.py"))
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        run = Mock(return_value="[]")
        for alias, expected in (("",["mac"]),("build-box",["mac","mini"])):
            with self.subTest(alias=alias), patch.dict(os.environ, GONGBANG_MINI_SSH=alias):
                self.assertEqual(list(settings.host_names()), expected)
                self.assertEqual([host["host"] for host in projects.project_request("GET",["api","projects"],{},run)],expected)
                self.assertCountEqual([call.args[0] for call in run.call_args_list], expected)
                run.reset_mock()
                with patch.object(subprocess, "run") as launch:
                    if not alias:
                        for operation in (lambda:server.run("mini",["true"]),lambda:delivery._host("mini","status",{})):
                            with self.assertRaisesRegex(ValueError, "SSH"):
                                operation()
                        launch.assert_not_called()
                    else:
                        launch.return_value.returncode = 0
                        launch.return_value.stdout = b"[]"
                        self.assertEqual(server.run("mini",["true"]),"[]")
                        launch.return_value.stdout = "{}"
                        self.assertEqual(delivery._host("mini","status",{}), {})
                        for call in launch.call_args_list:
                            args = call.args[0]
                            self.assertEqual(args[0],"ssh")
                            self.assertEqual(args[args.index("--")+1], alias)

if __name__ == "__main__":
    unittest.main()
