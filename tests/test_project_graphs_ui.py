"""Browser coverage for actual Cytoscape layout, source drill-down and editable plans."""
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import browser_output, CHROME, ROOT


@unittest.skipUnless(CHROME and shutil.which('node'), 'requires Chromium and Node')
class ProjectGraphTest(unittest.TestCase):
    def test_large_flow_architecture_plan_and_accessible_fallback(self):
        script = r"""
const area=document.querySelector('main'), tick=()=>new Promise(r=>setTimeout(r,20));
const q=s=>area.querySelector(s);
const assert=(ok,n)=>{if(!ok)throw Error(n)};
const until=async(fn,n)=>{for(let n=0;n<100&&!fn();n++)await tick();assert(fn(),n)};
const label=t=>[...area.querySelectorAll('label')].find(l=>l.firstChild.textContent===t)?.querySelector('input,select');
const btn=t=>[...area.querySelectorAll('button')].find(b=>b.textContent===t);
const choose=(t,v)=>{const f=label(t);f.value=v;f.dispatchEvent(new Event('change'))};
const cyfn=window.cytoscape;let cy;
window.cytoscape=options=>{cy=cyfn(options);return cy};
const nodes=Array.from({length:50},(_,i)=>({id:'m'+i,label:'모듈 '+i,kind:'file',group:i<25?'server':'client',detail:'source/'+i+'.js'}));
const edges=nodes.slice(1).map((n,i)=>({source:'m'+i,target:n.id,label:'import'}));
(async()=>{
 renderProjectGraph(area,'flow',{nodes,edges,revision:0,partial:true,summary:'자료에서 확인한 import'});
 await until(()=>q('.pg-canvas canvas'),'actual Cytoscape');
 cy.resize();btn('전체 맞춤').click();
 assert(cy.nodes().length===2&&cy.edges().length===1&&q('.pg-heading').innerText.includes('일부 자료'),'fit group overview');
 const bb=cy.elements().renderedBoundingBox();
 assert(bb.x1>=-3&&bb.y1>=-3&&bb.x2<=cy.width()+3&&bb.y2<=cy.height()+3,'initial fit');
 assert(!q('.pg-editor')&&area.scrollWidth<=innerWidth,'read-only flow and mobile width');
 const z=cy.zoom();btn('확대').click();assert(cy.zoom()>z,'zoom');btn('축소').click();
 cy.getElementById('g:server').emit('tap');
 assert(label('범위').value==='server'&&cy.nodes().length===25,'canvas drill');
 label('항목 찾기').value='모듈 24';label('항목 찾기').dispatchEvent(new Event('input'));
 assert(label('항목 선택').options.length===2,'search within group');choose('항목 선택','m24');
 assert(q('.pg-detail').innerText.includes('source/24.js')&&q('.pg-detail').innerText.includes('나가는 연결'),'source selection evidence');
 btn('모듈 25').click();assert(label('범위').value==='client'&&label('항목 선택').value==='m25','cross-group edge selection');
 assert(cy.zoom()>=.95,'selected label readable');
 renderProjectGraph(area,'flow',{revision:0,nodes:nodes.map((n,i)=>({...n,group:'source',kind:i%2?'file':'document'})),edges});
 cy.getElementById('g:source').emit('tap');
 assert(!label('종류 필터').parentElement.hidden&&cy.nodes().length===2,'large single project by source kind');
 cy.getElementById('g:문서').emit('tap');assert(label('종류 필터').value==='문서'&&cy.nodes().length===25,'drill source kind');
 choose('항목 선택','m0');assert(cy.zoom()>=.95&&q('.pg-detail').innerText.includes('source/0.js'),'readable concrete node');
 const flowCy=cy;
 const real=[{id:'service',label:'API',kind:'service',group:'server',detail:'docker-compose.yml'}];
 let revision=0,failed=false,calls=[];
 const merge=plan=>({revision:++revision,nodes:[...real,...plan.nodes.map(n=>({...n,origin:'plan'}))],
   edges:plan.edges.map(e=>({...e,origin:'plan'}))});
 const save=async plan=>{calls.push(plan);await tick();if(failed)throw Error('다른 창에서 변경됨');
  assert(plan.revision===revision&&plan.nodes.every(n=>n.id!=='service')&&!plan.edges.some(e=>!e.source||!e.target),'only plan with revision');
  return merge(plan)};
 renderProjectGraph(area,'architecture',{revision:0,nodes:real,edges:[]},save);
 assert(flowCy.destroyed()&&cy.nodes().length===1&&q('.pg-editor'),'old canvas disposed');
 label('항목 이름').value='저장소';label('종류').value='database';btn('항목 추가').click();btn('항목 추가').click();
 await until(()=>revision===1&&cy.nodes().length===2,'persisted node');
 const id=calls[0].nodes[0].id;
 assert(/^plan-[0-9a-f]{32}$/.test(id)&&calls.length===1&&cy.getElementById('n:'+id).hasClass('plan'),'plan identity and style');
 choose('편집할 항목',id);label('항목 이름').value='기록 DB';btn('항목 변경').click();await until(()=>revision===2,'rename node');
 await tick();assert(cy.getElementById('n:'+id).data('label')==='기록 DB','renamed label');
 btn('그래프에서 양 끝 선택').click();cy.getElementById('n:service').emit('tap');cy.getElementById('n:'+id).emit('tap');
 assert(label('출발 항목').value==='service'&&label('도착 항목').value===id,'draw using graph nodes');
 label('연결 이름').value='쓰기';btn('연결 추가').click();await until(()=>revision===3&&cy.edges().length===1,'persisted directed link');
 assert(cy.edges()[0].source().data('ref')==='service'&&cy.edges()[0].target().data('ref')===id,'direction');
 choose('편집할 연결','0');label('연결 이름').value='조회';failed=true;btn('연결 변경').click();
 await until(()=>q('.pg-status').textContent.includes('다른 창'),'failed save');
 assert(label('연결 이름').value==='조회'&&revision===3&&!q('.pg-editor').inert,'retry preserved');
 failed=false;btn('연결 변경').click();await until(()=>revision===4,'retry');await tick();
 choose('편집할 연결','0');btn('연결 삭제').click();await until(()=>revision===5&&!cy.edges().length,'remove edge');
 choose('출발 항목','service');choose('도착 항목',id);btn('연결 추가').click();await until(()=>revision===6&&cy.edges().length===1,'second edge');
 choose('편집할 항목',id);btn('항목 삭제').click();await until(()=>revision===7&&cy.nodes().length===1&&!cy.edges().length,'remove planned node and links');
 const old=cy;area.dispatchEvent(new Event('studio:dispose'));assert(old.destroyed()&&!q('.project-graph'),'navigation dispose');
 delete window.cytoscape;
 renderProjectGraph(area,'flow',{nodes:nodes.slice(0,2),edges:edges.slice(0,1),revision:0});
 await until(()=>q('.pg-list').open&&q('.pg-list').innerText.includes('→'),'accessible directed fallback');
 assert(q('.pg-canvas').hidden&&q('.pg-list').innerText.includes('import'),'text fallback with evidence');
 parent.postMessage('PASS '+innerWidth,'*');
})().catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.stack,'*'));
"""
        live = ROOT/'live'
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            (tmp/'frame.html').write_text(f'<meta charset="utf-8"><link rel="stylesheet" href="{(live/"project-graphs.css").as_uri()}">'
                f'<script src="{(live/"cytoscape.js").as_uri()}"></script><script src="{(live/"project_graphs.js").as_uri()}"></script>'
                f'<main></main><script>{script}</script>')
            page = tmp/'index.html'
            page.write_text('<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'
                            + ''.join(f'<iframe width="{w}" height="1000" src="frame.html"></iframe>' for w in (390,1200)))
            result = browser_output(page.as_uri(), tmp/'profile', ['PASS 390', 'PASS 1200'])
            self.assertIn('PASS 390', result)
            self.assertIn('PASS 1200', result)
