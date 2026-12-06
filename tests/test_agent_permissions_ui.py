"""Read and change exact per-agent permissions through the catalog dialog in Chromium."""
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class AgentPermissionUi(unittest.TestCase):
    def test_fixed_custom_conflict_and_reopen(self):
        script = r"""
const target=document.querySelector('.studio-view');
const fixed={id:'fixed',system:true,name:'소스 담당',type:'dialogue',engine:'Hermes',duty:'소스 안내'};
const custom={id:'custom',name:'문서 담당',type:'dialogue',engine:'Codex CLI',duty:'문서 초안'};
const worker={...custom,id:'worker',type:'worker',write:true};
const manager={id:'office:representative',kind:'manager',name:'공방 대표',duty:'위임',engine:'Codex CLI'};
const project={id:'project-001',kind:'project',name:'샘플 담당',duty:'읽기 상담',engine:'Codex CLI',title:'샘플',host:'mac',project:'sample'};
const table={'office:representative':{permissions:[{id:'manager.delegate',label:'업무 위임',description:'담당자에게 위임',enabled:true}],revision:0},
 'project-001':{permissions:[{id:'project.consult',label:'프로젝트 상담',description:'읽기 상담',enabled:true},
 {id:'project.develop',label:'프로젝트 개발',description:'지정된 프로젝트의 코드 변경',enabled:false}],revision:0},
 fixed:{permissions:[
 {id:'source',label:'소스 읽기',description:'선택한 프로젝트의 코드',enabled:true},
 {id:'metadata',label:'메타데이터 읽기',description:'등록된 항목만 조회',enabled:true,editable:false},
 {id:'apply',label:'변경안 제출',description:'소유자 승인 필요',enabled:false}],revision:3},
 custom:{permissions:[{id:'chat',label:'개인 대화',description:'선택한 대화방',enabled:true}],revision:0},
 worker:{permissions:[],revision:0}};
const calls=[];
let finish, failGet=false, conflict=false, failRoster=true;
async function api(path,body) {
 calls.push({path,body});
 if(path==='/api/catalog/agents')return {agents:[fixed,custom,worker],screens:['소스'],bindings:{소스:'fixed'},engines:{},providers:{}};
 if(path==='/api/catalog/operational-agents'){
   if(failRoster){failRoster=false;throw Error('담당자 조회 연결 끊김')}
   return {agents:[manager,project]};
 }
 const parts=path.match(/^\/api\/catalog\/agents\/([^/]+)\/permissions$/);
 const id=parts && decodeURIComponent(parts[1]);
 if(!id) throw Error(path);
 const snapshot=table[id];
 if(!body){
  if(failGet){failGet=false;throw Error('조회 연결 끊김')}
  return structuredClone(snapshot);
 }
 if(conflict){conflict=false;snapshot.revision++;throw Error('다른 창에서 권한이 변경되었습니다. 다시 불러오세요.')}
 await new Promise(resolve=>finish=resolve);
 if(body.revision!==snapshot.revision)throw Error('stale');
 snapshot.permissions.find(p=>p.id===body.id).enabled=body.enabled;
 snapshot.revision++;
 return structuredClone(snapshot);
}
const check=(ok,msg)=>{if(!ok)throw Error(msg)}, tick=()=>new Promise(r=>setTimeout(r,0));
function button(root,name){return [...root.querySelectorAll('button')].find(b=>b.textContent===name)}
const dialog=()=>target.querySelector('dialog[open]'), sw=id=>dialog().querySelector('[data-permission="'+id+'"]');
async function open(name){const card=name ? [...target.querySelectorAll('article')].find(a=>a.querySelector('h3')?.textContent===name) : target;button(card,'상세 · 권한').click();await tick()}
async function close(){(button(dialog(),'닫기')||button(dialog(),'취소')).click();await tick()}
async function run(){
 await renderCatalog('agents',target);
 await open('소스 담당');
 check(dialog().getAttribute('aria-label')==='소스 담당' && dialog().textContent.includes('고정 담당 화면 · 소스'),'fixed target');
 check(dialog().querySelectorAll('[role=switch]').length===2 && dialog().textContent.includes('허용 · 고정'),'fixed permission');
 check(document.getElementById(sw('source').getAttribute('aria-labelledby')).textContent==='소스 읽기','accessible name');
 check(document.getElementById(sw('source').getAttribute('aria-describedby')).textContent.includes('프로젝트'),'accessible description');
 check(dialog().scrollWidth<=dialog().clientWidth+1 && dialog().getBoundingClientRect().width<=innerWidth,'dialog overflow');
 sw('source').focus();sw('source').click();sw('apply').click();
 check(calls.filter(c=>c.body).length===1 && sw('source').disabled && sw('apply').disabled,'serialize save');
 check(JSON.stringify(calls.at(-1).body)===JSON.stringify({id:'source',enabled:false,revision:3}),'POST exact');
 finish();await tick();
 check(sw('source').getAttribute('aria-checked')==='false' && dialog().textContent.includes('소스 읽기 권한을 제한했습니다.'),'saved result');
 conflict=true;sw('apply').click();await tick();
 check(!sw('apply') && dialog().textContent.includes('다른 창에서 권한이 변경'),'stale settings');
 button(dialog(),'권한 다시 불러오기').click();await tick();
 check(sw('apply').getAttribute('aria-checked')==='false' && calls.filter(c=>c.body).length===2,'reload never replays change');
 sw('apply').click();check(calls.at(-1).body.revision===5,'latest revision');finish();await tick();
 await close();
 button(target,'개인 대화 에이전트').click();failGet=true;await open();
 check(!sw('chat') && dialog().textContent.includes('조회 연결 끊김'),'initial read failure');
 button(dialog(),'권한 다시 불러오기').click();await tick();
 check(sw('chat') && !sw('source') && calls.at(-1).path.includes('/custom/'),'custom isolation');await close();
 button(target,'작업 에이전트').click();await open();
 check(!dialog().querySelector('[role=switch]') && dialog().textContent.includes('등록된 실행 권한이 없습니다.'),'worker empty');
 await close();button(target,'설정').click();
 check(!dialog().textContent.includes('도구 관리 권한'),'legacy selector');await close();
 button(target,'시스템 에이전트').click();await open('소스 담당');
 check(sw('apply').getAttribute('aria-checked')==='true' && sw('source').getAttribute('aria-checked')==='false','reopen');
 await close();
 button(target,'담당자 목록 다시 불러오기').click();await tick();await open('공방 대표');
 check(dialog().textContent.includes('위임') && sw('manager.delegate') && calls.at(-1).path.includes('office%3Arepresentative'),'representative');
 sw('manager.delegate').click();check(calls.at(-1).body.id==='manager.delegate','delegate switch');finish();await tick();
 await close();
 button(target,'프로젝트 담당').click();check(!button(target,'설정') && !button(target,'삭제'),'derived roles immutable');
 await open('샘플 담당');check(dialog().textContent.includes('읽기 상담') && dialog().textContent.includes('Mac / sample'),'project scope');
 sw('project.consult').click();check(calls.at(-1).path.endsWith('/project-001/permissions'),'project switch');
 finish();await tick();check(sw('project.develop') && !dialog().textContent.includes('코드 변경은 프로젝트 개발 담당자'),'managed development');
 sw('project.develop').click();check(calls.at(-1).body.id==='project.develop' && calls.at(-1).body.revision===1,'develop revision');finish();await tick();
 await close();button(target,'에이전트 추가').click();
 check(dialog().querySelector('select').value==='dialogue','new custom defaults from project group');await close();
}
run().then(()=>parent.postMessage('PASS '+innerWidth,'*')).catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.message,'*'));
"""
        sheets = ('style.css', 'live/studio-ui.css', 'live/design-layout.css', 'live/catalog-room.css')
        html = '<meta charset=utf-8>' + ''.join(f'<link rel="stylesheet" href="{(ROOT / name).as_uri()}">' for name in sheets)
        html += ('<main class="studio-view"></main>'
                 f'<script src="{(ROOT/"live/catalog_live.js").as_uri()}"></script><script>{script}</script>')
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder/'room.html').write_text(html)
            page = folder/'index.html'
            page.write_text('<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>' +
                            ''.join(f'<iframe width="{w}" height="850" src="room.html"></iframe>' for w in (390, 1200)))
            result = browser_output(page.as_uri(), folder/'profile', ['PASS 390', 'PASS 1200'])
        self.assertIn('PASS 390', result)
        self.assertIn('PASS 1200', result)
