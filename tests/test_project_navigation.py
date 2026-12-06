"""Verify incremental hash navigation with the live shell, editor and chat in Chromium."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class ProjectNavigationTest(unittest.TestCase):
    def test_focus_shared_nodes_history_and_late_requests(self):
        fixture=r"""
const calls=[];
let failSlow,delayNext=false;
const members=[{name:'core',label:'API',kind:'server',folder:'backend',repository:'owner/backend'},
  {name:'phone',label:'iOS',kind:'ios',folder:'client',repository:'owner/mobile',workflow:'testflight.yml'},
  {name:'docs',label:'명세',kind:'docs',folder:'docs',repository:'owner/docs'},
  ...['web','worker'].map(name=>({name,label:name,kind:'server',folder:name,repository:'owner/'+name}))];
const group={primary:'core',title:'공동 프로젝트',directory:'/Developer/combo',revision:1,members};
window.fetch=async (path,init={})=>{
 calls.push(path);
 const result=v=>new Response(JSON.stringify(v));
 if(path==='/api/catalog/settings')return result({name:'QA'});
 if(path==='/api/project-groups')return result({groups:[group],candidates:[]});
 if(path==='/api/project-views/mac/core')return result({configured:false,revision:0,hiddenTabs:[],previewUrl:''});
 if(path==='/api/project-preview/group/core')return result({kind:'none',revision:'fixture',pages:[]});
 if(path==='/api/operations/core/lookup')return result(null);
 for(const name of ['web','worker']){
   if(path==='/api/operations/'+name+'/lookup')return result({name,repository:'owner/'+name,phase:'ready',target:'mini',mode:'import',framework:'node'});
   if(path==='/api/operations/'+name+'/local-status')return result({running:false});
   if(path==='/api/project-groups/core/monitor/'+name+'/logs')return result({logs:'INFO '+name+' ready',target:'mini',samples:[]});
   if(path==='/api/project-groups/core/monitor/'+name+'/monitoring')return result({logs:'',target:'mini',samples:[[Date.now()/1000,5,name==='web'?17:93,2]]});
 }
 if(path==='/api/assistant')return result({sessions:[],active:null});
 if(path==='/api/catalog/agents')return result({agents:[],bindings:{}});
 if(path==='/api/project-groups/core/workspace/files')return result(['main.py']);
 if(path==='/api/project-groups/core/workspace/read')return result({text:'print(42)',revision:'1'});
 if(path.startsWith('/api/terminal/'))return result({available:false,active:false,message:'테스트 연결 대기'});
 if(path.endsWith('/git')||path.endsWith('/diff'))return result({text:path.endsWith('/git')?'## main':'diff'});
 if(path.endsWith('/history')){
   if(delayNext){delayNext=false;await new Promise(resolve=>{failSlow=resolve});return new Response('{"error":"old failure"}',{status:400})}
   return result([{sha:'123456789',subject:'첫 커밋',date:'today'}]);
 }
 if(path==='/api/project-groups/core/runs/phone')return result({repository:'owner/mobile',runs:[]});
 if(path==='/api/projects')return result([{host:'mac',projects:[]}]);
 if(path==='/api/operations')return result({projects:[],hosts:[],frameworks:[]});
 if(path==='/api/project-services')return result([]);
 throw Error('unknown '+path);
};
"""
        checks=r"""
const q=s=>document.querySelector(s), pause=()=>new Promise(done=>setTimeout(done,6));
async function wait(test,label){for(let i=0;i<200;i++){if(test())return;await pause()}throw Error(label+' '+location.hash+' '+q('#err').textContent)}
function check(ok,label){if(!ok)throw Error(label)}
function click(node){node.focus();node.click()}
const tab=name=>q('.project-tabs [data-tab="'+name+'"]');
const routeKey=(tab,member='')=>'#project/mac/core/'+tab+(member?'/'+member:'');
const pick=name=>q('.group-repo-switch a[href$="/'+name+'"]');
(async()=>{
 await wait(()=>q('.cm-content')?.textContent==='print(42)' && q('.ide-terminal .interactive-terminal'),'source ready');
 const mainRoot=q('#app>.studio-view'),head=q('.project-heading'),title=head.firstChild,strip=q('.project-strip');
 const nav=q('.project-tabs'), gitTab=tab('git'), global=q('.studio-header'), side=q('#studio-nav'), toggle=q('#page-actions [data-screen-toggle]');
 const recent=q('#recent-menu-links a'),editor=q('.source-workbench'),dock=editor.querySelector('.interactive-terminal');
 const expand=q('.project-expand');
 click(expand);await wait(()=>expand.getAttribute('aria-pressed')==='true','project fullscreen');
 check(editor.isConnected && q('.project-tabs')===nav,'fullscreen replaced editor');
 click(expand);await wait(()=>expand.getAttribute('aria-pressed')==='false','restore project');
 if(innerWidth>760){
   click(q('#nav-open'));check(getComputedStyle(side).display==='none' && editor.isConnected,'collapse desktop sidebar');
   click(q('#nav-open'));check(getComputedStyle(side).display!=='none','restore desktop sidebar');
 }
 let disposed=0;editor.addEventListener('studio:dispose',()=>disposed++);
 const source=editor.querySelector('textarea[aria-label="소스 편집"]');source.value='안 저장한 초안';source.dispatchEvent(new Event('input'));
 function stable(){
  check(q('#app>.studio-view')===mainRoot && head===q('.project-heading') && title===head.firstChild && strip===q('.project-strip') &&
    nav===q('.project-tabs') && gitTab===tab('git') && global===q('.studio-header') && side===q('#studio-nav') &&
    toggle===q('#page-actions [data-screen-toggle]'),'shell or navigation replaced');
 }
 click(gitTab);await wait(()=>q('.project-commit') && location.hash===routeKey('git'),'git ready');
 stable();check(document.activeElement===gitTab && disposed===1 && !dock.children.length && recent.isConnected,'focus/dispose/recent');
 const memberNav=q('.group-repo-switch'),phone=pick('phone');
 click(phone);await wait(()=>q('.group-repo-switch [aria-current]')===phone && q('.project-commit'),'member git ready');
 stable();check(q('.group-repo-switch')===memberNav && phone===pick('phone') && document.activeElement===phone,'member switch lost focus');
 click(tab('deploy'));await wait(()=>q('.group-workflow [role=status]')?.textContent.includes('없습니다'),'deploy');
 stable();check(location.hash===routeKey('deploy','phone'),'deploy member context');
 history.back();await wait(()=>location.hash===routeKey('git','phone') && q('.project-commit'),'history back');
 history.forward();await wait(()=>location.hash===routeKey('deploy','phone') && q('.group-workflow'),'history forward');
 click(tab('logs'));await wait(()=>location.hash===routeKey('logs','phone') && q('[data-view=logs]')?.innerText.includes('기기 로그'),'app logs');
 check(!q('.log-lines') && q('[data-view=logs] a[href$="/deploy/phone"]'),'app status and build history');
 click(pick('docs'));await wait(()=>q('[data-view=logs]')?.innerText.includes('명세 저장소'),'documentation logs');
 click(tab('monitoring'));await wait(()=>location.hash===routeKey('monitoring','docs') && q('[data-view=monitoring]')?.innerText.includes('명세 저장소'),'docs monitoring');
 click(pick('web'));await wait(()=>q('.metric-grid')?.innerText.includes('17 MiB'),'web monitoring');
 const period=q('.monitor-period select');period.value='21600';period.dispatchEvent(new Event('change'));
 click(pick('worker'));await wait(()=>q('.metric-grid')?.innerText.includes('93 MiB'),'worker monitoring');
 check(q('.monitor-period select').value==='3600' && !q('.log-lines'),'monitoring isolation');
 click(pick('web'));await wait(()=>q('.monitor-period select')?.value==='21600','saved monitoring period');
 click(tab('logs'));await wait(()=>q('.log-lines')?.innerText.includes('web ready'),'web logs');
 const search=q('.log-filters input[type=search]');search.value='web';search.dispatchEvent(new Event('input'));
 click(pick('worker'));await wait(()=>q('.log-lines')?.innerText.includes('worker ready'),'worker logs');
 check(q('.log-filters input[type=search]').value===''&&!q('.metric-grid'),'log isolation');
 history.back();await wait(()=>q('.log-lines')?.innerText.includes('web ready'),'back to web logs');
 check(q('.log-filters input[type=search]').value==='web' && q('.group-repo-switch [aria-current]').textContent==='web','restored search and selection');
 check(!calls.some(p=>p.includes('/monitor/phone') || p.includes('/monitor/docs') || p.startsWith('/api/monitor/')),'unbound or unscoped reports');
 click(pick('core'));await wait(()=>q('[data-view=logs]')?.innerText.includes('배포 서비스를 연결'),'unregistered server logs');
 stable();delayNext=true;click(gitTab);await wait(()=>failSlow,'deferred Git request');
 click(tab('terminal'));await wait(()=>q('[data-view="terminal"] .interactive-terminal'),'standalone terminal');
 const termArea=q('[data-view="terminal"]'),surface=termArea.querySelector('.interactive-terminal');
 failSlow();await pause();check(!q('#err').textContent && termArea.isConnected && getComputedStyle(toggle).display==='none','stale result escaped');
 click(tab('files'));await wait(()=>q('.cm-content')?.textContent==='안 저장한 초안','source draft restored');
 stable();check(!surface.children.length && !toggle.hidden,'terminal disposal and chat control');
 check(calls.filter(p=>p==='/api/project-groups').length===1 && calls.filter(p=>p==='/api/catalog/agents').length===1 &&
  calls.filter(p=>p==='/api/operations/core/lookup').length===1,'redundant shared reads');
 if(innerWidth<=760){click(q('#nav-open'));await wait(()=>q('#nav-drawer').open,'mobile navigation')}
 click(q('#studio-nav [data-nav=projects]'));await wait(()=>q('.project-filter'),'leave project');
 check(!mainRoot.isConnected && global===q('.studio-header') && side===q('#studio-nav') && !q('#err').textContent,'global navigation');
 parent.postMessage('PASS','*');
})().catch(e=>parent.postMessage('FAIL '+e.message,'*'));
"""
        with tempfile.TemporaryDirectory() as folder:
            temp=Path(folder)
            live=ROOT/'live'
            html=(live/'studio.html').read_text()
            def local(match):
                name=match.group(1)
                return (ROOT/name if name=='style.css' else live/name).as_uri()
            html=re.sub(r'(?<=href=")/([^"]+\.css)(?=")',local,html)
            html=re.sub(r'(?<=src=")/([^"]+\.js)(?=")',local,html)
            tag=f'<script src="{(live/"studio.js").as_uri()}"></script>'
            html=html.replace(tag,'<output></output><script>'+fixture+'</script>'+tag+'<script>'+checks+'</script>')
            file=temp/'navigation.html'
            file.write_text(html)
            for width in (390,1200):
                with self.subTest(width=width):
                    outer=temp/f'viewport-{width}.html'
                    outer.write_text('<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script>'+
                                     f'<iframe style="width:{width}px;height:1100px" src="navigation.html#project/mac/core/files"></iframe>')
                    result=browser_output(outer.as_uri(),temp/f'profile-{width}',['PASS'])
                    self.assertEqual(result.strip(),'PASS')
