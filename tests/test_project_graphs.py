from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'live'))
import project_graphs as graphs
import project_groups as groups
import project_ops as ops


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.temp=Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.dev=self.temp/'Dev';self.dev.mkdir()
        self.root=self.dev/'group';self.root.mkdir()
        self.managed=self.temp/'.gongbang/projects';self.managed.mkdir(parents=True)
        self.stack.enter_context(patch.dict(os.environ,GONGBANG_DATA=str(self.temp/'state'),GONGBANG_IMPORT_ROOTS=str(self.dev)))
        self.stack.enter_context(patch.object(groups,'root',return_value=self.managed))
        self.pid='plan-'+'a'*32
        self.base=['api','project-graphs','group','server']
        members=[]
        for member,kind in (('server','server'),('app','ios'),('docs','docs')):
            folder=self.root/member
            subprocess.run(['git','init','-q',folder],check=True)
            subprocess.run(['git','-C',folder,'remote','add','origin','https://github.com/team/'+member],check=True)
            m=dict(name=member,label=member+' label',kind=kind,repository='team/'+member,folder=member)
            if kind=='ios':m.update(workflow='ios.yml',branch='main')
            members.append(m)
        groups.save('server',dict(title='Fixture',revision=0,directory=str(self.root),members=members))
        self.write('server/main.py',"from helper import process\n@app.get('/items')\ndef items(): pass")
        self.write('server/helper.py','pass')
        self.write('server/.github/workflows/test.yml','on: workflow_dispatch')
        self.write('docs/api.yaml','openapi: 3.0.3\npaths:\n  /items:\n    get: {}')
        self.write('docs/README.md','registered shared docs')
        self.write('app/App.swift','@main struct Example: App { let url=URL(string: "/items") }')
        self.write('app/fake.ts',"// fetch('/internal')")
        self.write('app/logs/private.md','password must not appear in response')
        self.write('app/secrets.ts','const key="github_pat_'+'s'*30+'"')
        self.write('app/.env','private')
        self.write('app/vendor/hidden.md','skip')
        self.write('app/unrelated/.git/HEAD','ref')
        self.write('app/unrelated/hidden.md','skip')
        (self.root/'app'/'linked.md').symlink_to(self.root/'docs'/'README.md')
        self.spec=dict(name='server',claim='do-not-serialize',framework='spring',target='mini',mode='new',
                       branch='develop',resource='postgres',cache='redis',serviceUrl='https://secret.example/?token=hidden',
                       container='registered-svc',environments={'production':dict(target='mac',branch='main',cache='none')})
        with ops.database() as con:
            con.execute("INSERT INTO projects VALUES(?,?)",('server',json.dumps(self.spec)))

    def write(self,path,value):
        file=self.root/path;file.parent.mkdir(parents=True,exist_ok=True);file.write_text(value)

    def api(self,mode='architecture',body=None,route=None):
        return graphs.request('GET' if body is None else 'POST',(route or self.base)+[mode],body or {},
                              lambda *a,**k:self.fail('remote execution not expected'))

    def test_cross_member_flow_based_on_verified_source_evidence_only(self):
        view=self.api('flow')
        labels={n['label'] for n in view['nodes']}
        self.assertTrue({'Fixture','app label','server label','docs label','GET /items','App.swift','api.yaml'}<=labels)
        actual={n['id']:n for n in view['nodes']}
        routed=[(actual[e['source']]['group'],actual[e['target']]['group'],e['label']) for e in view['edges']
                if '경로 일치' in e['label']]
        self.assertCountEqual(routed,[('app','server','요청 경로 일치'),('docs','server','명세 경로 일치')])
        self.assertTrue(any(e['label']=='import' for e in view['edges']))
        self.assertFalse(any(v in json.dumps(view) for v in ('private.md','hidden.md','linked.md','github_pat_','do-not-serialize')))
        self.assertFalse(any(n.get('origin')=='plan' for n in view['nodes']))

    def test_all_bounded_imports_files_and_routes_survive_group_overview(self):
        imports=''.join(f'import module_{i}\n' for i in range(45))
        handlers=''.join(f"@app.get('/url_{i}')\ndef handler_{i}():pass\n" for i in range(28))
        self.write('server/entry.py',imports+handlers)
        for i in range(45):self.write(f'server/module_{i}.py','pass')
        for i in range(16):self.write(f'docs/section_{i}.md','section')
        self.write('server/config.py','key = "github_pat_'+'s'*30+'"')
        result=self.api('flow')
        self.assertEqual(sum(e['label']=='import' for e in result['edges']),46)
        self.assertEqual(sum(e['label']=='처리 함수' for e in result['edges']),29)
        self.assertTrue({f'section_{i}.md' for i in range(16)}<={n['label'] for n in result['nodes']})
        self.assertIn('민감 정보 보호로 제외된 파일 1개',result['summary'])

    def test_configuration_and_owner_plans_are_distinct_and_persistent(self):
        view=self.api()
        labels={n['label'] for n in view['nodes']}
        self.assertTrue({'Mac','미니 PC','team/server','team/app','ios.yml','test.yml','PostgreSQL','Redis','production','main'}<=labels)
        self.assertNotIn('secret.example',json.dumps(view))
        self.assertNotIn('실행 중',str(view['nodes']))
        ids=[n['id'] for n in view['nodes'] if n['kind']=='component']
        node=dict(id=self.pid,label='추가 저장소',kind='database')
        edges=[dict(source=ids[0],target=self.pid,label='예정'),dict(source=ids[0],target=ids[1],label='연결 계획')]
        saved=self.api(body=dict(revision=0,nodes=[node],edges=edges))
        self.assertEqual(saved['revision'],1)
        self.assertEqual([n for n in saved['nodes'] if 'origin' in n],[dict(node,origin='plan')])
        self.assertEqual([e for e in saved['edges'] if 'origin' in e],[dict(e,origin='plan') for e in edges])
        self.assertEqual(saved,self.api(route=['api','project-graphs','mac','server']))
        self.assertFalse(any('origin' in n for n in self.api('flow')['nodes']))
        with self.assertRaisesRegex(ValueError,'다른 창'):
            self.api(body=dict(revision=0,nodes=[],edges=[]))
        self.assertFalse(any('origin' in n for n in self.api(body=dict(revision=1,nodes=[],edges=[]))['nodes']))
        self.assertEqual(ops.get('server'),self.spec)

    def test_plan_links_survive_temporarily_missing_source_evidence(self):
        self.write('app/browser.ts',"sessionStorage.getItem('key')")
        initial=self.api()
        storage=next(n['id'] for n in initial['nodes'] if n['kind']=='storage')
        node=dict(id=self.pid,label='추가할 서비스',kind='service')
        edge=dict(source=storage,target=self.pid,label='연결 예정')
        self.api(body=dict(revision=0,nodes=[node],edges=[edge]))
        (self.root/'app/browser.ts').unlink()
        missing=self.api()
        self.assertTrue(missing['partial'])
        self.assertIn('1개를 보관',missing['summary'])
        self.api(body=dict(revision=1,nodes=[dict(node,label='수정된 서비스')],edges=[]))
        self.write('app/browser.ts',"sessionStorage.getItem('key')")
        restored=self.api()
        self.assertIn(dict(edge,origin='plan'),restored['edges'])
        self.assertFalse(any(n.get('label')=='추가할 서비스' for n in restored['nodes']))

    def test_validation_and_racing_updates(self):
        actual=self.api()['nodes'][0]['id']
        node=dict(id=self.pid,label='candidate',kind='cache')
        for nodes,edges in [([dict(node,id='actual-other')],[]),([dict(node,label='')],[]),
                            ([dict(node,kind='unknown')],[]),([node,node],[]),([node],[dict(source=actual,target='other')]),
                            ([node],[dict(source=actual,target=self.pid)]*2),([dict(node,label='github_pat_'+'z'*30)],[])]:
            with self.assertRaises(ValueError):self.api(body=dict(revision=0,nodes=nodes,edges=edges))
        def change():
            try: return self.api(body=dict(revision=0,nodes=[node],edges=[]))['revision']
            except ValueError:return 0
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual([f.result() for f in [pool.submit(change),pool.submit(change)]],[0,1])
        for host,name in (('group','missing'),('mac','missing'),('group','../outside'),('mac','app'),('other','server')):
            with self.assertRaises(ValueError): self.api(route=['api','project-graphs',host,name])
        with self.assertRaises(ValueError):self.api('flow',body={'revision':0})

    def test_remote_uses_fixed_readonly_collector_and_independent_project_namespace(self):
        root=self.managed/'server';root.mkdir()
        (root/'api.py').write_text("@app.get('/remote')\ndef hello(): pass")
        def run(host,args,timeout):
            self.assertEqual(host,'mini')
            self.assertEqual(args[:3],['python3','-I','-c'])
            return subprocess.check_output(args,env=dict(os.environ,HOME=str(self.temp)),text=True,timeout=timeout)
        base=['api','project-graphs','mini','server']
        data=graphs.request('GET',base+['flow'],{},run)
        self.assertIn('GET /remote',[n['label'] for n in data['nodes']])
        self.assertNotIn('app label',[n['label'] for n in data['nodes']])
        graphs.request('POST',base+['architecture'],dict(revision=0,nodes=[],edges=[]),run)
        self.assertEqual(self.api()['revision'],0)

    def test_original_next_app_pages_storage_and_merged_navigation(self):
        path=self.dev/'client';(path/'app'/'diary').mkdir(parents=True)
        (path/'package.json').write_text('{"dependencies":{"next":"1"}}')
        (path/'app/page.tsx').write_text('export default ()=><a href="/diary">Diary</a>')
        (path/'app/diary/page.tsx').write_text("localStorage.getItem('sample-key')")
        groups.save('client',dict(revision=0,title='Diary',directory=str(path)),local=True)
        route=['api','project-graphs','group','client']
        view=self.api('flow',route=route)
        self.assertEqual({n['label'] for n in view['nodes'] if n['kind']=='page'},{'/','/diary'})
        self.assertTrue(any(e['label']=='페이지 이동' for e in view['edges']))
        architecture=self.api(route=route)
        self.assertTrue({'localStorage','Next.js'}<={n['label'] for n in architecture['nodes']})
        self.assertNotIn('sample-key',str(architecture))

if __name__=='__main__':
    unittest.main()
