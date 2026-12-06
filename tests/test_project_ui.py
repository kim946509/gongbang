"""Exercise the managed-project UI in a local Chromium process with a fixture API."""
import html
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]


def ui_test_browser():
    shell = shutil.which("chrome-headless-shell")
    if shell:
        return shell
    if sys.platform == "darwin":
        cache = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / "Library/Caches/ms-playwright"))
        shells = cache.glob("chromium_headless_shell-*/*/chrome-headless-shell")
        for candidate in sorted(shells, key=lambda path: path.stat().st_mtime, reverse=True):
            if os.access(candidate, os.X_OK):
                return str(candidate)
    return (shutil.which("chromium") or shutil.which("google-chrome")
            or shutil.which("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))


CHROME = ui_test_browser()


def browser_output(url, profile, expected):
    # The DevTools pipe lets opaque frames run in their own process on real time.
    # Virtual-time DOM dumping can finish before a sandboxed frame posts its result.
    driver = r"""
const fs=require('node:fs'), {spawn}=require('node:child_process');
const [chrome,profile]=process.argv.slice(1);
const {url,expected}=JSON.parse(fs.readFileSync(0,'utf8'));
const proc=spawn(chrome,['--headless','--disable-gpu','--disable-background-networking',
  '--no-first-run','--remote-debugging-pipe','--window-size=1400,2100','--user-data-dir='+profile],
  {stdio:['ignore','ignore','ignore','pipe','pipe']});
let seq=0, buffer=Buffer.alloc(0);
const pending=new Map();
proc.stdio[4].on('data',chunk=>{
  buffer=Buffer.concat([buffer,chunk]);let end;
  while((end=buffer.indexOf(0))>=0){
    const msg=JSON.parse(buffer.subarray(0,end));buffer=buffer.subarray(end+1);
    const pair=pending.get(msg.id);
    if(pair){pending.delete(msg.id);if(msg.error)pair.reject(Error(msg.error.message));else pair.resolve(msg.result);}
  }
});
function send(method,params={},sessionId){
  return new Promise((resolve,reject)=>{
    const id=++seq;pending.set(id,{resolve,reject});
    proc.stdio[3].write(JSON.stringify({id,method,params,sessionId})+'\0');
  });
}
const watchdog=setTimeout(()=>{console.error('Browser test timed out');proc.kill();process.exitCode=1;},16000);
(async()=>{
 try {
  const {targetId}=await send('Target.createTarget',{url:'about:blank'});
  const {sessionId}=await send('Target.attachToTarget',{targetId,flatten:true});
  await send('Page.navigate',{url},sessionId);
  let text='';
  for(let i=0;i<200;i++){
    const reply=await send('Runtime.evaluate',{expression:"document.querySelector('output')?.textContent",returnByValue:true},sessionId);
    text=reply.result.value || '';
    if(text.includes('FAIL') || expected.every(word=>text.includes(word)))break;
    await new Promise(resolve=>setTimeout(resolve,40));
  }
  console.log(text);
 }catch(e){console.error(e.message);process.exitCode=1;}
 finally {await send('Browser.close');clearTimeout(watchdog);}
})();
"""
    return subprocess.run(["node","-e",driver,CHROME,str(profile)],
                          input=json.dumps({"url":url,"expected":expected}), capture_output=True,
                          text=True, timeout=25, check=True).stdout


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node are required for UI verification")
class ProjectBrowserTest(unittest.TestCase):
    maxDiff = None
    def test_deployed_schema_and_source_routes(self):
        studio = (ROOT / "live/studio.js").read_text()
        helpers = studio.split("async function projectList(")[0]
        project = "async function projectPage(" + studio.split("async function projectPage(", 1)[1].split("function appendReplyLinks(", 1)[0]
        analysis = (ROOT / "live/cytoscape.js").read_text() + "\n" + (ROOT / "live/insights_view.js").read_text()
        checks = """
const managed={name:'proj',resource:'postgres',phase:'ready'};
const ProjectOps={lookup:async()=>managed};
async function screenAssistant(){}
const calls=[];
async function api(path,body){
  calls.push([path,body]);
  if(path.endsWith('/schema'))return {tables:[{name:'server_table',columns:[{name:'id',type:'uuid',primary:true}]}]};
  return {tables:[],scanned:1,total:1,routes:[{method:'GET',path:'/weather',handler:'Weather.list',file:'Weather.java'}]};
}
const turn=()=>new Promise(r=>setTimeout(r,0));
const findButton=text=>[...main.querySelectorAll('button')].find(b=>b.textContent===text);
(async()=>{
  await projectPage(main,'mac','proj','insights');
  if(!main.innerText.includes('Weather.list') || !main.innerText.includes('/weather'))throw Error('source route');
  findButton('배포 DB 스키마 읽기').click();await turn();
  const node=main.querySelector('.erd-node[aria-label="server_table"]');
  if(calls.at(-1)[0]!=='/api/operations/proj/schema'|| !calls.at(-1)[1] || !node ||
    main.querySelector('.erd-detail table') || main.innerText.includes('소스 흐름 (0)'))throw Error('deployed schema overview');
  node.dispatchEvent(new MouseEvent('click',{bubbles:true}));
  if(!main.querySelector('.erd-detail table')?.textContent.includes('uuid'))throw Error('deployed column detail');
  findButton('소스 분석 보기').click();
  if(!main.innerText.includes('Weather.list')||main.innerText.includes('server_table'))throw Error('source restore');
  document.querySelector('output').textContent='PASS';
})().catch(e=>document.querySelector('output').textContent='FAIL '+e.message);
"""
        page = f'<meta charset="utf-8"><main id="app"></main><p id="err"></p><output></output><script>{helpers}\n{project}\n{analysis}\n{checks}</script>'
        with tempfile.TemporaryDirectory() as profile:
            result = browser_output("data:text/html;charset=utf-8," + quote(page), profile, ["PASS"])
        self.assertIn("PASS", result)

    def test_mac_and_mobile_project_flow(self):
        helpers = (ROOT / "live/studio.js").read_text().split("async function projectList(")[0]
        module = (ROOT/"live/dev_services.js").read_text() + '\n' + (ROOT/"live/project_ops.js").read_text()
        studio_style = (ROOT / "live/studio.html").read_text().split("<style>")[1].split("</style>")[0]
        checks = r"""
const host = document.querySelector('#app');
const created = [];
const fixture = {name:'paper', repository:'owner/paper', mode:'new', target:'mini',
  framework:'spring', resource:'none', phase:'ready', workBranch:'work/gongbang',
  branch:'dev', agent:'개발 에이전트', prUrl:'https://github.com/owner/paper/pull/1'};
const inventory = {projects:[fixture], frameworks:[{id:'spring',label:'Spring Boot'},{id:'node',label:'Node.js'},{id:'web',label:'정적 웹'}],
  hosts:[{id:'mac',label:'Mac',resources:[]},{id:'mini',label:'미니 PC',resources:[{id:'postgres',label:'PostgreSQL'},{id:'redis',label:'Redis'}]}]};
async function api(path,body) {
  if(body)created.push([path,body]);
  if(path.endsWith('/status'))return {...fixture,runs:[{url:'https://github.com/owner/paper/actions/runs/1',
      displayTitle:'검사',headSha:'1234567890',conclusion:'success'}],delivery:{revision:'1234',health:'ready',url:'http://127.0.0.1:8081'}};
  if(path.endsWith('/local-run'))return {running:true,url:'http://127.0.0.1:8100'};
  if(path.endsWith('/local-probe'))return {status:404,text:'<h1>없는 경로</h1>'};
  if(path.endsWith('/probe'))return {status:200,contentType:'text/html', text:'<img src=x onerror=alert()>'};
  return fixture;
}
const flush=()=>new Promise(r=>setTimeout(r,0));
const test=(condition,note)=>{if(!condition)throw Error(note)};
const button=(root,name)=>[...root.querySelectorAll('button')].find(b=>b.textContent===name);
async function verify(){
 ProjectOps.wizard(host,{...inventory,hosts:inventory.hosts.filter(h=>h.id==='mac')},'new');
 const localDialog=host.querySelector('dialog[open]');
 const target=localDialog.querySelector('select[name=target]');
 test(target.value==='mac' && target.options.length===1,'optional remote should be absent and Mac selected');
 localDialog.close();
 for(const mode of ['new','import']){
  ProjectOps.wizard(host,inventory,mode);
  const form=host.querySelector('dialog[open] form');
  const f=form.elements;
  f.name.value='A';
  button(form,'다음').click();
  test(!form.querySelector('fieldset').hidden,'invalid slug advanced');
  f.name.value='my-app1';
  f.previewUrl.value='https://preview.example/app';
  f.repository.value=mode==='new'?'':'owner/imported';
  button(form,'다음').click();
  test(!f.framework.closest('fieldset').hidden,'framework step');
  test(f.resource.parentElement.hidden===(mode==='import'),'import resources');
  test(f.cache.parentElement.hidden===(mode==='import') && f.cache.value==='none','initial cache');
  f.role.value='backend';
  button(form,'개발 서비스 추가').click();
  f.devName.value='api';f.devPort.value='8080';f.devCommand.value='./gradlew bootRun';
  button(form,'개발 서비스 추가').click();
  f.devName[1].value='web';f.devPort[1].value='3000';f.devCommand[1].value='npm run dev';
  f.devUrl[1].value='https://preview.example/app';
  if(mode==='import'){f.localResource.value='postgres';f.container.value='existing';f.schemaContainer.value='existing-db';f.serviceUrl.value='http://127.0.0.1:8000';}
  else {
    f.cache.value='redis';
    f.framework.value='web';f.framework.dispatchEvent(new Event('change'));
    test(f.cache.disabled && f.cache.value==='none','web cache reset');
    f.framework.value='spring';f.framework.dispatchEvent(new Event('change'));
    f.resource.value='postgres';f.cache.value='redis';
  }
  const r=button(form,'다음').getBoundingClientRect();
  test(r.width>25 && r.left>=0 && r.right<=innerWidth,'mobile next control');
  button(form,'다음').click();
  const submit=button(form,mode==='new'?'프로젝트 만들기':'프로젝트 가져오기');
  submit.click();await flush();
  const [url,spec]=created.at(-1);
  test(url==='/api/operations' && spec.mode===mode && spec.name==='my-app1' && spec.target==='mini' && spec.branch==='dev' && spec.role==='backend','create spec');
  test(spec.previewUrl==='https://preview.example/app' && /^[a-f0-9]{32}$/.test(spec.creationId),'preview and retry token');
  test(spec.devServices.length===2 && spec.devServices[0].port===8080 && spec.devServices[1].member==='my-app1' &&
    spec.devServices[1].command==='npm run dev' && spec.devServices[1].hostPort===0,'two development services');
  test(mode==='new'?spec.resource==='postgres' && spec.cache==='redis':spec.resource==='none' && spec.cache==='none' && spec.container==='existing' && spec.schemaContainer==='existing-db' && spec.localResource==='postgres','resources');
 }
 ProjectOps.manage(host,fixture,'manage');
 button(host,'상태 새로고침').click();await flush();
 test(host.innerText.includes('success') && host.innerText.includes('http://127.0.0.1:8081'),'status');
 button(host,'Mac에서 실행').click();await flush();
 test(host.innerText.includes('http://127.0.0.1:8100'),'local address');
 button(host,'배포 응답 확인').click();await flush();
 test(host.querySelector('pre').textContent.includes('<img') && !host.querySelector('img'),'preview renders as text');
 const brief=host.querySelector('.ops-management textarea');brief.value='한글';brief.dispatchEvent(new Event('input'));
 button(host,'프로젝트 개발 에이전트 시작').click();await flush();
 test(created.at(-1)[1].brief==='한글','agent brief');
 host.replaceChildren();ProjectOps.manage(host,{...fixture,mode:'import'},'runtime');
 test(!button(host,'배포 응답 확인'),'import probe');
 button(host,'Mac 실행 응답 확인').click();await flush();
 test(created.at(-1)[0].endsWith('/local-probe') && host.innerText.includes('HTTP 404') && host.querySelector('pre').textContent.includes('<h1>'),'local probe HTTP response');
 parent.postMessage('PASS '+innerWidth,'*');
}
verify().catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.message,'*'));
"""
        page = f'<!doctype html><meta charset="utf-8"><style>{studio_style}</style><main><section id="app"></section><p id="err"></p></main><script>{helpers}\n{module}\n{checks}</script>'
        outer = '<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'
        for width in (390, 1200):
            outer += f'<iframe style="width:{width}px;height:950px" srcdoc="{html.escape(page, quote=True)}"></iframe>'
        with tempfile.TemporaryDirectory() as profile:
            verdict = browser_output("data:text/html;charset=utf-8," + quote(outer), profile, ["PASS 390","PASS 1200"])
        self.assertIn("PASS 390",verdict)
        self.assertIn("PASS 1200",verdict)

    def test_editor_buffers_and_opaque_local_asset_preview(self):
        helpers = (ROOT / "live/studio.js").read_text().split("async function projectList(")[0]
        checks = r"""
const files={'folder/index.html':'<!doctype html><body><h1>미리보기</h1><link href="../site.css" rel="stylesheet"><script src="app.js"><'+'/script><script src="https://external.invalid/script"><'+'/script>',
  'folder/app.js':"parent.postMessage({kind:'preview-result',text:document.querySelector('h1').innerText, color:getComputedStyle(document.querySelector('h1')).color},'*');",
  'site.css':'h1 {color: rgb(7, 81, 31)}', 'sample.py':'print("편집")'};
const fixtures=new Map(Object.entries(files));
const reads=[];
async function api(path, body) {
 if(path.endsWith('/files')) return [...fixtures.keys()];
 if(!fixtures.has(body.path) && path.endsWith('/read'))throw Error('unknown asset');
 if(path.endsWith('/read')){reads.push(body.path);return {text:fixtures.get(body.path),revision:'before'};}
 if(path.endsWith('/save')){fixtures.set(body.path,body.text);return {revision:'after'};}
}
const wait=()=>new Promise(r=>setTimeout(r,0));
const check=(v,n)=>{if(!v)throw Error(n);};
async function verify(){
 const area=document.querySelector('#editor');
 await sourceWorkbench('/project/',area);
 const find=(root,label)=>[...root.querySelectorAll('button')].find(x=>x.textContent===label);
 const input=area.querySelector('textarea[aria-label="소스 편집"]');
 find(area.querySelector('nav'),'sample.py').click();await wait();
 input.value+='\nprint(2)';input.dispatchEvent(new Event('input'));await wait();
 find(area.querySelector('nav'),'site.css').click();await wait();find(area.querySelector('.file-tabs'),'sample.py').click();await wait();
 check(area.querySelector('.cm-content').textContent.includes('print(2)'),'editor draft lost');
 find(area,'저장').click();await wait();
 check(fixtures.get('sample.py').includes('print(2)'),'save did not write');
 const preview=document.querySelector('#preview');
 let event;
 addEventListener('message',e=>{if(e.source===preview.querySelector('iframe')?.contentWindow && e.data.kind==='preview-result')event=e;});
 await renderProjectPreview('/project/',preview);
 for(let i=0;i<40&&!event;i++)await new Promise(r=>setTimeout(r,35));
 check(event?.origin==='null','preview message and opaque origin: '+preview.querySelector('[role=status]').textContent+' / '+String(event?.origin)+' / '+preview.querySelector('iframe').srcdoc.slice(0,1200));
 check(event?.data.text==='미리보기','local JavaScript in preview');
 check(event?.data.color==='rgb(7, 81, 31)','relative stylesheet in preview');
 check(!preview.querySelector('iframe').srcdoc.includes('external.invalid'),'remote script included');
 find(preview,'모바일').click();check(preview.querySelector('iframe').style.width==='390px','mobile viewport');
 area.dispatchEvent(new Event('studio:dispose'));preview.dispatchEvent(new Event('studio:dispose'));
 document.querySelector('output').textContent='VERIFIED';
}
verify().catch(e=>document.querySelector('output').textContent='FAILED '+e.message);
"""
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            page = directory / "index.html"
            scripts = "".join(f'<script src="{(ROOT / "live" / name).as_uri()}"></script>'
                              for name in ("source_editor.js", "project_preview.js"))
            page.write_text('<!doctype html><meta charset="utf-8"><section id="app"><section id="editor"></section>'
                            '<section id="preview"></section></section><p id="err"></p><output></output>' +
                            scripts + '<script>' + helpers + '\n' + checks + '</script>')
            verdict = browser_output(page.as_uri(), directory / "profile", ["VERIFIED"])
        self.assertEqual(verdict.strip(), "VERIFIED")
