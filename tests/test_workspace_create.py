import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"live"))
import project_groups as groups
import workspace_create as create


class CreateWorkspaceTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name).resolve()
        self.dev=self.home/"Developer"
        self.dev.mkdir()
        env=patch.dict(os.environ,HOME=str(self.home),GONGBANG_DATA=str(self.home/"state"),
                       GONGBANG_IMPORT_ROOTS=str(self.dev))
        env.start();self.addCleanup(env.stop)
        self.remotes={}
        self.creations=[]
        self.git_calls=[]
        self.fail_clone=None
        self.seed=self.home/"origin"
        self.seed.mkdir()
        subprocess.run(["git","init","-qb","main",str(self.seed)],check=True)
        (self.seed/"README.md").write_text("source")
        subprocess.run(["git","-C",str(self.seed),"add","README.md"],check=True)
        subprocess.run(["git","-C",str(self.seed),"-c","user.name=Test","-c","user.email=test@local",
                        "-c","commit.gpgSign=false","commit","-qm","seed"],check=True)
        git=create.ops.git
        def clone(path,*args,**kw):
            if "clone" not in args:
                return git(path,*args,**kw)
            remote, dest=args[-2:]
            self.git_calls.append(remote)
            if self.fail_clone==remote:
                self.fail_clone=None
                raise ValueError("임시 연결 중단")
            git(None,"clone","--local","--", str(self.seed), dest)
            return git(Path(dest),"remote","set-url","origin",remote)
        def new_repo(*args):
            self.assertEqual(args[:2],("repo","create"))
            self.assertIn("--private",args);self.assertIn("--add-readme",args)
            self.assertNotIn(args[2],self.remotes)
            self.creations.append(args[2])
            self.remotes[args[2]]=dict(full_name=args[2],private=True,description=args[-1])
        for stub in (patch.object(create.ops,"gh",side_effect=new_repo),patch.object(create.ops,"git",side_effect=clone),
                     patch.object(create,"remote_info",side_effect=self.remotes.get)):
            stub.start();self.addCleanup(stub.stop)

    def repo(self, folder, name):
        folder.parent.mkdir(parents=True,exist_ok=True)
        subprocess.run(["git","clone","-q",str(self.seed),str(folder)],check=True)
        subprocess.run(["git","-C",str(folder),"remote","set-url","origin","https://github.com/team/"+name+".git"],check=True)

    def submit(self, folder, rows, layout="multi", name="demo", **options):
        return groups.request("POST",["api","project-groups","prepare","workspace"],
                              dict(name=name,title="Sample",layout=layout,directory=str(folder),members=rows,**options))["group"]

    def test_existing_new_and_clone_share_one_root_with_recoverable_remote_create(self):
        root=self.dev/"native"
        self.repo(root/"api","api")
        (root/"api"/"working.md").write_text("uncommitted")
        self.remotes["team/design"]=dict(full_name="team/design")
        rows=[dict(mode="existing",folder="api",kind="server"),dict(mode="new",folder="ios",repository="team/phone",kind="ios"),
              dict(mode="import",folder="docs",repository="team/design",kind="docs")]
        self.fail_clone="https://github.com/team/design.git"
        with self.assertRaisesRegex(ValueError,"임시"):
            self.submit(root,rows)
        self.assertFalse(groups.inventory()["groups"])
        self.assertTrue((root/"ios"/"README.md").exists())
        group=self.submit(root,rows)
        self.assertEqual(self.creations,["team/phone"])
        self.assertEqual(self.git_calls.count("https://github.com/team/phone.git"),1)
        self.assertEqual([(m["name"],m["folder"],m["kind"]) for m in group["members"]],
                         [("demo","api","server"),("demo-ios","ios","ios"),("demo-docs","docs","docs")])
        self.assertEqual(groups.workspace_directory("demo"),root)
        self.assertEqual(groups.member_directory("demo-docs"),root/"docs")
        self.assertEqual((root/"api"/"working.md").read_text(),"uncommitted")
        self.assertEqual(self.submit(root,rows),group)
        self.assertFalse((self.home/".gongbang/projects/demo").exists())

    def test_single_new_root_and_fresh_git(self):
        root=self.dev/"new"
        group=self.submit(root,[dict(mode="new",folder="code",repository="team/app")],"single")
        self.assertEqual(group["directory"],str(root));self.assertEqual(len(group["members"]),1)
        self.assertEqual(groups.repository(root/"code"),"team/app")
        self.assertEqual(self.creations,["team/app"])

    def test_preview_validated_before_creation_saved_once_and_local(self):
        import project_views as views
        rows=[dict(mode="new",folder="api",repository="team/server"),dict(mode="new",folder="client",repository="team/ui")]
        root=self.dev/"demo"
        address="https://demo.example/site"
        with patch.dict(os.environ,GONGBANG_ORIGIN="https://studio.example"):
            with self.assertRaises(ValueError):
                self.submit(root,rows,previewUrl="https://studio.example/")
            self.assertFalse(self.creations)
            self.assertFalse(root.exists())
            self.submit(root,rows,previewUrl=address)
            self.submit(root,rows,previewUrl=address)
            route=["api","project-views","mac","demo"]
            self.assertEqual(views.request("GET",route,{}),dict(configured=False,revision=1,hiddenTabs=[],previewUrl=address))
            self.assertEqual(self.creations,["team/server","team/ui"])
            local=self.dev/"local"
            local.mkdir()
            target=["api","project-groups","local-demo","local"]
            body=dict(revision=0,directory=str(local),title="Local",previewUrl=address)
            for _ in range(2):
                self.assertEqual(groups.request("POST",target,body)["group"]["directory"],str(local))
            self.assertEqual(views.request("GET",[*route[:-1],"local-demo"],{})["previewUrl"],address)

    def test_preflight_never_replaces_existing_folder_or_foreign_repository(self):
        root=self.dev/"demo"
        root.mkdir()
        (root/"occupied").mkdir()
        self.remotes["team/taken"]=dict(full_name="team/taken",private=True,description="someone else's repo")
        rows=[dict(mode="new",folder="fresh",repository="team/new"),dict(mode="new",folder="occupied",repository="team/taken")]
        with self.assertRaises(ValueError):
            self.submit(root,rows)
        rows[1]["folder"]="else"
        with self.assertRaises(ValueError):
            self.submit(root,rows)
        rows[1]["folder"]="../escape"
        with self.assertRaises(ValueError):
            self.submit(root,rows)
        with self.assertRaises(ValueError):
            self.submit(self.home/"outside",[rows[0]],"single")
        self.assertFalse((root/"fresh").exists())
        self.assertFalse(self.creations)

    def test_concurrent_empty_folder_survives_publication(self):
        root=self.dev/"race"
        (root/"pending").mkdir(parents=True)
        (root/"pending"/"README.md").write_text("prepared")
        (root/"chosen").mkdir()
        with create.files.directory_fd(root) as fd,self.assertRaises(ValueError):
            create.publish(fd,"pending","chosen")
        self.assertFalse(list((root/"chosen").iterdir()))
        self.assertTrue((root/"pending"/"README.md").is_file())
