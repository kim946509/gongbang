"""Chromium checks for opening a complete schema, then exploring individual tables."""
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class ErdBrowser(unittest.TestCase):
    def test_overview_fit_selection_source_and_deployed_schema(self):
        styles = ''.join(f'<link rel="stylesheet" href="{path.as_uri()}">' for path in
                         (ROOT/'style.css', ROOT/'live/studio-ui.css', ROOT/'live/project-views.css'))
        checks = r"""
const q=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
function assert(ok,why){if(!ok)throw Error(why)}
function fitted(){
 const view=q('.erd-viewport'), bounds=view.getBoundingClientRect();
 assert(view.scrollHeight<=view.clientHeight+1 && view.scrollWidth<=view.clientWidth+1,'initial scroll');
 for (const n of all('.erd-node rect,.erd-edge')){
   const r=n.getBoundingClientRect();
   assert(r.x>=bounds.x && r.right<=bounds.right && r.y>=bounds.y && r.bottom<=bounds.bottom,'outside fit');
 }
}
try {
 const root=q('.project-diagram'), longName='public.a_table_with_an_extremely_long_name_to_truncate_safely';
 const names=['public.regions',longName,...Array.from({length:16},(_,i)=>'public.table_'+i)];
 const tables=names.map(name=>({name,sources:[{kind:'PostgreSQL',path:name}],columns:[
  {name:'id',type:'uuid',primary:true,nullable:false},{name:'region_id',type:'int',nullable:false}]}));
 const relations=names.slice(1,13).map(source=>({source,target:names[0],column:'region_id',targetColumn:'id',kinds:['FK']}));
 relations.push({...relations[0],column:'region_backup'},{...relations[0],source:names[0],target:names[0]});
 const data={tables,relations,imports:[],routes:[],total:18,scanned:18};
 renderInsights(root,data,{mode:'erd',liveSchema:true});
 assert(all('.erd-node').length===18 && all('.erd-edge').length===14,'omitted nodes or edges');
 assert(!q('.erd-detail table') && !q('.erd-node[aria-pressed=true]') && q('.erd-tools select').value==='','not overview');
 assert(root.textContent.includes('배포 PostgreSQL') && root.textContent.includes('관계 14개'),'provenance and cardinality');
 fitted();
 const selected=q('.erd-node[aria-label="'+longName+'"]');
 selected.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
 assert(q('.erd-detail h3').textContent===longName && selected.getAttribute('aria-pressed')==='true','keyboard select');
 assert(q('.erd-detail table').textContent.includes('PK · NOT NULL') && q('.erd-detail table').textContent.includes('FK · NOT NULL'),'column constraints');
 assert(q('.erd-detail li button').textContent.includes('public.regions.id (FK)'), 'target column');
 q('.erd-detail li button').click();
 assert(q('.erd-detail h3').textContent===names[0] && all('.erd-detail li').length===14,'all incident edges');
 const picker=q('.erd-tools select');
 picker.value=names[17];picker.dispatchEvent(new Event('change'));
 assert(q('.erd-detail h3').textContent===names[17] && !q('.erd-detail details'),'isolated table');
 picker.value='';picker.dispatchEvent(new Event('change'));
 assert(!q('.erd-detail h3'),'overview reselect');
 q('[aria-label="관계도 확대"]').click();
 assert(q('.erd-viewport').scrollWidth>q('.erd-viewport').clientWidth,'zoom');
 all('.erd-tools button').find(b=>b.textContent==='전체 맞춤').click();fitted();
 renderInsights(root,{scanned:2,total:4,truncated:true,tables:[tables[0]],relations:[
  {source:names[0],target:'external.owner',column:'owner_id',kinds:['JPA']}],
  routes:[{method:'GET',path:'/ping',handler:'ping',file:'api.py'}],imports:[{source:'api.py',target:'main.py'}]});
 assert(root.textContent.includes('분석 한도 도달') && all('.erd-node').length===2,'source or external table');
 q('[aria-label="external.owner"]').dispatchEvent(new MouseEvent('click',{bubbles:true}));
 assert(q('.erd-detail').textContent.includes('테이블 정의가 제공되지'),'external detail');
 all('nav button').find(b=>b.textContent.includes('소스 흐름')).click();
 assert(root.textContent.includes('/ping') && q('svg[aria-label="파일 간 import 방향"]'),'source flow');
 renderInsights(root,{tables:[],relations:[],scanned:0,total:0},{mode:'erd',liveSchema:true});
 assert(root.textContent.includes('표시할 사용자 테이블이 없습니다') && !q('.erd-tools'),'empty deployed');
 renderInsights(root,{tables:[],relations:[],scanned:0,total:0},{mode:'erd'});
 assert(root.textContent.includes('SQL 테이블 또는 JPA 엔티티'),'empty source');
 const models=[
  {name:'Diary',path:'app/diary/page.tsx',columns:[{name:'entries',type:'Entry[]'}]},
  ...['app/diary/page.tsx','app/archive.tsx'].map(path=>({name:'Entry',path,columns:[{name:'memo',type:'string',optional:true}]}))
 ];
 renderInsights(root,{models,scanned:2,total:2,imports:[{source:'a',target:'b'}],
  browserStorage:[{path:models[0].path,kind:'localStorage',operations:['getItem','setItem']}],
  modelRelations:[{path:models[0].path,source:'Diary',target:'Entry',column:'entries'}]});
 assert(all('.erd-node').length===3 && all('.erd-edge').length===1,'file scoped model overview');
 assert(q('.erd-viewport').textContent.includes('memo?') && q('.erd-viewport').textContent.includes('Entry[]'),'visible model fields');
 assert(!root.innerText.includes('getItem') && !root.innerText.includes('SQL 테이블'),'storage evidence collapsed');
 q('.erd-node[aria-label="Diary"]').dispatchEvent(new MouseEvent('click'));
 q('.erd-detail li button').click();
 assert(q('.erd-detail h3').textContent==='Entry · app/diary/page.tsx','correct model target');
 fitted();
 const many=Array.from({length:300},(_,i)=>({name:'table_'+i}));
 const dense=Array.from({length:1500},(_,i)=>({source:many[i%300].name,target:many[(i*7+11)%300].name,kinds:['FK']}));
 renderInsights(root,{scanned:50,total:50,tables:many,relations:dense},{mode:'erd'});
 assert(all('.erd-node').length===300 && all('.erd-edge').length===1500,'large schema');
 fitted();
 parent.postMessage('PASS '+innerWidth,'*');
} catch(error) {parent.postMessage('FAIL '+innerWidth+' '+error.message,'*')}
"""
        frame = (f'<meta charset="utf-8">{styles}<div class="studio-view project-view"><div class="project-diagram"></div></div>'
                 f'<script src="{(ROOT/"live/cytoscape.js").as_uri()}"></script>'
                 f'<script src="{(ROOT/"live/insights_view.js").as_uri()}"></script><script>{checks}</script>')
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder/'frame.html').write_text(frame)
            page = folder/'outer.html'
            page.write_text('<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'
                            + ''.join(f'<iframe width="{w}" height="{h}" src="frame.html"></iframe>' for w,h in ((390,844),(1080,820))))
            result = browser_output(page.as_uri(), folder/'profile', ['PASS 390', 'PASS 1080'])
        self.assertIn('PASS 390', result)
        self.assertIn('PASS 1080', result)
