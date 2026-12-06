import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import project_groups as groups
import terminal_live


class LocalProjectTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.dev=self.home/"Developer"
        self.project=self.dev/"nested"/"actual"
        self.project.mkdir(parents=True)
        self.managed=self.home/"managed"
        self.managed.mkdir()
        self.enter(patch.dict(os.environ,GONGBANG_DATA=str(self.home/"state"),GONGBANG_IMPORT_ROOTS=str(self.dev)))
        self.enter(patch.object(groups,"root",return_value=self.managed))
        self.route=["api","project-groups","studio"]
        self.body=dict(revision=0,directory=str(self.project),title="공방")

    def enter(self,ctx):
        ctx.start()
        self.addCleanup(ctx.stop)

    def register(self):
        return groups.request("POST",self.route+["local"],self.body)["group"]

    def api(self,method,action,body=None):
        return groups.request(method,self.route+["workspace",action],body or {})

    def test_unborn_git_origin_optional_and_original_source_terminal(self):
        subprocess.run(["git","init","--quiet","-b","main",str(self.project)],check=True)
        (self.project/"README.md").write_text("uncommitted")
        (self.project/".env").write_text("private")
        (self.project/"credentials.json").write_text("private")
        (self.project/"unsafe").write_text("-----BEGIN PRIVATE KEY-----")
        (self.project/"link").symlink_to(self.home)
        external=self.home/"external";external.write_text("private")
        os.link(external,self.project/"hard")
        subprocess.run(["git","init","--quiet",str(self.project/"other")],check=True)
        (self.project/"other"/"private.txt").touch()
        result=self.register()
        self.assertEqual((result["mode"],result["members"][0]["repository"]),("local",""))
        self.assertIn(result,groups.inventory()["groups"])
        self.assertEqual(groups.workspace_directory("studio"),self.project)
        self.assertEqual(groups.member_directory("studio"),self.project)
        self.assertEqual(terminal_live._directory("group","studio"),self.project)
        self.assertFalse(groups.server_allowed("mac","studio"))
        self.assertCountEqual(self.api("GET","files"),["README.md","unsafe"])
        opened=self.api("POST","read",dict(path="README.md"))
        self.assertEqual(opened["text"],"uncommitted")
        self.api("POST","save",dict(path="README.md",revision=opened["revision"],text="original edited"))
        self.assertEqual((self.project/"README.md").read_text(),"original edited")
        for path in [".env","credentials.json","unsafe","link/external","hard","other/private.txt"]:
            with self.subTest(path=path),self.assertRaises((OSError,ValueError)):
                self.api("POST","read",dict(path=path))
        self.assertIn("main",self.api("GET","git")["text"])
        self.assertEqual(self.api("GET","history"),[])
        self.assertEqual(subprocess.check_output(["git","-C",self.project,"remote"]),b"")
        self.assertFalse((self.managed/"studio").exists())
        with self.assertRaises(ValueError):
            self.register()
        groups.request("POST",self.route,dict(revision=result["revision"],members=[]))
        self.assertEqual((self.project/"README.md").read_text(),"original edited")

    def test_root_identity_aliases_and_plain_folder(self):
        (self.project/"note.txt").touch()
        result=self.register()
        with self.assertRaises(ValueError):
            groups.request("POST",self.route[:-1]+["other","local"],self.body)
        self.assertEqual(self.api("GET","files"),["note.txt"])
        self.assertFalse(self.api("GET","git")["versioned"])
        self.project.rename(self.project.with_name("old"))
        self.project.mkdir()
        with self.assertRaises(ValueError):
            groups.workspace_directory("studio")
        self.project.rmdir()
        self.project.symlink_to(self.project.with_name("old"))
        with self.assertRaises(ValueError):
            self.api("GET","files")
        groups.request("POST",self.route,dict(revision=result["revision"],members=[]))
        for path in [self.dev,self.home,self.project]:
            with self.subTest(path=path),self.assertRaises(ValueError):
                groups.request("POST",self.route+["local"],dict(self.body,directory=str(path)))

    def test_original_without_git_tracks_only_visible_text_against_durable_first_observation(self):
        (self.project/'a.py').write_text('first')
        (self.project/'old.txt').write_text('old')
        self.register()
        first=self.api('GET','git')
        self.assertEqual(first['changes'],[])
        self.assertEqual(first['files'],['a.py','old.txt'])
        (self.project/'a.py').write_text('revised')
        (self.project/'old.txt').unlink()
        (self.project/'new.ts').write_text('const added = 1')
        (self.project/'.env').write_text('hidden')
        (self.project/'out').mkdir()
        (self.project/'out'/'bundle.js').write_text('generated')
        result=self.api('GET','git')
        self.assertEqual(result['changes'],[{'path':'a.py','status':'수정'},{'path':'new.ts','status':'추가'},
                                            {'path':'old.txt','status':'삭제'}])
        self.assertEqual(result['baselineAt'],first['baselineAt'])
        (self.project/'a.py').write_text('x'*60001)
        self.assertIn({'path':'a.py','status':'비교 제외'},self.api('GET','git')['changes'])
        self.assertEqual(self.api('GET','history'),[])
        self.assertFalse(self.api('GET','diff')['versioned'])
        with self.assertRaisesRegex(ValueError,'Git 저장소'):
            self.api('POST','commit',{'message':'not applicable'})
        self.assertFalse((self.project/'.git').exists())

    def test_original_source_insights_browser_models_next_pages_and_internal_imports(self):
        self.register()
        (self.project/'app'/'notes').mkdir(parents=True)
        (self.project/'package.json').write_text('{"dependencies":{"next":"1"}}')
        (self.project/'app/page.tsx').write_text('import entry from "./notes/page"; export default ()=><a href="/notes/">a</a>')
        (self.project/'app/notes/page.tsx').write_text("""
            type Item = { title: string; }
            type Notes = { entries: Item[]; }
            localStorage.setItem('sample-key-not-returned',JSON.stringify(value));
            // sessionStorage.setItem('ignored','ignored');
        """)
        data=self.api('GET','insights')
        self.assertEqual(data['tables'],[])
        self.assertEqual(data['browserStorage'],[dict(path='app/notes/page.tsx',kind='localStorage',operations=['setItem'])])
        self.assertNotIn('sample-key-not-returned',str(data))
        self.assertEqual(data['modelRelations'],[dict(path='app/notes/page.tsx',source='Notes',target='Item',column='entries')])
        self.assertEqual(data['imports'],[dict(source='app/page.tsx',target='app/notes/page.tsx')])
        self.assertEqual([(row['path'],row['links']) for row in data['pages']],[('/', ['/notes']),('/notes',[])])
        from insights import insights
        self.assertEqual(data,insights('mac','studio',lambda *args: self.fail('read unmanaged copy')))

    def test_linked_worktree_requires_reciprocal_metadata_in_development_root(self):
        source=self.dev/'main'
        subprocess.run(['git','init','-q','-b','main',source],check=True)
        subprocess.run(['git','-C',source,'-c','user.name=Test','-c','user.email=test@localhost',
                        'commit','--allow-empty','-qm','initial'],check=True)
        subprocess.run(['git','-C',source,'worktree','add','-q','-b','feature',self.project],check=True)
        self.register()
        (self.project/'example.py').write_text('pass')
        status=self.api('GET','git')
        self.assertFalse(status['canCommit'])
        self.assertIn('feature',status['text'])
        self.assertIn('example.py',status['text'])
        self.assertEqual(self.api('GET','history')[0]['subject'],'initial')
        with self.assertRaisesRegex(ValueError,'로컬 Git'):
            self.api('POST','commit',{'message':'invalid'})
        (self.project/'.git').write_text('gitdir: '+str(source/'.git')+'\n')
        with self.assertRaisesRegex(ValueError,'개발 경로'):
            self.api('GET','git')

    def test_preserves_existing_origin_on_registration(self):
        subprocess.run(["git","init","--quiet",str(self.project)],check=True)
        original="git@github.com:example/studio.git"
        subprocess.run(["git","-C",self.project,"remote","add","origin",original],check=True)
        result=self.register()
        self.assertEqual(result["members"][0]["repository"],"example/studio")
        self.assertEqual(subprocess.check_output(["git","-C",self.project,"config","--get","remote.origin.url"],text=True).strip(),original)
        self.assertEqual(self.api("GET","history"),[])


if __name__=="__main__":
    unittest.main()
