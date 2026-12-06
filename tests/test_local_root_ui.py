"""Open an existing root through the same project-list action used in production."""
import shutil
import tempfile
import unittest
from pathlib import Path

from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which('node'), 'Chromium and Node required')
class LocalRootUi(unittest.TestCase):
    def test_register_live_folder_and_open_source(self):
        live=ROOT/'live'
        studio=(live/'studio.js').read_text().split('let hostSnapshot')[0]
        checks="""
const calls=[];
async function api(path,body){
 if(path==='/api/project-groups/dockroom/local'){calls.push(body);return {}}
 if(path==='/api/project-groups')return {groups:[],candidates:[]};
 return [];
}
window.ProjectOps={inventory:async()=>({projects:[]})};
(async()=>{
 await projectList(main);
 const imports=main.querySelector('details');imports.open=true;
 [...imports.querySelectorAll('button')].find(b=>b.textContent==='기존 폴더 그대로 열기').click();
 const dialog=document.querySelector('dialog[open]'), fields=dialog.querySelectorAll('input');
 fields[0].value='/Developer/ai/dockroom';fields[0].dispatchEvent(new Event('change'));
 if(fields[2].value!=='dockroom')throw Error('folder identifier');
 fields[1].value='공방';fields[3].value='https://demo.example/';
 [...dialog.querySelectorAll('button')].find(b=>b.textContent==='개발 서비스 추가').click();
 dialog.querySelector('[name=devName]').value='client';dialog.querySelector('[name=devPort]').value='3000';
 dialog.querySelector('form').requestSubmit();
 await new Promise(r=>setTimeout(r,0));
 if(calls.length!==1 || calls[0].title!=='공방' || calls[0].directory!=='/Developer/ai/dockroom' ||
   calls[0].revision!==0 || calls[0].previewUrl!=='https://demo.example/' || calls[0].devServices[0].member!=='dockroom' ||
   location.hash!=='#project/mac/dockroom/files' || document.querySelector('dialog[open]'))throw Error('registration');
 document.querySelector('output').textContent='PASS';
})().catch(e=>document.querySelector('output').textContent='FAIL '+e.message);
"""
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);page=folder/'index.html'
            page.write_text('<meta charset="utf-8"><output></output><div id="app"></div><p id="err"></p>'+
                f'<script src="{(live/"dev_services.js").as_uri()}"></script><script src="{(live/"project_groups.js").as_uri()}"></script><script src="{(live/"personal_live.js").as_uri()}"></script><script>{studio}\n{checks}</script>')
            self.assertEqual(browser_output(page.as_uri(),folder/'chrome',['PASS']).strip(),'PASS')

    def test_unversioned_worktree_browser_schema_and_page_flow_in_studio(self):
        import re
        live=ROOT/'live'
        fixture="""
const seen=[], group={mode:'local',primary:'diary',title:'Diary',directory:'/dev/diary',revision:1,
 members:[{name:'diary',label:'Diary',kind:'local',folder:'',repository:''}]};
window.fetch=async(path)=>{
 seen.push(path);
 let data;
 if(path==='/api/project-groups')data={groups:[group],candidates:[]};
 else if(path==='/api/project-views/mac/diary')data={configured:false,hiddenTabs:[],revision:0,previewUrl:''};
 else if(path==='/api/project-preview/group/diary')data={kind:'client',revision:'1',pages:['/']};
 else if(path==='/api/project-groups/diary/workspace/diary/git')data={versioned:false,baselineAt:1234,
  changes:[{path:'app/page.tsx',status:'수정'}],files:['app/page.tsx'],partial:false};
 else if(path==='/api/project-graphs/group/diary/flow')data={revision:0,partial:false,summary:'프로젝트에서 읽은 흐름',
  nodes:[{id:'page',label:'app/page.tsx',kind:'file',group:'diary'},
   {id:'model',label:'src/note.ts',kind:'file',group:'diary'}],
  edges:[{source:'page',target:'model',label:'import'}]};
 else if(path==='/api/project-graphs/group/diary/architecture')data={revision:0,nodes:[{id:'repo',label:'Diary',kind:'client'}],edges:[]};
 else if(path==='/api/project-groups/diary/workspace/insights')data={scanned:2,total:2,tables:[],relations:[],
  imports:[{source:'app/page.tsx',target:'src/note.ts'}],pages:[{path:'/',file:'app/page.tsx',links:['/note']}],
  browserStorage:[{kind:'localStorage',path:'app/page.tsx',operations:['setItem']}],
  models:[{name:'Note',path:'app/page.tsx',columns:[{name:'title',type:'string'}]}]};
 else if(path==='/api/assistant')data={sessions:[],active:null};
 else if(path==='/api/catalog/agents')data={agents:[],bindings:{}};
 else if(path==='/api/catalog/settings')data={name:'QA'};
 else if(path==='/api/operations')data={projects:[]};
 else if(path==='/api/projects'||path==='/api/project-services')data=[];
 else throw Error('unexpected '+path);
 return new Response(JSON.stringify(data));
};
"""
        checks="""
(async()=>{
 const q=s=>document.querySelector(s);
 async function text(value){
  for(let i=0;i<200;i++){if(q('.project-view')?.textContent.includes(value))return;await new Promise(r=>setTimeout(r,8))}
  throw Error(value+' '+q('#err').textContent);
 }
 await text('수정 · app/page.tsx');
 if(q('.project-commit-form')||q('.project-view').textContent.includes('최근 커밋'))throw Error('Git controls');
 q('[data-tab=erd]').click(); await text('브라우저 데이터 모델');await text('title');
 const storage=[...document.querySelectorAll('.project-view details')].find(d=>d.firstChild.textContent==='브라우저 저장소 사용 위치');
 storage.open=true;await text('localStorage · app/page.tsx · setItem');
 q('[data-tab=flow]').click();await text('프로젝트 소스 흐름');await text('src/note.ts');
 const pick=[...document.querySelectorAll('.pg-tools select')].find(s=>s.parentElement.firstChild.textContent==='항목 선택');
 pick.value='page';pick.dispatchEvent(new Event('change'));await text('나가는 연결');
 if(!q('.pg-canvas canvas')||!q('.pg-detail').innerText.includes('src/note.ts'))throw Error('flow canvas');
 q('[data-tab=architecture]').click();await text('아키텍처 설계안');
 if(!seen.includes('/api/project-graphs/group/diary/architecture')||!q('.pg-canvas canvas'))throw Error('workspace architecture');
 if(q('#err').textContent || seen.some(path=>path.includes('/api/projects/mac/') || path.endsWith('/history')))throw Error('wrong workspace');
 parent.postMessage('PASS '+innerWidth,'*');
})().catch(e=>parent.postMessage('FAIL '+e.message,'*'));
"""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            html=(live/'studio.html').read_text()
            def local(match):
                name=match.group(1)
                return (ROOT/name if name=='style.css' else live/name).as_uri()
            html=re.sub(r'(?<=href=")/([^"]+\.css)(?=")',local,html)
            html=re.sub(r'(?<=src=")/([^"]+\.js)(?=")',local,html)
            tag=f'<script src="{(live/"studio.js").as_uri()}"></script>'
            html=html.replace(tag,'<script>'+fixture+'</script>'+tag+'<script>'+checks+'</script>')
            (root/'inner.html').write_text(html)
            outer=root/'outer.html'
            outer.write_text('<output></output><script>onmessage=e=>document.querySelector("output").textContent+=e.data+" "</script>'+
                             ''.join(f'<iframe style="width:{width}px;height:950px" src="inner.html#project/mac/diary/git"></iframe>'
                                     for width in (390,1200)))
            result=browser_output(outer.as_uri(),root/'profile',['PASS 390','PASS 1200'])
            self.assertNotIn('FAIL',result)
            for width in (390,1200): self.assertIn('PASS '+str(width),result)
