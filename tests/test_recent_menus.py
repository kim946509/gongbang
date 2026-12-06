import re
import shutil
import tempfile
import unittest
from pathlib import Path

from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class RecentMenusTest(unittest.TestCase):
    def test_actual_route_order_deduplication_chat_privacy_and_reload(self):
        fixture = r"""
const fixtures={
 '/api/projects':[{host:'mac',projects:['sample']},{host:'mini',projects:[]}],
 '/api/operations':{projects:[]},'/api/operations/sample/lookup':null,
 '/api/project-services':[],'/api/runtime/mac/sample':{service:null},
 '/api/project-groups':{groups:[],candidates:[]},
 '/api/hosts':[{id:'mac',name:'Mac',online:true,containers:[]},{id:'mini',name:'미니 PC',online:true,containers:[]}],
 '/api/projects/mac/sample/git':{text:'## main'},'/api/assistant':{sessions:[],agent:null},
 '/api/catalog/settings':{name:'QA'}
};
window.fetch=async address=>new Response(JSON.stringify(fixtures[address]??null));
window.renderCatalog=async(page,area)=>{area.textContent=page};
window.renderPersonalRoom=async(area,chat)=>{area.textContent='개인 작업실 '+(chat||'')};
"""
        checks = r"""
const out=document.querySelector('output');
const recents=()=>[...document.querySelectorAll('#recent-menu-links a')].map(a=>[a.hash.slice(1),a.textContent]);
function assert(v,msg){if(!v)throw Error(msg+' '+JSON.stringify(recents())+' '+document.querySelector('#err').textContent)}
const pause=()=>new Promise(r=>setTimeout(r,15));
async function waitFor(check,msg){for(let i=0;i<120;i++){if(check())return;await pause()}assert(false,msg)}
async function go(path,label){
 const changed=new Promise(resolve=>addEventListener('hashchange',resolve,{once:true}));
 location.hash=path;await changed;
 await waitFor(()=>recents()[0]?.[0]===label,'visited '+path);
}
const paths=()=>recents().map(r=>r[0]).join('|');
const expected='chat|projects|hosts/mac|project/mac/sample/info|settings';
(async()=>{
 await waitFor(()=>recents().length>0,'sidebar ready');
 if(performance.getEntriesByType('navigation')[0].type==='reload'){
   assert(paths()===expected,'real reload restored sidebar order');
   assert(document.querySelector('#recent-menu-links a[aria-current=page]')?.hash==='#chat','active normalized on reload');
   out.textContent='PASS';return;
 }
 assert(paths()==='settings','fresh profile should only show the page visited');
 assert(!document.querySelector('#studio-nav a[href="#hosts/mac"],#studio-nav a[href="#hosts/mini"]'),'unexpected default host shortcuts');
 await go('projects','projects');
 await go('project/mac/sample/info','project/mac/sample/info');
 assert(recents()[0][1].includes('sample')&&recents()[0][1].includes('정보'),'project tab title');
 await go('hosts/mac','hosts/mac');
 await go('projects','projects');
 assert(paths()==='projects|hosts/mac|project/mac/sample/info|settings','revisit moves one item to the top');
 await go('chat/session-alpha','chat');
 await go('chat/session-beta','chat');
 assert(paths()===expected && recents()[0][1]==='개인 작업실','chat sessions share one menu');
 assert(!document.querySelector('#recent-menu-links').innerHTML.includes('session-'),'raw chat IDs retained in sidebar');
 location.reload();
})().catch(e=>out.textContent='FAIL '+e.message);
"""
        with tempfile.TemporaryDirectory() as temp:
            work=Path(temp)
            studio=ROOT/"live"
            html=(studio/"studio.html").read_text()
            html=re.sub(r'<script src="/[^"]+"></script>',"",html)
            html=re.sub(r'<link rel="stylesheet" href="/[^"]+">',"",html)
            scripts="".join(f'<script src="{(studio / name).as_uri()}"></script>'
                            for name in ("personal_live.js","project_ops.js","project_groups.js"))
            page=work/"index.html"
            page.write_text(html.replace("</body>",'<output></output>'+scripts+'<script>'+fixture+'</script>'+
                f'<script src="{(studio/"studio.js").as_uri()}"></script><script>'+checks+'</script></body>'))
            verdict=browser_output(page.as_uri()+"#settings",work/"profile",["PASS"])
            self.assertEqual(verdict.strip(),"PASS")
