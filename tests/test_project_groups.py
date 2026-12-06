import concurrent.futures
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import auto_deploy
import project_groups as groups


class ProjectGroupsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.projects = self.home / "projects"
        self.projects.mkdir()
        self.addCleanup(patch.stopall)
        patch.object(groups,"root",return_value=self.projects).start()
        patch.dict(os.environ, GONGBANG_DATA=str(self.home/"state")).start()
        self.repo("server","https://github.com/team/backend.git")
        self.repo("phone","git@github.com:team/app.git")
        self.repo("guide","ssh://git@github.com:22/team/handbook")
        self.members = [dict(name="server",label="API",kind="server"),
                        dict(name="phone",label="iPhone",kind="ios",workflow="testflight.yml",branch="dev"),
                        dict(name="guide",label="문서",kind="docs")]

    def git(self, name, *args):
        return subprocess.check_output(["git","-C",str(self.projects/name),*args],text=True,stderr=subprocess.DEVNULL)

    def repo(self, name, origin=None):
        (self.projects/name).mkdir()
        self.git(name,"init","-q")
        if origin:
            self.git(name,"remote","add","origin",origin)

    def save(self, rev=0, **extra):
        return groups.request("POST",["api","project-groups","server"],
                              dict(dict(revision=rev,title="Weather",members=self.members),**extra))

    def test_lookup_uses_real_checkout_and_effective_github_origin(self):
        self.repo("missing")
        self.repo("foreign","https://example.org/team/else.git")
        self.repo("credential","https://user:fixture@github.com/team/private.git")
        self.repo("rewritten","https://github.com/team/rewrite")
        self.git("rewritten","config","url.https://example.org/.insteadOf","https://github.com/")
        (self.projects/"link").symlink_to(self.projects/"phone")
        result = groups.request("GET",["api","project-groups"],{})
        self.assertEqual({c["name"]:c["repository"] for c in result["candidates"]},
                         {"server":"team/backend","phone":"team/app","guide":"team/handbook"})
        self.assertEqual(result["groups"],[])

    def test_app_can_be_primary_and_all_members_stay_separate(self):
        saved = groups.save("phone",dict(revision=0,title="Mobile",members=self.members))["group"]
        self.assertGreater(saved["revision"],0)
        self.assertEqual(saved["primary"],"phone")
        self.assertEqual(groups.inventory()["groups"],[saved])
        with self.assertRaises(ValueError):
            self.save()
        for host, name, permitted in [("mac","SERVER",True),("mac","Phone",False),("mac","guide",False),
                                      ("mini","phone",True),("mac","other",True)]:
            self.assertEqual(groups.server_allowed(host,name),permitted)
        removed = groups.save("phone",dict(revision=saved["revision"],members=[]))
        self.assertIsNone(removed["group"])
        self.assertTrue(groups.server_allowed("mac","phone"))
        self.assertTrue(all((self.projects/m["name"]/".git").exists() for m in self.members))
        self.assertEqual(self.git("phone","remote","get-url","origin").strip(),"git@github.com:team/app.git")
        fresh = groups.save("phone",dict(revision=0,title="Mobile",members=self.members))
        self.assertGreater(fresh["revision"],saved["revision"])

    def test_snapshot_validates_identity_and_unlinks_inaccessible_remote(self):
        old = self.save()["group"]
        wrong = [dict(m) for m in self.members]
        for field,value in [("workflow","../test.yml"),("branch","-w"),("kind","special"),("repository","other/repo")]:
            wrong[1] = dict(self.members[1],**{field:value})
            with self.subTest(field=field),self.assertRaises(ValueError):
                self.save(old["revision"],members=wrong)
        self.git("phone","remote","set-url","origin","https://github.com/team/replaced")
        with patch.object(groups.ops,"gh") as gh:
            with self.assertRaises(ValueError):
                groups.runs("server","phone")
            gh.assert_not_called()
        with self.assertRaises(ValueError):
            self.save(old["revision"])
        new = self.save(old["revision"],members=[self.members[0],self.members[2]])["group"]
        self.assertEqual([m["name"] for m in new["members"]],["server","guide"])
        self.assertTrue(groups.server_allowed("mac","phone"))

    def test_runs_use_pinned_repository_and_named_workflow_and_branch(self):
        self.save()
        with patch.object(groups.ops,"gh",return_value='[{"number":8,"conclusion":"success"}]') as gh:
            result=groups.request("GET",["api","project-groups","server","runs","phone"],{})
            self.assertEqual(result["runs"][0]["number"],8)
            self.assertEqual(result["workflowUrl"],"https://github.com/team/app/actions/workflows/testflight.yml")
            args=gh.call_args.args
            self.assertEqual(args[:2],("run","list"))
            for flag,value in [("--repo","github.com/team/app"),("--workflow","testflight.yml"),("--branch","dev")]:
                self.assertEqual(args[args.index(flag)+1],value)
            with self.assertRaises(ValueError):
                groups.runs("server","guide")
            self.assertEqual(gh.call_count,1)

    def test_concurrent_full_snapshots_preserve_one_winner(self):
        rev=self.save()["revision"]
        barrier=threading.Barrier(2)
        def race(title):
            barrier.wait()
            try:
                return self.save(rev,title=title)["group"]["title"]
            except ValueError:
                return None
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            answers=list(pool.map(race,["one","two"]))
        winner,=[v for v in answers if v]
        self.assertEqual(groups.inventory()["groups"][0]["title"],winner)

    def test_running_operation_and_queued_deployment_cannot_cross_role_change(self):
        with groups.server_mutation("mac","phone"):
            with self.assertRaises(ValueError):
                self.save()
        self.save()
        with self.assertRaises(ValueError):
            with groups.server_mutation("mac","phone"):
                self.fail("restricted command started")
        db=lambda:sqlite3.connect(self.home/"jobs.sqlite")
        auto_deploy.initialize(db)
        auto_deploy.policy(db,"mac","phone",{"enabled":True})
        auto_deploy.committed(db,"mac","phone","123abcd")
        self.assertEqual(auto_deploy.policy(db,"mac","phone")["jobs"],[])
        with db() as con:
            con.execute("INSERT INTO deploy_jobs(host,project,revision,status,detail) VALUES('mac','phone','abc','queued','')")
        # Run the actual worker loop synchronously and stop when it next idles.
        class EndLoop(Exception):
            pass
        with patch.object(auto_deploy,"Thread") as thread,patch.object(auto_deploy.wake,"wait",side_effect=EndLoop):
            auto_deploy.start(db, lambda *_a,**_k:self.fail("Docker mutation started"))
            with self.assertRaises(EndLoop):
                thread.call_args.kwargs["target"]()
        self.assertEqual(auto_deploy.policy(db,"mac","phone")["jobs"][0][1],"skipped")


if __name__ == "__main__":
    unittest.main()
