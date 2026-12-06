"""Manager reads and approved changes follow the same project and catalog boundaries as the screens."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'live'))
import catalog_live as catalog
import manager_capabilities as caps
import project_groups as groups


class ManagerCapabilitiesTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.source=self.base/'Developer'/'sample'
        self.source.mkdir(parents=True)
        env=patch.dict(os.environ,GONGBANG_DATA=str(self.base/'state'),GONGBANG_IMPORT_ROOTS=str(self.source.parent))
        env.start();self.addCleanup(env.stop)
        mock=patch.object(groups,'root',return_value=self.base/'managed');mock.start();self.addCleanup(mock.stop)
        self.config=groups.save('app',{'revision':0,'title':'Sample','directory':str(self.source)},local=True)['group']

    def test_confirmed_project_rename_preserves_root_and_checks_revision(self):
        args=dict(project='app',revision=self.config['revision'],title='New title')
        renamed=caps.execute('rename_project',args)
        self.assertEqual(renamed['title'],'New title')
        self.assertEqual(groups.workspace_directory('app'),self.source)
        with self.assertRaises(ValueError):caps.execute('rename_project',args)
        with self.assertRaises(ValueError):caps.execute('rename_project',dict(args,directory='/tmp'))

    def test_revoked_operation_is_not_offered_or_executable(self):
        from agent_permissions import permission_request
        with catalog.database() as con:
            agent = catalog.system_agents(con)["프로젝트"]
        permission_request(agent, {"id":"rename_project","enabled":False,"revision":0})
        self.assertNotIn("rename_project",[spec["action"] for spec in caps.action_specs()])
        with self.assertRaisesRegex(ValueError,"권한"):
            caps.execute("rename_project",dict(project="app",revision=self.config["revision"],title="New title"))
        with groups.database() as con:
            self.assertEqual(groups.group(con,"app")["title"],"Sample")

    def test_evidence_redacts_logs_and_distinguishes_component(self):
        record={'project':'app','host':'mac'}
        server={'name':'app-server','kind':'server'}
        with patch('monitoring.group_report',return_value={'target':'mini','logs':'ERROR private data\nWARN restricted','message':''}) as report:
            result=caps._details('로그',record,server,'')
            self.assertEqual((result['lines'],result['errors'],result['warnings']),(2,1,1))
            self.assertNotIn('private',str(result))
            self.assertEqual(report.call_args.args[-3:],('app','app-server','logs'))
            result=caps._details('로그',record,dict(server,kind='ios'),'')
            self.assertIn('state',result)
            self.assertEqual(report.call_count,1)

    def test_latest_sample_preserves_units_and_missing_probe(self):
        with patch('monitoring.group_report',return_value={'samples':[[7,.4,391.7,None]]}):
            data=caps._details('모니터링',{'project':'app','host':'mac'},{'name':'server','kind':'server'},'')
        self.assertEqual(data['latest'],dict(unixTimeSeconds=7,cpuPercent=.4,memoryMiB=391.7,latencyMs=None))

    def test_group_name_and_member_label_select_the_ios_logs(self):
        group={"project":"atlas","title":"Atlas","host":"mac","members":[
            {"name":"atlas","label":"서버","kind":"server"},
            {"name":"atlas-app","label":"iOS 앱","kind":"ios"}]}
        with patch.object(caps,"project_index",return_value={"projects":[group]}), patch("monitoring.group_report") as report:
            data=caps.snapshot("로그","Atlas iOS 앱의 로그를 조회해 줘")
            self.assertEqual([p["component"] for p in data["observations"]],["atlas-app"])
            report.assert_not_called()

    def test_custom_roles_can_change_and_system_roles_are_fixed(self):
        with catalog.database() as con:
            member=catalog.new_agent('보조','이전 역할','worker','Hermes')
            catalog.put(con,'agents',member)
            fixed=catalog.get(con,'agents',catalog.system_agents(con)['Git'])
        with self.assertRaises(ValueError):
            caps.execute('update_agent_duty',{'id':fixed['id'],'revision':caps.fingerprint(fixed),'duty':'수정'})
        args={'id':member['id'],'revision':caps.fingerprint(member),'duty':'자료를 정리합니다.'}
        self.assertEqual(caps.proposal_target('update_agent_duty',args),'보조')
        self.assertEqual(caps.execute('update_agent_duty',args)['duty'],args['duty'])
        with self.assertRaises(ValueError):caps.execute('update_agent_duty',args)
        with self.assertRaises(ValueError):caps.proposal_target('update_agent_duty',args)

    def test_roster_deduplicates_group_and_separates_same_named_hosts(self):
        folders=[{"host":"mac","projects":["app","local","local"]},{"host":"mini","projects":["app"]}]
        with patch.object(caps,"_run",object()),patch("projects.project_request",return_value=folders) as inventory:
            index=caps.project_index()
            people=[a for a in caps.roster(index) if a["kind"]=="project"]
        inventory.assert_called_once()
        self.assertEqual([(a["host"],a["project"]) for a in people],[("mac","app"),("mac","local"),("mini","app")])
        self.assertEqual(len({a["id"] for a in people}),3)
        self.assertEqual(people[0]["name"],"Sample 담당")
        index["projects"][0]["title"]="New label"
        again=[a for a in caps.roster(index) if a["kind"]=="project"][0]
        self.assertEqual((again["id"],again["screen"],again["name"]),(people[0]["id"],"project/mac/app","New label 담당"))

    def test_project_consultation_cannot_expand_into_other_project_or_host(self):
        group={"project":"web","title":"Web","host":"mac","members":[{"name":"core","kind":"server","label":"서버"},
               {"name":"ios","kind":"ios","label":"앱"}]}
        other={"project":"web","title":"다른 앱","host":"mini"}
        index={"projects":[group,other,{"project":"third","host":"mac"}]}
        def detail(screen,project,member,question):
            self.assertIs(project,group)
            return {"component":member["name"]}
        with patch.object(caps,"project_index",side_effect=AssertionError("unexpected repeated inventory")),patch.object(
                caps,"roster",side_effect=AssertionError("recursive roster")),patch.object(caps,"_details",side_effect=detail):
            facts=caps.snapshot("project/mac/web","third와 미니 PC web도 함께 보고",topic="Git",index=index)
            self.assertEqual(facts["projects"],[group])
            self.assertEqual(facts["observations"],[{"component":"core"},{"component":"ios"}])
            with self.assertRaises(ValueError):
                caps.snapshot("project/mini/third","Git",topic="Git",index=index)
            with self.assertRaises(ValueError):
                caps.snapshot("project/mac/web","",topic="도구",index=index)

    def test_project_source_read_is_scoped_and_excludes_private_files(self):
        index={"projects":[{"project":"app","host":"mini"}]}
        calls=[]
        def api(method,parts,body,run):
            self.assertEqual(parts[:4],["api","projects","mini","app"])
            calls.append(parts[-1])
            if parts[-1]=="files":
                return ["README.md","ci/private.key"]
            self.assertEqual(body,{"path":"README.md"})
            return {"text":"owned project source"}
        with patch("projects.project_request",side_effect=api):
            source=caps.snapshot("project/mini/app","README.md와 ci/private.key",topic="소스",index=index)
        self.assertEqual(calls,["files","read"])
        self.assertEqual(source["observations"][0]["file"],{"path":"README.md","text":"owned project source"})
        self.assertNotIn("private.key",str(source))

    def test_progress_reads_only_listed_plan_documents_and_marks_incomplete_evidence(self):
        result={}
        docs={"docs/ROADMAP.md":"- [ ] 미완료\n"+"x"*3500,"BACKLOG.txt":"- [x] 완료"}
        paths=[*docs, ".private/TODO.md", "src/main.py", "docs/status.md"]
        def read(path):
            if path=="docs/status.md": raise ValueError("거부")
            return {"text":docs[path]}
        caps._source_evidence(result,paths,"남은 개발 항목을 확인해 줘",read)
        self.assertEqual(result["planCandidates"],3)
        self.assertEqual([d["path"] for d in result["planDocuments"]],["BACKLOG.txt","docs/ROADMAP.md","docs/status.md"])
        self.assertTrue(result["planDocuments"][1]["truncated"])
        self.assertIn("state",result["planDocuments"][2])
        self.assertNotIn(".private",str(result))

    def test_operational_targets_never_grant_project_consultants_catalog_or_remote_tests(self):
        tool={"id":"tool","name":"샘플","revision":"v1","placements":["mac"]}
        facts={"tools":[tool],"hosts":[{"id":"mac","managed":[{"id":"tool","state":"active"}]}]}
        target=caps.observed_targets("도구",facts)
        args={"id":"tool","revision":"v1","operation":"disable"}
        self.assertEqual(caps.authorized_target("tool_change",args,target),target[0])
        facts["hosts"][0]["managed"][0]["state"]="disabled"
        self.assertNotEqual(caps.observed_targets("도구",facts),target)
        facts["hosts"][0]["error"]="offline"
        self.assertEqual(caps.observed_targets("도구",facts),[])
        self.assertEqual(caps.observed_targets("project/mac/web",facts),[])
        self.assertEqual(caps.observed_targets("테스트",{"observations":[{"component":"web","lastTest":{"passed":True}}]}),[])
        for change in (dict(id="unseen"),dict(revision="newer"),dict(operation="run")):
            with self.assertRaises(ValueError):caps.authorized_target("tool_change",dict(args,**change),target)

    def test_info_snapshot_does_not_read_git_without_topic_or_mutate_shared_index(self):
        index={"projects":[{"project":"web","host":"mac"}]}
        with patch.object(caps,"_details") as detail:
            caps.snapshot("project/mac/web","프로젝트 설명",topic="정보",index=index)
            detail.assert_not_called()
            caps.snapshot("Git","web",index=index)
        self.assertNotIn("observations",index)
