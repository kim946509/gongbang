"""Exercise the live hash router, tab settings, preview and source editor together."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from test_project_ui import browser_output, CHROME, ROOT


@unittest.skipUnless(CHROME and shutil.which("node"), "requires Chromium and Node")
class PreviewNavigationTests(unittest.TestCase):
    def test_canonical_preview_editor_save_preferences_and_reload(self):
        # Two independent studio documents share a simulated owner API via postMessage.
        # The real app uses its own BroadcastChannel to notify the preview of editor saves.
        backend = r"""
const blanks=()=>({revision:0,configured:false,hiddenTabs:[],previewUrl:''});
const prefs=new Map(), calls=[], bodies=[];
let phase=0, source='<h1>original-preview</h1>', version=1;
function handle(path,body){
  calls.push(path);
  if(path==='/api/catalog/settings')return {name:'fixture'};
  if(path==='/api/catalog/agents')return {agents:[],bindings:{}};
  if(path==='/api/assistant')return {sessions:[],active:null,messages:[]};
  if(path==='/api/project-groups')return {candidates:[],groups:[
    {primary:'core',title:'Composite',directory:'/fixture/root',revision:1,
     members:['core','side'].map(name=>({name,kind:'server',folder:name,label:name,repository:'demo/'+name}))},
    {primary:'api-only',title:'API only',directory:'/fixture/api',revision:1,mode:'local',
     members:[{name:'api-only',kind:'local',folder:'',label:'API only'}]}
  ]};
  if(path.startsWith('/api/project-views/mac/')){
    const name=path.split('/').pop(),old=prefs.get(name)||blanks();
    if(!body)return old;
    if(body.revision!==old.revision)throw Error('stale revision');
    const next={...old,revision:old.revision+1};
    const keys=Object.keys(body).sort().join(',');
    if(keys==='previewUrl,revision')next.previewUrl=body.previewUrl;
    else if(keys==='hiddenTabs,revision'){next.hiddenTabs=body.hiddenTabs;next.configured=true;}
    else if(keys==='resetTabs,revision'&&body.resetTabs){next.configured=false;next.hiddenTabs=[];}
    else throw Error('expected one edited setting');
    prefs.set(name,next);bodies.push(body);return next;
  }
  if(path==='/api/project-graphs/group/core/architecture')return {revision:0,nodes:[{id:'db',kind:'database',label:'Journal store'}],edges:[]};
  if(path==='/api/project-preview/group/api-only')return {kind:'none',revision:'a'};
  if(path==='/api/project-preview/group/core')return body?
    {html:source+'<script>parent.postMessage({rendered:document.querySelector("h1").textContent},"*");<'+'/script>'}:
    {kind:'client',revision:String(version),pages:['page']};
  if(path.endsWith('/workspace/files'))return ['index.html'];
  if(path.endsWith('/workspace/read'))return {text:source,revision:String(version)};
  if(path==='/api/project-groups/core/workspace/save'){
    if(body.revision!==String(version))throw Error('file revision');
    source=body.text;version++;return {revision:String(version)};
  }
  if(path.endsWith('/folder-access'))return {status:'approved'};
  if(path.startsWith('/api/terminal/'))return {available:false};
  if(path.endsWith('/lookup'))return null;
  throw Error('Unexpected fixture route '+path);
}
onmessage=event=>{
  const m=event.data;
  if(!m||typeof m!=='object')return;
  const respond=value=>event.source.postMessage({id:m.id,value},'*');
  if(m.action==='api'){
    try{respond({data:handle(m.path,m.body)});}catch(e){respond({error:e.message})}
  }else if(m.action==='edit-source'){
    document.querySelector('#editor').contentWindow.postMessage({action:'edit-source'},'*');
  }else if(m.action==='fail'||m.action==='pass'){
    document.querySelector('output').textContent=m.action.toUpperCase()+' '+(m.text||'');
  }else if(m.action==='phase'){
    if(m.value!==undefined)phase=m.value;
    respond(phase);
  }else if(m.action==='summary'){respond({calls,bodies,version})}
};
"""
        client = r"""
let rpcId=0;
const pending=new Map();
function rpc(action,payload={}){return new Promise(resolve=>{
 const id=++rpcId;pending.set(id,resolve);parent.postMessage({action,id,...payload},'*');
})}
addEventListener('message',e=>{if(e.source===parent&&pending.has(e.data?.id)){
 const done=pending.get(e.data.id);pending.delete(e.data.id);done(e.data.value);
}});
window.fetch=async(path,init={})=>{
 const result=await rpc('api',{path,body:init.body?JSON.parse(init.body):undefined});
 return new Response(JSON.stringify(result.error?{error:result.error}:result.data),{status:result.error?400:200});
};
"""
        checks = r"""
const q=selector=>document.querySelector(selector), waitTick=()=>new Promise(resolve=>setTimeout(resolve,8));
const tab=id=>q('.project-tabs a[data-tab="'+id+'"]');
const button=(title,root=document)=>[...root.querySelectorAll('button')].find(x=>x.textContent===title);
const need=(test,label)=>{if(!test)throw Error(label+' at '+location.hash+' '+q('#err').textContent)};
async function until(test,label){
  const start=performance.now();
  while(performance.now()-start<2300){if(test())return;await waitTick();}
  need(false,label);
}
const frame=()=>q('.project-view iframe[title="프로젝트 화면 미리보기"]');
let painted='';
addEventListener('message',event=>{
 if(event.source===frame()?.contentWindow && event.origin==='null' && typeof event.data?.rendered==='string')
   painted=event.data.rendered;
});
const dialog=()=>q('dialog.project-view-settings[open]');
async function openPrefs(title){
 const trigger=title?button(title):q('.project-tab-options[aria-label="프로젝트 탭 설정"]');
 need(trigger,'settings action');trigger.click();await until(dialog,'dialog');
 need(title?!dialog().querySelector('fieldset')&&!dialog().querySelector('[type=checkbox]'):
   !dialog().querySelector('[type=url]'),'isolated settings');
}
const finish=()=>button('저장',dialog()).click();
function toggle(id,value){const box=dialog().querySelector('[value="'+id+'"]');if(box.checked!==value)box.click()}
function inputUrl(url){const input=dialog().querySelector('[type=url]');input.value=url;input.dispatchEvent(new Event('input',{bubbles:true}))}
const end=(action,text)=>parent.postMessage({action,text},'*');
async function editorSave(){
 await until(()=>q('.cm-content')?.textContent.includes('original-preview'),'editor original');
 const input=q('.source-workbench textarea[aria-label="소스 편집"]');
 input.value='<h1>saved-from-editor</h1>';
 input.dispatchEvent(new Event('input'));
 button('저장',q('.source-workbench')).click();
}
if(new URLSearchParams(location.search).has('editor')){
 addEventListener('message',e=>{if(e.source===parent&&e.data?.action==='edit-source')editorSave().catch(e=>end('fail',e.message))});
}else (async()=>{
 if(await rpc('phase')===0){
   await until(()=>location.hash==='#project/mac/core/preview' && painted==='original-preview','canonical cached group preview');
   need(frame().sandbox.contains('allow-scripts')&&!frame().sandbox.contains('allow-same-origin'),'opaque preview');
   parent.postMessage({action:'edit-source'},'*');
   await until(()=>painted==='saved-from-editor','cross-tab save refresh');
   await openPrefs('미리보기 URL 설정');inputUrl('https://preview.invalid/demo');finish();
   await until(()=>frame()?.getAttribute('src')==='https://preview.invalid/demo','URL mode save');
   await rpc('phase',{value:1});location.reload();return;
 }
 await until(()=>frame()?.getAttribute('src')==='https://preview.invalid/demo','persisted URL after reload');
 await openPrefs();for(const box of dialog().querySelectorAll('[type=checkbox]'))toggle(box.value,box.value==='terminal');
 finish();
 await until(()=>location.hash==='#project/mac/core/terminal'&&q('[data-view=terminal]')&&q('.project-tabs').children.length===1,'single supported tab');
 location.hash='#project/mac/side/preview';
 await until(()=>location.hash==='#project/mac/core/terminal'&&q('[data-view=terminal]'),'hidden old alias');
 await openPrefs();toggle('terminal',false);finish();
 await until(()=>q('.project-tabs')?.children.length===0&&q('.project-view')?.textContent.includes('표시할 탭'),'recoverable all hidden');
 await openPrefs();button('기본값 복원',dialog()).click();finish();
 await until(()=>tab('preview')&&tab('terminal'),'restored tabs');tab('preview').click();
 await until(()=>frame()?.getAttribute('src')==='https://preview.invalid/demo','reset kept original URL');
 await openPrefs('미리보기 URL 설정');inputUrl('');finish();
 await until(()=>painted==='saved-from-editor' && frame()?.srcdoc.includes('saved-from-editor'),'empty URL restores local preview');
 tab('architecture').click();await until(()=>q('.pg-canvas canvas')&&q('.pg-editor'),'architecture graph tab');
 need(location.hash==='#project/mac/core/architecture','whole group graph route');
 location.hash='#project/mac/api-only/preview';
 await until(()=>location.hash==='#project/mac/api-only/files'&&tab('files')&&!tab('preview'),'API metadata hides preview');
 await openPrefs();toggle('preview',true);finish();
 await until(()=>tab('preview'),'explicit preview for API-only');tab('preview').click();
 await until(()=>q('.project-view')?.textContent.includes('개발 서버 URL'),'API-only preview empty');
 await openPrefs('미리보기 URL 설정');inputUrl('https://preview.invalid/service');finish();
 await until(()=>frame()?.getAttribute('src')==='https://preview.invalid/service','manual URL overrides metadata');
 await openPrefs();button('기본값 복원',dialog()).click();
 need(dialog().querySelector('[value=preview]').checked,'explicit URL keeps preview effective on reset');
 finish();
 await until(()=>!dialog()&&frame()?.getAttribute('src')==='https://preview.invalid/service','URL kept after API-only tab reset');
 await openPrefs('미리보기 URL 설정');inputUrl('');finish();
 await until(()=>location.hash==='#project/mac/api-only/files'&&!tab('preview'),'clearing URL restores API-only defaults');
 const {calls,bodies,version}=await rpc('summary');
 need(version===2 && calls.includes('/api/project-groups/core/workspace/save') && !calls.includes('/api/project-views/mac/side'),'file saved and canonical prefs');
 need(bodies.some(b=>b.resetTabs)&&bodies.some(b=>b.previewUrl?.endsWith('/demo'))&&!q('#err').textContent,'persisted operations');
 end('pass','integrated');
})().catch(e=>end('fail',e.message));
"""
        live = ROOT / "live"
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            html = (live / "studio.html").read_text()
            def local(match):
                name = match.group(1)
                return (ROOT / name if name == "style.css" else live / name).as_uri()
            html = re.sub(r'(?<=href=")/([^"]+\.css)(?=")', local, html)
            html = re.sub(r'(?<=src=")/([^"]+\.js)(?=")', local, html)
            tag = f'<script src="{(live / "studio.js").as_uri()}"></script>'
            # A configuration can target HTTPS. Prevent the fixture from attempting network
            # access while confirming that the browser surface receives the persisted URL.
            html = html.replace('<head>', '<head><meta http-equiv="Content-Security-Policy" content="frame-src \'self\' about: data:">')
            html = html.replace(tag, f'<script>{client}</script>{tag}<script>{checks}</script>')
            (work / 'studio.html').write_text(html)
            for width in (390, 1200):
                with self.subTest(width=width):
                    page = work / f'test-{width}.html'
                    page.write_text(f'<output></output><script>{backend}</script>'
                                    f'<iframe width="{width}" height="900" src="studio.html#project/mac/side/preview"></iframe>'
                                    f'<iframe id="editor" width="{width}" height="800" src="studio.html?editor#project/mac/core/files"></iframe>')
                    out = browser_output(page.as_uri(), work/f"profile-{width}", ["PASS"])
                    self.assertEqual(out.strip(), "PASS integrated")
