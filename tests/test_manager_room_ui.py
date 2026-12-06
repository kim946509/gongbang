"""Run the manager conversation and route lifecycle in Chromium at two viewport widths."""
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which('node'), 'Chromium and Node required')
class ManagerRoomBrowser(unittest.TestCase):
    def test_sessions_delegation_retry_and_confirm(self):
        live=ROOT/'live'
        helpers=(live/'studio.js').read_text().split('const inks=')[0]
        checks=r"""
const sessions=[],saved={},requests=[],approvals=[],agents=[{name:'개발 담당',screen:'소스',id:'a',kind:'screen',duty:'코드'},
 {name:'Atlas 담당',screen:'project/mac/atlas',id:'project-b',kind:'project',host:'mac',project:'atlas',title:'Atlas',duty:'프로젝트 확인'}];
const updates=[];let rejected=0,disposals=0,newCount=0,fail=true,release,seq=1,reads=0,boardDisposals=0,boardEvents=[];
window.mountOfficeWorkboard=host=>{
 const office=document.createElement('div');host.append(office);
 return {office,events:()=>boardEvents,dispose(){boardDisposals++}};
};
const realOffice=window.renderManagerOffice;
window.renderManagerOffice=(host,list,events)=>{
 const live=realOffice(host,list,events);updates.push(events);
 return {update(a,e){updates.push(e);live.update(a,e)},dispose(){disposals++;live.dispose()}};
};
const clone=data=>JSON.parse(JSON.stringify(data));
async function api(path,b){
 if(path==='/api/manager')return clone({sessions,agents});
 if(path==='/api/manager/sessions'){
  const id='s'+ ++newCount,entry={id,title:'새 대화'};sessions.unshift(entry);saved[id]={...entry,messages:[],runs:[]};return clone(entry);
 }
 const [, , , ,id,action]=path.split('/'),s=saved[id];
 if(!s)throw Error(path);
 if(!action){reads++;return clone(s)}
 if(action==='confirm'){
  approvals.push(b);const r=s.runs.find(r=>r.id===b.runId);
  if(r.status!=='awaiting_confirmation')throw Error('이미 처리한 승인');
  r.status=b.approve?'applying':'declined';r.events.push({id:seq++,kind:b.approve?'applying':'declined',text:'결정 기록'});
  return {id:r.id,runId:r.id,status:r.status};
 }
 if(action!=='messages')throw Error(path);
 if(b.text==='비공개 예문 MANAGER'){rejected++;throw Object.assign(Error(b.text),{code:'sensitive_input'})}
 requests.push(b);
 if(fail){fail=false;throw Error('네트워크 오류')}
 await new Promise(ok=>release=ok);
 const rid='r'+seq++;s.title=b.text;sessions.find(x=>x.id===id).title=s.title;
 s.messages.push({id:seq++,role:'user',text:b.text,runId:rid,agent:'사용자'});
 s.runs.push({id:rid,status:'running',events:[{id:seq++,kind:'delegated',screen:'소스',agent:'개발 담당',text:'브랜치 조회'}]});
 return {id:rid,runId:rid,status:'running'};
}
const app=document.querySelector('#app'),q=s=>app.querySelector(s),b=t=>[...app.querySelectorAll('button')].find(n=>n.textContent===t);
const tick=()=>new Promise(r=>setTimeout(r,0));
async function wait(fn,why){for(let i=0;i<200;i++){if(fn())return;await new Promise(r=>setTimeout(r,14))}throw Error(why)}
function check(v,why){if(!v)throw Error(why)}
function type(text){const i=q('textarea');i.value=text;i.dispatchEvent(new Event('input'))}
function enter(options={}){q('textarea').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true,...options}))}
async function mount(){q('.manager-room')?.dispatchEvent(new Event('studio:dispose'));app.replaceChildren();
 const root=el('div',undefined,app);root.className='studio-view';const [,session,run]=location.hash.split('/');await renderManagerRoom(root,session,run);}
window.addEventListener('hashchange',mount);
(async()=>{
 location.replace('#manager');await wait(()=>q('.room-input')&&!q('textarea').disabled,'mounted');
 await tick();
 check(q('.manager-office-stage canvas') && q('.manager-office-roster').textContent.includes('Atlas 담당'),'real office roster');
 check(q('.manager-chat-head small').textContent==='공방 대표' && q('textarea').ariaLabel.includes('공방 대표'),'representative identity');
 check(q('.manager-chat').getBoundingClientRect().width<=innerWidth,'horizontal overflow');
 if(innerWidth<800){
  check(q('.manager-office-host').hidden,'mobile default');b('업무 공간').click();
  check(q('.manager-chat').hidden && !q('.manager-office-host').hidden,'mobile office');b('대화').click();
 }else check(q('.manager-office-host').getBoundingClientRect().right<=q('.manager-chat').getBoundingClientRect().left+1,'office and chat columns');
 type('브랜치 확인');q('textarea').dispatchEvent(new CompositionEvent('compositionstart'));enter();q('textarea').dispatchEvent(new CompositionEvent('compositionend'));
 enter({isComposing:true});enter({shiftKey:true});check(!requests.length,'IME submitted');
 enter();check(q('textarea').value===''&&q('.room-typing'),'immediate clear and typing');type('보존할 초안');
 await wait(()=>b('다시 보내기'),'failed retry');
 check(location.hash==='#manager/s1' && requests.length===1,'first route');
 b('다시 보내기').click();await wait(()=>release,'sending');check(q('.room-typing')&&q('.room-send').disabled,'double send');
 release();await wait(()=>q('.manager-run')?.dataset.status==='running','run acknowledged');
 check(requests.length===2 && requests[0].requestId===requests[1].requestId && newCount===1,'idempotency');
 check(q('.manager-thread').textContent.includes('개발 담당') && updates.at(-1).some(e=>e.screen==='소스'&&e.status==='running'),'delegation feed');
 const local=updates.at(-1).find(e=>e.screen==='소스');
 boardEvents=[{...local,id:700,session:'other',screen:'project/mac/atlas',agent:'Atlas 담당',text:'다른 대화의 배정'},
             {...local,session:'other',text:'중복 기록'},{...local,id:701,session:'s1',text:'이전 조회 상태'}];
 q('.manager-office-host').dispatchEvent(new Event('hq:activity'));
 check(updates.at(-1).length===2 && updates.at(-1).at(-1).id===700 &&
       !q('.manager-thread').textContent.includes('다른 대화의 배정'),'office merges other sessions and keeps chat scoped');
 boardEvents=[];q('.manager-office-host').dispatchEvent(new Event('hq:activity'));
 b('새 대화').click();await wait(()=>location.hash==='#manager/s2'&&q('textarea')?.value===''&&!q('.manager-run'),'new session');
 const restored=q('nav[aria-label="공방 대표 대화 기록"] a[href="#manager/s1"]');restored.closest('details').open=true;restored.click();
 await wait(()=>q('.manager-run')?.dataset.status==='running'&&q('textarea').value==='보존할 초안','restored draft and active run');
 const run=saved.s1.runs[0],lead=agents[0],peer=agents[1];
 run.events.push({id:seq++,kind:'peer_request',agent:peer.name,agentId:peer.id,sender:lead,recipient:peer,text:'저장소 확인 부탁'});
 run.events.push({id:seq++,kind:'peer_reply',agent:lead.name,agentId:lead.id,sender:peer,recipient:lead,text:'확인 완료'});
 run.status='awaiting_confirmation';run.proposal={action:'rename_project',args:{project:'studio',revision:39247,title:'<img onerror=unsafe>'},summary:'프로젝트 표시 이름을 변경합니다.'};
 run.events.push({id:seq++,kind:'proposal',agent:'총괄 매니저',text:'검토 요청'});saved.s1.messages.push({id:seq++,role:'assistant',runId:run.id,text:'**제안**을 확인하세요.',agent:'총괄 매니저'});
 saved.s1.messages.push({id:seq++,role:'assistant',runId:run.id,text:'변경 전 확인이 필요합니다.',agent:'공방 대표'});
 await wait(()=>b('승인하고 적용'),'approval prompt');
 const participants=[...q('.manager-run').querySelectorAll('.manager-event-participants')].map(n=>n.textContent);
 check(participants.some(t=>t.includes('공방 대표 → 개발 담당'))&&participants.includes('개발 담당 → Atlas 담당')&&participants.includes('Atlas 담당 → 개발 담당'),'actual directed participants');
 check(q('.manager-run summary small').textContent==='동료 보고 · Atlas 담당 → 개발 담당','latest exchange visible with timeline closed');
 check([...app.querySelectorAll('.room-byline')].filter(n=>n.textContent==='공방 대표').length===2 && !q('.manager-thread').textContent.includes('총괄 매니저') && saved.s1.messages.find(m=>m.role==='assistant').agent==='총괄 매니저','legacy and new representative bylines preserve saved identity');
 const card=q('.manager-proposal');check(q('.room-message.reply-markdown strong')?.textContent==='제안' && !card.querySelector('img'),'safe markdown and target name');
 check(card.innerText.includes('새 이름') && card.innerText.includes('studio') && card.innerText.includes('<img') && !card.innerText.includes('39247') && !card.innerText.includes('rename_project'),'plain Korean fields by default');
 card.querySelector('summary').click();check(card.innerText.includes('39247') && card.innerText.includes('rename_project'),'full action details');
 b('승인하고 적용').click();await wait(()=>q('.manager-run')?.dataset.status==='applying','approved');
 check(approvals.length===1 && approvals[0].runId===run.id && approvals[0].approve===true,'approval action');
 run.status='completed';run.events.push({id:seq++,kind:'completed',text:'적용 완료'});
 await wait(()=>q('.manager-run')?.dataset.status==='completed' && !q('.room-typing') && !q('.room-send').disabled,'completed');
 check(q('textarea').value==='보존할 초안' && disposals>=2 && boardDisposals===disposals,'draft or lifecycle');
 release=null;enter();await wait(()=>release,'second send');release();
 await wait(()=>saved.s1.runs.length===2 && q('[data-status=running]'),'next task');
 const r2=saved.s1.runs[1];r2.status='awaiting_confirmation';r2.proposal={action:'edit',args:{id:2},summary:'추가 변경'};
 await wait(()=>b('거절'),'second proposal');const sentBefore=requests.length;type('거절');enter();enter();
 await wait(()=>q('[data-status=declined]') && !b('거절'),'declined');
 check(approvals.length===2&&approvals[1].approve===false&&approvals[1].runId===r2.id && sentBefore===requests.length && q('textarea').value==='','typed decline confirmed once');
 const ended=reads;await new Promise(r=>setTimeout(r,1100));check(reads===ended,'idle polling');
 const s=saved.s1;function pendingRun(id){const r={id,status:'awaiting_confirmation',proposal:{action:'run_project_tests',args:{project:'studio'},summary:'테스트 실행'},events:[]};s.runs.push(r);return r}
 const one=pendingRun('one');await mount();type('승인');enter();await wait(()=>approvals.length===3,'typed approve');
 check(approvals[2].runId===one.id && approvals[2].approve===true && requests.length===sentBefore,'typed approval uses confirm');
 one.status='completed';const a=pendingRun('a'),other=pendingRun('other');await mount();
 release=null;type('승인');enter();await wait(()=>release,'ambiguous approvals sent as chat');check(requests.at(-1).text==='승인' && approvals.length===3,'multiple proposals never auto confirm');release();await tick();
 s.runs.at(-1).status='completed';other.status='declined';await mount();release=null;type('네');enter();await wait(()=>release,'normal response sent as chat');
 check(approvals.length===3 && requests.at(-1).text==='네','ambiguous words never confirm');release();await tick();s.runs.at(-1).status='completed';
 await mount();b('거절').click();await wait(()=>approvals.at(-1)?.runId===a.id && !approvals.at(-1).approve,'button decline still works');
 await mount();type('비공개 예문 MANAGER');await wait(()=>!q('.room-send').disabled,'ready for new manager turn');enter();await wait(()=>q('.manager-feedback')?.textContent.includes('민감한 정보'),'manager rejection reason');
 check(!q('.manager-chat').textContent.includes('비공개 예문 MANAGER')&&!q('textarea').value&&!b('다시 보내기')&&!b('초안으로 복원')&&!q('.room-typing'),'discard rejected manager pending message');
 await mount();await tick();check(rejected===1&&!q('.manager-chat').textContent.includes('비공개 예문 MANAGER'),'manager revisit does not restore or resubmit rejected question');
 release=null;type('새 일반 요청');enter();await wait(()=>release,'clean manager request after refusal');release();
 await wait(()=>s.messages.at(-1)?.text==='새 일반 요청','clean manager question stored');s.runs.at(-1).status='completed';
 location.hash='manager/s1/'+run.id;
 await wait(()=>q('[data-run-id="'+run.id+'"] details')?.open,'board link opens historical timeline');
 check(!document.hasFocus() || document.activeElement.closest('[data-run-id]')?.dataset.runId===run.id,'focus in selected run');
 parent.postMessage('PASS '+innerWidth,'*');
})().catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.message,'*'));
"""
        with tempfile.TemporaryDirectory() as tmp:
            temp=Path(tmp)
            studio=(live/'studio.html').read_text()
            css=f'<style>{studio.split("<style>")[1].split("</style>")[0]}</style>'
            for path in [ROOT/'style.css',*(live/n for n in ('studio-ui.css','design-layout.css','catalog-room.css','manager-room.css','manager-office.css'))]:
                css+=f'<link rel="stylesheet" href="{path.as_uri()}">'
            office=(live/'manager_office.js').read_text().replace("'/manager-characters.png'",repr((live/'manager-characters.png').as_uri()))
            js=''.join(f'<script src="{(live/n).as_uri()}"></script>' for n in ('reply_markdown.js','personal_live.js','manager_room.js'))
            (temp/'frame.html').write_text('<!doctype html><meta charset="utf-8">'+css+'<body data-page="manager"><main><div id="app"></div><p id="err"></p></main>'+js+'<script>'+office+'</script><script>'+helpers+'\n'+checks+'</script>')
            outer=temp/'index.html'
            outer.write_text('<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'+
                             ''.join(f'<iframe style="width:{w}px;height:900px" src="frame.html"></iframe>' for w in (390,1200)))
            verdict=browser_output(outer.as_uri(),temp/'chrome',['PASS 390','PASS 1200'])
            self.assertIn('PASS 390',verdict)
            self.assertIn('PASS 1200',verdict)
