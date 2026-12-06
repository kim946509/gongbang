import concurrent.futures
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import project_groups as groups
from files import directory_fd


class PhysicalWorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name).resolve()
        self.root=self.base/"Dev"/"actual"
        self.root.mkdir(parents=True)
        self.aliases=self.base/"managed"
        self.aliases.mkdir()
        self.addCleanup(patch.stopall)
        patch.dict(os.environ,GONGBANG_DATA=str(self.base/"state"),GONGBANG_IMPORT_ROOTS=str(self.base/"Dev")).start()
        patch.object(groups,"root",return_value=self.aliases).start()
        for name,repo in (("server","team/api"),("ios","team/mobile"),("ios-alternative","team/mobile")):
            path=self.root/name
            path.mkdir()
            self.git(path,"init","-q","-b","dev")
            self.git(path,"remote","add","origin","https://github.com/"+repo+".git")
            (path/"source.txt").write_text(name)
            self.git(path,"add",".")
            self.git(path,"commit","-qm","initial")
        self.items=[dict(name="api",folder="server",kind="server"),dict(name="mobile",folder="ios",kind="ios")]
        self.cfg=dict(revision=0,title="Grouped",members=self.items,directory=str(self.root))
        self.prefix=["api","project-groups","api","workspace"]
        self.saved=groups.save("api",self.cfg)["group"]

    def git(self,path,*args):
        return subprocess.check_output(["git","-C",str(path),"-c","core.hooksPath=/dev/null","-c","commit.gpgSign=false",
            "-c","user.name=fixture","-c","user.email=local@example.invalid",*args],text=True,stderr=subprocess.DEVNULL).strip()

    def api(self,method,tail,body=None):
        return groups.request(method,self.prefix+tail.split("/"),body or {})

    @unittest.skipUnless(os.geteuid()!=0 and (hasattr(os,"O_SEARCH") or hasattr(os,"O_PATH")),
                         "requires directory search descriptors and unprivileged mode checks")
    def test_root_beneath_search_only_ancestor_preserves_link_checks(self):
        ancestor=self.base/"traverse"
        project=ancestor/"selected"
        project.mkdir(parents=True)
        (project/"source.txt").touch()
        alias=self.base/"alias"
        alias.symlink_to(ancestor)
        ancestor.chmod(0o100)
        self.addCleanup(ancestor.chmod,0o700)
        with self.assertRaises(PermissionError):
            os.listdir(ancestor)
        with directory_fd(project) as fd:
            self.assertEqual(os.listdir(fd),["source.txt"])
        with self.assertRaises(OSError),directory_fd(alias/"selected"):
            self.fail("traversed intermediate link")
        with self.assertRaises(PermissionError),directory_fd(ancestor):
            self.fail("opened unreadable workspace root")

    def test_new_workspace_picker_checks_the_development_root_before_showing_a_prompt(self):
        route=["api","project-groups","folder-choice"]
        new=self.root.parent/"new-folder"
        with patch("folder_consent.request_folder",return_value={"status":"pending"}) as picker:
            self.assertEqual(groups.request("POST",route,{"directory":str(new)}),{"status":"pending"})
            picker.assert_called_once_with(str(new),setup=True)
            self.assertFalse(new.exists())
            for name in (self.root.parent,self.base,self.root.parent/".git",self.root.parent/".."/"outside"):
                with self.assertRaises(ValueError):
                    groups.request("POST",route,{"directory":str(name)})
            self.assertEqual(picker.call_count,1)

    def test_folder_prompt_is_tied_to_registered_group_even_when_listing_is_denied(self):
        endpoint=["api","project-groups","api"]
        with patch("folder_consent.request_folder",return_value={"status":"pending"}) as prompt, \
             patch("folder_consent.folder_status",return_value={"status":"idle"}) as status, \
             patch.object(groups,"physical_group",side_effect=PermissionError):
            self.assertEqual(groups.request("POST",endpoint+["authorize-root"],{}),{"status":"pending"})
            prompt.assert_called_once_with(str(self.root))
            self.assertEqual(groups.request("GET",endpoint+["folder-access"],{}),{"status":"idle"})
            status.assert_called_once_with(str(self.root))
            for method,parts,body in [("POST",endpoint+["authorize-root"],{"directory":"/"}),
                                       ("GET",endpoint+["authorize-root"],{}),
                                       ("POST",["api","project-groups","other","authorize-root"],{})]:
                with self.assertRaises(ValueError):
                    groups.request(method,parts,body)
            self.assertEqual(prompt.call_count,1)

    def test_native_only_root_aliases_discovery_and_uncommitted_files(self):
        self.assertEqual(groups.member_directory("api"),self.root/"server")
        self.assertEqual(groups.workspace_directory("api"),self.root)
        result=groups.request("POST",["api","project-groups","discover-root"],{"directory":str(self.root)})
        self.assertEqual({r["folder"] for r in result["folders"]},{"server","ios","ios-alternative"})
        (self.root/"AGENTS.md").write_text("local instructions")
        (self.root/"design").mkdir()
        (self.root/"design"/"intro.md").write_text("draft")
        (self.root/"ios"/"source.txt").write_text("uncommitted iOS")
        self.assertCountEqual(self.api("GET","files"),["AGENTS.md","design/intro.md","ios/source.txt","server/source.txt"])
        self.assertEqual(self.api("POST","read",{"path":"ios/source.txt"})["text"],"uncommitted iOS")
        self.assertIn("uncommitted iOS",self.api("GET","mobile/diff")["text"])
        self.assertIn("source.txt",self.api("GET","mobile/git")["text"])
        self.assertNotIn("source.txt",self.api("GET","git")["text"])
        previous=self.git(self.root/"server","rev-parse","HEAD")
        head=self.api("POST","mobile/commit",{"message":"commit original worktree"})["text"]
        self.assertEqual(self.api("GET","mobile/history")[0]["sha"],head)
        self.assertEqual(self.git(self.root/"ios","show","HEAD:source.txt"),"uncommitted iOS")
        self.assertEqual(self.git(self.root/"server","rev-parse","HEAD"),previous)
        self.assertEqual(self.git(self.root/"ios-alternative","show","HEAD:source.txt"),"ios-alternative")

    def test_paths_and_revisions_protect_originals(self):
        target=self.root/"AGENTS.md"; target.write_text("current")
        old=self.api("POST","read",{"path":"AGENTS.md"})
        target.write_text("CLI edit")
        with self.assertRaises(ValueError): self.api("POST","save",dict(old,path="AGENTS.md",text="stale"))
        rev=self.api("POST","read",{"path":"AGENTS.md"})["revision"]
        def save(text):
            try: return self.api("POST","save",dict(path="AGENTS.md",revision=rev,text=text))
            except ValueError: return None
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results=list(pool.map(save,["one","two"]))
        self.assertEqual(sum(bool(r) for r in results),1)
        self.api("POST","save",dict(path="design/new.md",revision=None,text="new note"))
        self.assertEqual((self.root/"design"/"new.md").read_text(),"new note")
        secret=self.base/"private";secret.write_text("outside")
        (self.root/"link").symlink_to(secret)
        (self.root/"outside").symlink_to(self.base)
        os.link(secret,self.root/"hard.txt")
        for name in ["ios-alternative/source.txt","../private","ios/.git/config","link","outside/private","hard.txt"]:
            with self.subTest(name=name):
                for act in ("read","save"):
                    with self.assertRaises((OSError,ValueError)):
                        self.api("POST",act,{"path":name,"text":"overwritten","revision":None})
        self.assertEqual(secret.read_text(),"outside")
        self.assertNotIn("hard.txt",self.api("GET","files"))
        self.git(self.root/"ios","remote","set-url","origin","https://github.com/new/owner.git")
        with self.assertRaises(ValueError):groups.member_directory("mobile")
        with self.assertRaises(ValueError):self.api("GET","files")

    def test_rejects_sensitive_content_and_untrusted_root(self):
        for value in (str(self.base),str(self.base/"Dev"),"/",str(Path.home()),"../actual"):
            with self.subTest(value=value),self.assertRaises(ValueError):groups.discover(value)
        (self.base/"Dev"/".hidden").mkdir()
        (self.base/"Dev"/"link").symlink_to(self.root)
        for path in [self.base/"Dev"/".hidden",self.base/"Dev"/"link"]:
            with self.assertRaises(ValueError):groups.discover(str(path))
        files=["AuthKey_fake.p8","config.env","credentials.json"]
        for name in files:(self.root/name).write_text("private")
        (self.root/"ios"/"build").mkdir()
        (self.root/"ios"/"build"/"out").write_text("build")
        private='-----BEGIN PRIVATE KEY-----'
        (self.root/"ios"/"source.txt").write_text(private)
        with self.assertRaises(ValueError):self.api("POST","read",{"path":"ios/source.txt"})
        with self.assertRaises(ValueError):self.api("POST","save",{"path":"ios/scratch.md","text":private,"revision":None})
        with self.assertRaises(ValueError):self.api("POST","mobile/commit",{"message":"unsafe"})
        self.assertNotIn(private,self.api("GET","mobile/diff")["text"])
        self.assertNotIn("ios/build/out",self.api("GET","files"))
        for name in files:
            self.assertNotIn(name,self.api("GET","files"))
            with self.assertRaises(ValueError):self.api("POST","read",{"path":name})

    def test_fair_file_limit_and_rebinding_invalidates_open_file(self):
        for i in range(2030):(self.root/"server"/f"file-{i}.txt").write_text("x")
        files=self.api("GET","files")
        self.assertEqual(len(files),2000)
        self.assertIn("ios/source.txt",files)
        old=self.api("POST","read",{"path":"ios/source.txt"})["revision"]
        (self.root/"ios-alternative"/"source.txt").write_text("ios")
        changed=[self.items[0],dict(self.items[1],folder="ios-alternative")]
        with groups.role_lock(groups.key("mobile"),False),self.assertRaises(ValueError):
            groups.save("api",dict(self.cfg,revision=self.saved["revision"],members=changed))
        groups.save("api",dict(self.cfg,revision=self.saved["revision"],members=changed))
        with self.assertRaises(ValueError):
            self.api("POST","save",{"path":"ios-alternative/source.txt","revision":old,"text":"stale"})


if __name__=="__main__":
    unittest.main()
