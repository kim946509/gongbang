import contextlib
import json
import os
import re
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from test_project_ui import browser_output, CHROME, ROOT

sys.path.insert(0, str(ROOT / 'live'))
import files
import projects
import project_ops
import monitoring
import project_templates
import workspace_files


class ProjectViewTests(unittest.TestCase):
    def test_chapter_reader_is_bound_to_selected_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            members = [{'name': key, 'folder': key} for key in ('server', 'mobile')]
            for key in ('server', 'mobile'):
                directory = root/key/'docs'
                directory.mkdir(parents=True)
                (directory/'안내.md').write_text('# '+key)
            folder = root/'mobile'
            (folder/'app.js').write_text('<script>demo</script>')
            (folder/'link.md').symlink_to(root/'server/docs/안내.md')
            os.link(root/'server/docs/안내.md', folder/'hard.md')
            (folder/'nested').mkdir()
            (folder/'nested/.git').mkdir()
            (folder/'nested/a.md').write_text('nested')
            (folder/'credentials.txt').write_text('private fixture')
            (folder/'sample.md').write_text('github_pat_'+'x'*24)
            def chapter(path, member='mobile'):
                return workspace_files.workspace_action('POST',[member,'chapter'],{'path':path},
                                                        {'members':members},root)
            self.assertEqual(chapter('docs/안내.md')['text'], '# mobile')
            self.assertEqual(chapter('app.js')['format'], 'text')
            for path in ('../server/docs/안내.md','docs/../../server/docs/안내.md','/README.md',
                         'link.md','hard.md','.env','credentials.txt','nested/a.md','sample.md'):
                with self.subTest(path=path), self.assertRaises((OSError,ValueError)):
                    chapter(path)
            with self.assertRaises(ValueError):
                chapter('app.js', member='other')
            with patch.dict(os.environ, GONGBANG_PROJECT_ROOT=str(root)):
                self.assertEqual(files.execute('chapter',{'project':'mobile','path':'docs/안내.md'})['format'],
                                 'markdown')
            with self.assertRaises(ValueError):
                projects.project_request('POST',['api','projects','mini','mobile','chapter'],
                                         {'path':'x.md','project':'server'},None)

    @unittest.skipUnless(CHROME and shutil.which('node'), 'requires Chromium')
    def test_readme_chapters_links_and_history_in_live_router(self):
        fixture = r"""
const docs={
  'README.md':'# 시작\n\n[한국어 안내](docs/안내.md#읽을-곳-1) · [범위 밖](../server/README.md) · [숨김](.env) · [누락](missing.md)',
  'docs/안내.md':'# 안내\n\n## 읽을 곳\n\n## 읽을 곳\n\n[소스](../app.js) · [빠른 이동](nested/next.md) · [시작으로](../README.md#시작)\n\n<div onclick="unsafe()">내용</div>',
  'docs/nested/next.md':'# 다음 문서',
  'app.js':'<img src="bad" onerror="window.unsafe=true">'
};
let slow=false, release, calls=[];
const prefix='/api/project-groups/main/workspace/side/';
window.fetch=async (path,init={})=>{
  const body=init.body&&JSON.parse(init.body);
  const reply=x=>new Response(JSON.stringify(x));
  if(path==='/api/project-groups')return reply({groups:[{primary:'main',title:'Grouped',directory:'/fixture',members:
    ['main','side'].map(name=>({name,kind:'server',folder:name,label:name,repository:''}))}],candidates:[]});
  if(path.endsWith('/lookup'))return reply(null);
  if(path.startsWith('/api/project-views/'))return reply({hiddenTabs:[],revision:0,configured:false});
  if(path.startsWith('/api/project-preview/'))return reply({kind:'none'});
  if(path==='/api/catalog/agents')return reply({agents:[],bindings:{}});
  if(path==='/api/assistant')return reply({sessions:[],active:null});
  if(path===prefix+'readme'||path===prefix+'chapter'){
    const file=body?.path||'README.md';calls.push([path,file]);
    if(slow&&file==='docs/안내.md')await new Promise(resolve=>{release=resolve});
    if(!Object.hasOwn(docs,file))return new Response('{"error":"파일을 찾을 수 없습니다."}',{status:400});
    return reply({path:file,text:docs[file],format:file.endsWith('.js')?'text':'markdown',repository:''});
  }
  return reply({});
};
"""
        checks = r"""
const check=(ok,label)=>{if(!ok)throw Error(label)};
const q=s=>document.querySelector(s), find=(sel,word)=>[...document.querySelectorAll(sel)].find(x=>x.textContent===word);
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function wait(fn,label){for(let i=0;i<150;i++){if(fn())return;await delay(12)}throw Error(label+' '+location.hash)}
const title=label=>wait(()=>q('.project-readme h1')?.textContent===label,label);
const home='#project/mac/main/readme/side';
(async()=>{
 await title('시작');check(location.hash===home,'group canonical');
 check(!find('article a','범위 밖')?.hasAttribute('href')&&!find('article a','숨김')?.hasAttribute('href'),'outside member');
 find('article a','한국어 안내').click();await title('안내');
 check(q('.project-readme h2:last-of-type')===document.activeElement,'Korean duplicate anchor focus');
 check(!q('article [onclick]'),'sanitize raw html');
 const chapterHash=location.hash;
 find('article a','소스').click();await wait(()=>q('article pre')?.textContent===docs['app.js'],'code literal');
 check(!q('article img'),'code remains inert');find('.project-view button','문서 뒤로').click();await title('안내');
 history.forward();await wait(()=>q('article pre')?.textContent===docs['app.js'],'forward');
 find('.project-view a','README 처음').click();await title('시작');
 find('article a','누락').click();await wait(()=>q('.project-view')?.textContent.includes('문서를 열 수 없습니다'),'missing');
 find('.project-view a','README 처음').click();await title('시작');
 slow=true;location.hash=chapterHash;await wait(()=>release,'slow read');
 location.hash=home+'?doc=docs%2Fnested%2Fnext.md';await title('다음 문서');
 release();await delay(45);check(q('article h1').textContent==='다음 문서','stale request replaced current');
 check(calls.some(([p,f])=>p===prefix+'chapter'&&f==='docs/안내.md'),'member read API');
 parent.postMessage('PASS','*');
})().catch(e=>parent.postMessage('FAIL '+e.message,'*'));
"""
        live = ROOT/'live'
        html = (live/'studio.html').read_text()
        def local(match):
            name = match[1]
            return (ROOT/name if name == 'style.css' else live/name).as_uri()
        html = re.sub(r'(?<=href=")/([^"]+\.css)(?=")',local,html)
        html = re.sub(r'(?<=src=")/([^"]+\.js)(?=")',local,html)
        app = f'<script src="{(live/"studio.js").as_uri()}"></script>'
        html = html.replace(app,'<script>'+fixture+'</script>'+app+'<script>'+checks+'</script>')
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'studio.html').write_text(html)
            for width in (390,1200):
                with self.subTest(width=width):
                    page = folder/'index.html'
                    page.write_text('<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script>'
                                    f'<iframe width="{width}" height="850" src="studio.html#project/mac/side/readme"></iframe>')
                    self.assertEqual(browser_output(page.as_uri(),folder/f'p{width}',['PASS']).strip(),'PASS')

    def test_readme_scope_and_github_cover(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            doc = root / 'Readme.md'
            self.assertIsNone(files.project_readme(root)['path'])
            doc.write_text('# Example')
            self.assertEqual(files.project_readme(root)['text'], '# Example')
            doc.unlink()
            doc.symlink_to(Path(__file__))
            with self.assertRaises((ValueError, OSError)):
                files.project_readme(root)
        url = 'https://repository-images.githubusercontent.com/example.png'
        for custom in (False, True):
            answer = {'data': {'repository': {'usesCustomOpenGraphImage': custom, 'openGraphImageUrl': url}}}
            with patch.object(projects, 'invoke', return_value='example/repo'), patch.object(project_ops, 'gh', return_value=json.dumps(answer)):
                self.assertEqual(projects.project_cover('mini', 'example', None)['url'], url if custom else None)

    def test_local_test_result_preserves_success_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = lambda path, spec: contextlib.nullcontext(('test-fixture', Path(tmp)))
            with patch.object(project_templates, '_state', state), patch.object(project_templates, '_active', return_value=None):
                with patch.object(project_templates, '_build', return_value=('image', 'full test passed')):
                    project_templates.local_test(Path(tmp), {})
                self.assertTrue(project_templates.local_status(Path(tmp), {})['test']['passed'])
                with patch.object(project_templates, '_build', side_effect=ValueError('test output')):
                    with self.assertRaises(ValueError):
                        project_templates.local_test(Path(tmp), {})
                last = project_templates.local_status(Path(tmp), {})['test']
                self.assertFalse(last['passed'])
                self.assertEqual(last['output'], 'test output')

    @unittest.skipUnless(os.getenv('GONGBANG_TEST_DELIVERY_DOCKER') == '1', 'real Docker opt-in')
    def test_reads_timestamped_stdout_and_stderr_from_real_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = lambda: sqlite3.connect(Path(tmp) / 'metrics.sqlite')
            name = 'gb-project-log-qa-' + secrets.token_hex(6)
            ident = subprocess.check_output(['docker','run','-d','--network','none','--name',name,'python:3.12-alpine',
                'sh','-c','echo "INFO startup"; echo "ERROR fixture" >&2; sleep 120'], text=True).strip()
            try:
                monitoring.initialize(db)
                monitoring.record(db, [dict(source='mac',project=name,target='mac',container=ident,
                                             cpu=0,memory=1,latency=None)], int(time.time()))
                def run(host, args):
                    self.assertEqual(host, 'mac')
                    return subprocess.check_output(args, text=True)
                report = monitoring.report(db, run, 'mac', name)
                self.assertRegex(report['logs'], r'\d{4}-\d\d-\d\dT\S+ INFO startup')
                self.assertIn('ERROR fixture', report['logs'])
            finally:
                subprocess.run(['docker','rm','-f',ident], check=True, capture_output=True)

    @unittest.skipUnless(CHROME and shutil.which('node'), 'requires Chromium')
    def test_tabs_runtime_and_log_scroll_in_chromium(self):
        studio = (ROOT / 'live/studio.js').read_text()
        helpers = studio.split('async function projectList(')[0]
        project = 'async function projectPage(' + studio.split('async function projectPage(',1)[1].split('function appendReplyLinks(',1)[0]
        checks = r"""
let managed=true,running=false,offset=0;
const calls=[];
const fixture={name:'sample',mode:'new',workBranch:'work/demo',branch:'dev',framework:'python',resource:'none',phase:'ready',target:'mini',repository:'owner/sample'};
function screenAssistant(root,screen,scope,area){root.dataset.screen=screen;return Promise.resolve()}
async function renderTerminal(host,project,area){
 const surface=el('section',undefined,area);surface.className='interactive-terminal';
 el('span',host==='mini'?'미니 PC 연결 상태':'terminal-fixture',surface);
 if(host==='mac')el('iframe',undefined,surface).className='terminal-viewport';
}
async function sourceWorkbench(base,area){area.textContent='editor-fixture'}
async function renderProjectPreview(base,area){area.textContent='preview-fixture'}
async function api(path,body){
 calls.push([path,body]);
 if(path==='/cover-ok')return {url:'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'};
 if(path==='/cover-bad')return {url:'data:image/png,broken'};
 if(path.endsWith('/lookup'))return managed?fixture:null;
 if(path.endsWith('/local-status'))return {running,test:{passed:true,finished:100,output:'tests-ok'}};
 if(path.endsWith('/local-run') || path.endsWith('/local-stop')){running=path.endsWith('/local-run');return {running}}
 if(path.endsWith('/git'))return {text:'## work/demo...origin/work/demo\n M main.py'};
 if(path.endsWith('/history'))return [{sha:'abcdef12',subject:'first commit',date:'2026-06-02'}];
 if(path.endsWith('/diff'))return {text:'+entrypoint'};
 if(path.endsWith('/flow')||path.endsWith('/architecture'))return {revision:0,summary:'분석 완료',nodes:[{id:'route',kind:'route',label:'/ping',detail:'app.py'}],edges:[]};
 if(path.endsWith('/readme'))return {path:'Readme.md',text:'# Demo\n\n|version|\n|---|\n|one|\n\n<details><summary>More</summary>Text</details>',repository:'example/repo'};
 if(path.endsWith('/insights'))return {scanned:1,total:1,tables:[{name:'sessions',columns:[]}],routes:[{path:'/ping',method:'GET',handler:'handler',file:'app.py'}]};
 if(path.startsWith('/api/monitor/'))return {target:'mini',samples:[[Date.now()/1000,15,128,4]],logs:Array.from({length:200},(_,i)=>'2026-06-02T12:03:04.000Z '+(i%2?'INFO':'WARN')+' message-'+(offset+i)).join('\n')};
 if(path.startsWith('/api/runtime/'))return {service:null,test:null};
 if(path.startsWith('/api/automation/'))return {enabled:false,jobs:[]};
 return fixture;
}
function check(value,message){if(!value)throw Error(message)}
async function show(tab){main.querySelectorAll('.project-view').forEach(el=>el.dispatchEvent(new Event('studio:dispose')));main.replaceChildren();main.dataset.screen='';await projectPage(main,'mac','sample',tab);await delay();return main.querySelector('.project-view')}
const delay=()=>new Promise(resolve=>setTimeout(resolve,60));
const pressed=(node,name)=>[...node.querySelectorAll('button')].find(b=>b.textContent===name);
(async()=>{
 const expected=['소스','README','미리보기','터미널','정보','Git','ERD','소스 흐름','아키텍처','테스트','배포','로그','모니터링'];
 const art=document.body.appendChild(document.createElement('div')),cache=new Map();
 art.textContent='기본 이미지';
 await loadProjectCover(art,'/cover-bad',cache);await delay();
 check(art.textContent==='기본 이미지','cover fallback');
 await loadProjectCover(art,'/cover-ok',cache);await delay();
 check(art.children.length===1 && art.firstElementChild.naturalWidth===1,'loaded custom cover');
 art.remove();
 let view=await show('readme');
 check(view.querySelector('.project-readme h1')?.textContent==='Demo' && view.querySelector('table td')?.textContent==='one' && view.querySelector('details summary'),'rendered README');
 view=await show('info');
 check([...main.querySelectorAll('nav.project-tabs a')].map(i=>i.textContent).join()===expected.join(),'tab order');
 check(view.textContent.includes('work/demo')&&view.textContent.includes('owner/sample'),'real project info');
 pressed(main,'서비스 시작').click();await delay();check(running && pressed(main,'서비스 중지'),'Mac runtime control');
 for(const [tab,screen,content] of [['git','Git','first commit'],['erd','ERD','sessions'],['flow','소스 흐름','/ping'],['architecture','소스 흐름','아키텍처 설계안'],['tests','테스트','tests-ok'],['deploy','배포','스테이징'],['monitoring','모니터링','128 MiB'],['terminal','','terminal-fixture'],['files','소스','editor-fixture'],['preview','소스','preview-fixture'],['monitor','모니터링','서비스 로그'],['runtime','배포','배포 응답 확인'],['manage','정보','에이전트 작업 지시']]){
   view=await show(tab);check(main.dataset.screen===screen && view.textContent.includes(content),tab+': '+view.textContent);
    if(tab==='architecture'||tab==='flow')check(view.querySelector('.pg-canvas canvas')&&calls.some(([path])=>path==='/api/project-graphs/mac/sample/'+tab),'graph route and canvas');
    if(tab==='terminal'){
      const frame=view.querySelector('iframe').getBoundingClientRect();
      check(frame.width>innerWidth*.9 && frame.height>innerHeight*.5 && Math.abs(frame.bottom-innerHeight)<40,'terminal viewport height');
    }
 }
 main.querySelector('.project-view').dispatchEvent(new Event('studio:dispose'));main.replaceChildren();main.dataset.screen='';
 await projectPage(main,'mini','sample','terminal');
 check(main.dataset.screen==='' && main.textContent.includes('미니 PC 연결 상태') && main.querySelector('.project-view').offsetWidth>innerWidth*.9,'mini status layout');
 view=await show('logs');
 const log=view.querySelector('.log-lines'),follow=view.querySelector('[type=checkbox]'),refresh=pressed(view,'새로고침');
 check(log.scrollHeight>log.clientHeight && log.scrollHeight-log.scrollTop-log.clientHeight<4,'initial tail');
 log.scrollTop=log.scrollHeight/2;await delay();
 check(!follow.checked,'manual scroll should pause following');
 const visible=()=>[...log.children].find(r=>r.offsetTop+r.offsetHeight>log.scrollTop);
 const key=visible().dataset.key, gap=log.scrollTop-visible().offsetTop;
 offset+=2;refresh.click();await delay();
 check(visible().dataset.key===key && Math.abs(log.scrollTop-visible().offsetTop-gap)<2,'anchor changed while reading');
 follow.click();await delay();offset+=2;refresh.click();await delay();
 check(follow.checked && log.scrollHeight-log.scrollTop-log.clientHeight<4 && log.textContent.includes('message-203'),'tail follow');
 const select=view.querySelector('select');select.value='WARN';select.onchange();check(!log.textContent.includes('INFO') && log.textContent.includes('WARN'),'level filter');
 managed=false;
 view=await show('tests');check(!pressed(view,'테스트 실행').hidden && pressed(view,'현재 소스 배포').hidden,'unmanaged test-only');
 view=await show('deploy');check(view.textContent.includes('자동 배포 규칙') && !pressed(view,'현재 소스 배포').hidden,'unmanaged deploy');
 document.querySelector('output').textContent='PASS';
})().catch(e=>document.querySelector('output').textContent='FAIL '+e.message);
"""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            loads = ''.join(f'<script src="{(ROOT/"live"/name).as_uri()}"></script>'
                            for name in ('project_ops.js','monitoring.js','runtime_live.js','environments.js','cytoscape.js','project_graphs.js','insights_view.js','reply_markdown.js'))
            page = folder / 'views.html'
            page.write_text('<meta charset="utf-8"><link rel="stylesheet" href="'+(ROOT/'live/project-views.css').as_uri()+
                            '"><link rel="stylesheet" href="'+(ROOT/'live/project-graphs.css').as_uri()+
                            '"><main id="app" class="studio-view"></main><p id="err"></p><output></output>'+loads+
                            '<script>'+helpers+project+checks+'</script>')
            result=browser_output(page.as_uri(),folder/'profile',['PASS'])
            self.assertEqual(result.strip(),'PASS')
