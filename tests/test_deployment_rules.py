import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import delivery
import delivery_host
import deployment_rules as rules
import project_ops as ops


class AdditionalEnvironments(unittest.TestCase):
    def setUp(self):
        configured = patch.dict(os.environ, GONGBANG_MINI_SSH="example-build")
        configured.start()
        self.addCleanup(configured.stop)
        self.spec = dict(name="app",repository="owner/app",mode="new",framework="node",branch="dev",resource="postgres",target="mini")
        self.body = dict(environment="staging",resource="postgres",branch="staging",target="mini",trigger="manual",paths=[])

    def test_independent_identity_and_filters(self):
        rule=rules.settings(self.spec,self.body)
        profile=dict(self.spec,**rule)
        self.assertNotEqual(delivery_host.identifier(self.spec),delivery_host.identifier(profile))
        self.assertEqual(delivery.normalize(profile)["environment"], "staging")
        manual=delivery.workflow(profile)
        self.assertIn('paths: [".gongbang/deploy/staging"]', manual)
        self.assertIn('refs/heads/gongbang-delivery-staging',manual)
        self.assertNotIn('workflow_dispatch', manual)
        self.assertIn('pull-requests: read', manual)
        self.assertIn('.merge_commit_sha == $sha', manual)
        self.assertIn('git show "$GITHUB_SHA:$marker"', manual)
        self.assertIn('--force-with-lease="$ref:$previous"', manual)
        self.assertIn('paths: ["src/**"]',delivery.workflow(dict(profile,trigger="push",paths=["src/**"])))
        for invalid in ({"branch":"dev"},{"paths":["../other"]},{"branch":"gongbang-rules/qa"}):
            with self.assertRaises(ValueError):
                rules.settings(self.spec,dict(self.body,**invalid))

    def test_review_then_manual_release_with_real_git(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path)
            remote=root/"remote.git"
            ops.git(root,"init","--bare",str(remote))
            src=root/"src";src.mkdir()
            ops.git(src,"init","-b","dev")
            (src/"README").write_text("base")
            ops.git(src,"add","README");ops.git(src,"commit","-m","base")
            ops.git(src,"push",str(remote),"dev")
            prs={}
            def gh(*args):
                head=args[args.index("--head")+1]
                if args[1]=="list":
                    return json.dumps([{"url":prs[head],"headRepositoryOwner":{"login":"owner"}}] if head in prs else [])
                prs[head]="https://github.com/owner/app/pull/"+str(len(prs)+1)
                return prs[head]
            with patch.object(ops,"remote_url",return_value=str(remote)), patch.object(ops,"gh",side_effect=gh):
                rule=rules.settings(self.spec,self.body)
                pr=rules.publish_change(self.spec,rule,False)
                self.assertEqual(pr,rules.publish_change(self.spec,rule,False))
                with self.assertRaisesRegex(ValueError,"먼저"):
                    rules.publish_change(self.spec,rule,True)
                review=next(iter(prs))
                sha=ops.git(remote,"rev-parse",review).stdout.strip()
                ops.git(remote,"update-ref","refs/heads/staging",sha)
                self.assertEqual("",rules.publish_change(self.spec,rule,False)["prUrl"])
                release=rules.publish_change(self.spec,rule,True)
                self.assertNotEqual(release["prUrl"],pr["prUrl"])
                ref=list(prs)[-1]
                self.assertEqual(ops.git(remote,"show",ref+":.gongbang/deploy/staging").stdout.strip(),sha)
                self.assertEqual(ops.git(remote,"rev-parse","dev").stdout,ops.git(src,"rev-parse","dev").stdout)

    def test_non_tip_ancestor_and_unrelated_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, dest = root/"checkout", root/"target"
            src.mkdir(); dest.mkdir()
            ops.git(src, "init", "-q", "-b", "staging")
            (src/"a").write_text("a"); ops.git(src,"add","a"); ops.git(src,"commit","-qm","one")
            first = ops.git(src,"rev-parse","HEAD").stdout.strip()
            (src/"a").write_text("b"); ops.git(src,"commit","-qam","two")
            head = ops.git(src,"rev-parse","HEAD").stdout.strip()
            ops.git(src,"switch","--orphan","unrelated")
            (src/"c").write_text("c"); ops.git(src,"add","c"); ops.git(src,"commit","-qm","unrelated")
            other = ops.git(src,"rev-parse","HEAD").stdout.strip()
            original = delivery_host.git
            def local(directory, spec, *args, **kw):
                args = [src.as_uri() if str(a).startswith('git@github.com:') else a for a in args]
                return original(directory, spec, *args, **kw)
            with patch.object(delivery_host, 'git', side_effect=local):
                local(dest, self.spec, "fetch","--depth=1",src.as_uri(),head)
                delivery_host.verify_branch(dest,self.spec,{"branchHead":head,"revision":first})
                with self.assertRaisesRegex(ValueError,"브랜치"):
                    delivery_host.verify_branch(dest,self.spec,{"branchHead":head,"revision":other})

    def test_changed_receipt_during_health_check_keeps_current(self):
        from contextlib import ExitStack
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as mocks:
            dest = Path(tmp)
            source = dict(self.spec,environment="staging")
            revision = "a"*40
            meta = dict(revision=revision,receipt="b"*40,branchHead=revision,image="sha256:"+"e"*64,run="23")
            before = {"container":"healthy-existing","revision":"c"*40,"status":"deployed"}
            delivery_host.save(dest/"state.json",before)
            for fn in ("docker","snapshot","healthy"):
                mock = mocks.enter_context(patch.object(delivery_host,fn))
                mock.return_value = MagicMock(stdout=b"sha256:test") if fn=="docker" else True
            cleanup = mocks.enter_context(patch.object(delivery_host,"remove_container"))
            mocks.enter_context(patch.object(delivery_host,"promotion",return_value=dict(meta,receipt="d"*40)))
            with self.assertRaisesRegex(ValueError,"새 배포"):
                delivery_host.deploy(source,dest,meta)
            self.assertEqual(delivery_host.read(dest/"state.json"),before)
            self.assertNotIn(before["container"],[c.args[0] for c in cleanup.call_args_list])

    def test_environment_resume_rechecks_state_under_project_lock(self):
        from contextlib import contextmanager
        from unittest.mock import MagicMock
        rule = dict(self.body, phase="preparing")
        project = dict(self.spec,phase="ready",environments={"staging":rule})
        locked = []
        @contextmanager
        def lock(spec):
            locked.append(True)
            try:
                yield
            finally:
                locked.pop()
        class Inline:
            def __init__(self, target, daemon):
                self.target = target
            def start(self):
                self.target()
        def complete(_, current, _rule):
            self.assertTrue(locked)
            current["environments"]["staging"] = dict(_rule, phase="prepared")
        with patch.object(rules.threading,"Thread",Inline),patch.object(ops,"lock",lock),patch.object(ops,"get",return_value=project),patch.object(rules,"handle",side_effect=complete) as handle:
            stale = dict(project,environments={"staging":dict(rule)})
            rules.resume(stale)
            rules.resume(stale)
            self.assertEqual(handle.call_count,1)

    def test_failed_environment_status_persisted_and_retryable(self):
        project = dict(self.spec)
        records = []
        def save(current,**changes):
            current.update(changes)
            records.append(current["environments"]["staging"]["phase"])
        with patch.object(ops,"save",side_effect=save), patch.object(ops,"workspace",return_value=None),patch.object(delivery,"prepare",side_effect=RuntimeError("secret-diagnostic")):
            with self.assertRaisesRegex(ValueError,"완료하지 못했습니다"):
                rules.handle("save-environment",project,self.body)
        self.assertEqual(records,["preparing","failed"])
        self.assertNotIn("secret",project["environments"]["staging"]["error"])
        with patch.object(delivery,"status",return_value={"health":"pending"}):
            current = rules.handle("environment-status",project,self.body)
            self.assertEqual(current["rulePhase"],"failed")
