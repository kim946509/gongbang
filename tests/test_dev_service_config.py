from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import dev_service_config as config
import folder_import
import project_groups as groups
import project_ops as ops
import project_views as views
import projects
import workspace_create


class ServiceConfiguration(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name).resolve()
        self.dev=self.home/"Developer"
        self.dev.mkdir()
        env=patch.dict(os.environ,HOME=str(self.home),GONGBANG_IMPORT_ROOTS=str(self.dev),
                       GONGBANG_DATA=str(self.home/"state"), GONGBANG_PROJECT_ROOT=str(self.home/"managed"),
                       GONGBANG_ORIGIN="https://studio.example")
        env.start()
        self.addCleanup(env.stop)
        self.web=dict(name="web",member="site",port=3000,hostPort=0,command="npm run dev",url="")
        self.route=["api","project-views","mac","site"]

    def source(self,name):
        path=self.dev/name
        path.mkdir()
        return path

    def test_managed_creation_atomic_before_checkout_and_retry_preserves_edits(self):
        data=dict(name="site",branch="dev",mode="new",target="mac",resource="none",framework="node",
                  repository="team/site",creationId="d"*32,previewUrl="https://app.example",devServices=[self.web])
        with patch.object(ops,"submit") as launch:
            with patch.object(views,"initial_preview",side_effect=sqlite3.OperationalError("write interrupted")),self.assertRaises(sqlite3.OperationalError):
                ops.create(data)
            self.assertIsNone(ops.get("site"))
            self.assertNotIn("devServices",views.request("GET",self.route,{}))
            ops.create(data)
            result=views.request("GET",self.route,{})
            self.assertEqual(result["devServices"],[self.web])
            self.assertEqual((result["revision"],result["previewUrl"]),(1,data["previewUrl"]))
            with self.assertRaises(ValueError), config.workspace("site"):
                self.fail("a missing checkout became executable")
            newer=views.request("POST",self.route,dict(revision=1,devServices=[dict(self.web,port=4000)]))
            ops.create(data)
            self.assertEqual(views.request("GET",self.route,{}),newer)
            launch.assert_called_once()

    def test_original_group_and_local_folder_have_separate_validated_service_members(self):
        path=self.source("source")
        for folder in ("ui","api"):
            child=path/folder
            subprocess.run(["git","init","-q",child],check=True)
            ops.git(child,"remote","add","origin","https://github.com/team/"+folder)
        rows=[dict(mode="existing",folder=folder,kind="server") for folder in ("ui","api")]
        back=dict(self.web,name="api",member="api",port=8000,command="python -m http.server 8000")
        workspace_create.create_workspace(dict(name="site",directory=str(path),layout="multi",members=rows,
                                               devServices=[dict(self.web,member="ui"),back]))
        saved=views.request("GET",self.route,{})
        self.assertEqual([s["member"] for s in saved["devServices"]],["site","site-api"])
        with config.workspace("site") as bound:
            self.assertEqual(bound["members"],{"site":path/"ui","site-api":path/"api"})
            self.assertEqual(config.read("site",bound),saved["devServices"])
        with self.assertRaises(ValueError),config.workspace("site-api"):
            self.fail("member name cannot bypass the project scope")
        with self.assertRaises(ValueError):
            views.request("POST",self.route,dict(revision=1,devServices=[dict(back,member="../outside")]))
        single=self.source("local")
        route=["api","project-groups","notes"]
        created=groups.request("POST",[*route,"local"],dict(title="Notes",directory=str(single),revision=0,
                              devServices=[dict(self.web,member="",command="")]))
        with config.workspace("notes") as bound:
            self.assertEqual(bound["members"],{"notes":single})
            self.assertEqual(config.read("notes",bound)[0]["member"],"notes")
        groups.request("POST",route,dict(revision=created["revision"],members=[]))
        groups.request("POST",[*route,"local"],dict(title="Notes",directory=str(single),revision=0))
        with config.workspace("notes") as bound:
            self.assertEqual(config.read("notes",bound),[])

    def test_raw_folder_and_copy_api_initialization_stale_revision_and_inode_replacement(self):
        for name in ("site","raw"):
            service=dict(self.web,member=name)
            if name=="site":
                folder_import.create(dict(name=name,mode="blank",devServices=[service]))
            else:
                projects.project_request("POST",["api","projects","mac"],dict(project=name,devServices=[service]),
                                         Mock(side_effect=AssertionError("remote not needed")))
            with config.workspace(name) as bound:
                self.assertEqual(config.read(name,bound),[service])
        def edit(port):
            try:
                views.request("POST",self.route,dict(revision=1,devServices=[dict(self.web,port=port)]))
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(edit,[3100,3200]),[True,False])
        changed=views.request("GET",self.route,{})
        self.assertEqual(changed["revision"],2)
        reset=views.request("POST",self.route,dict(revision=2,resetTabs=True))
        self.assertEqual(changed,reset)
        raw=groups.root()/"site"
        raw.rename(groups.root()/"archived")
        raw.mkdir()
        with config.workspace("site") as bound:
            self.assertEqual(config.read("site",bound),[])
        self.assertNotIn("devServices",views.request("GET",self.route,{}))

    def test_unsafe_commands_and_invalid_ports_rejected_before_checkout_or_writes(self):
        for override in (dict(name="A/B"),dict(member="/outside"),dict(port=True),dict(port=65536),dict(hostPort=80),
                         dict(command="npm run dev && npm test"),dict(command="sh -c test"),dict(command="HOME=/tmp node"),
                         dict(url="https://user:pass@preview.example"),dict(url="https://preview.example/?token=private"),
                         dict(command="npm run dev --api-key fake"),dict(name=[]),dict(url="https://studio.example")):
            with self.subTest(override=override),self.assertRaises(ValueError):
                folder_import.create(dict(name="site",mode="blank",devServices=[dict(self.web,**override)]))
        self.assertFalse((groups.root()/"site").exists())
        rows=config.validate([dict(self.web,member="site"),dict(self.web,name="second",member="")],
                             "site",["site","site-site"],folders={"ui":"site","site":"site-site"})
        self.assertEqual([r["member"] for r in rows],["site-site","site"])
        with self.assertRaises(ValueError):
            config.validate([dict(self.web,hostPort=8100),dict(self.web,name="two",hostPort=8100)],"site",["site"])
        with self.assertRaises(ValueError):
            views.request("POST",["api","project-views","mini","site"],dict(revision=0,devServices=[self.web]))


if __name__ == "__main__":
    unittest.main()
