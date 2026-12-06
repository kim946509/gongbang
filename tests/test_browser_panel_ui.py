"""Drive the room-bound operator through the live mobile and desktop chat routes."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which('node'),'requires Chromium')
class ChatBrowserUI(unittest.TestCase):
    def test_operator_input_origin_consent_and_conversation_isolation(self):
        fixture=r"""
const requests=[], rooms=new Map(), personalChats=[];let sequence=0,activeSession=null,submit=null,manualGate;
const origin='https://www.instagram.com', title='프로젝트';
const bitmap=document.createElement('canvas');bitmap.width=320;bitmap.height=200;bitmap.getContext('2d').fillRect(0,0,320,200);
const encoded=bitmap.toDataURL('image/jpeg');const wait=ms=>new Promise(r=>setTimeout(r,ms));
const nativeTimer=setTimeout;window.setTimeout=(fn,ms,...args)=>nativeTimer(fn,ms===850||ms===2500?55:ms,...args);
window.fetch=async(path,opts={})=>{
 const payload=typeof opts.body==='string'?JSON.parse(opts.body):opts.body;
 requests.push({path,payload,headers:opts.headers});let result={};
 if(path.startsWith('/api/browser/')){
   const [,,,kind,id,media]=path.split('/'), key=kind+'/'+id;
   if(!(kind==='personal'&&personalChats.some(c=>c.id===id))&&!(kind==='screen'&&id===activeSession))throw Error('missing room');
   const s=rooms.get(key)||{active:false};
   if(media){if(opts.credentials!=='same-origin'||!s.active||s.mode!=='owner')throw Error('bad media');}
   else if(payload.action==='open'){Object.assign(s,{active:true,mode:'owner',origin:new URL(payload.url).origin});}
   else if(payload.action==='control'){s.mode=payload.mode;}
   else if(payload.action==='frame'){result={image:encoded,width:320,height:200,origin:s.origin,mode:s.mode};}
   else if(payload.action==='close'){s.active=false;}
   else if(payload.action==='confirmShare'){s.pendingShare=false;s.shareTicket='';}
   else if(payload.action==='text'&&payload.secret){await new Promise(resolve=>{manualGate=resolve})}
   rooms.set(key,s);if(payload.action!=='frame')result={...s};
 }else if(path==='/api/catalog/agents')result={engines:{'Codex CLI':''},agents:[{id:'a',system:true,type:'dialogue',engine:'Hermes',name:'담당'}],bindings:{프로젝트:'a'}};
 else if(path==='/api/catalog/settings')result={name:'QA',providers:{}};
 else if(path==='/api/chats'&&payload){result={id:'p1'};personalChats.push({id:'p1',title:'새 대화',role:payload.role})}
 else if(path==='/api/chats')result=personalChats;
 else if(path==='/api/operations')result={projects:[],hosts:[],frameworks:[]};
 else if(path==='/api/project-groups')result={groups:[],candidates:[]};
 else if(path==='/api/projects'||path==='/api/project-services')result=[];
 else if(path==='/api/assistant'){
   if(payload.action==='new')activeSession='screen-'+ ++sequence;
   if(payload.action==='submit'){submit=payload;result={session:activeSession,status:'completed',requestId:payload.requestId};}
   else if(payload.action==='snapshot')result={session:activeSession,messages:submit?[['user',submit.text],['assistant','답변']]:[],answers:submit?[{requestId:submit.requestId,index:1}]:[],pending:null};
   else result={active:activeSession,sessions:activeSession?[{id:activeSession,title:'새 대화'}]:[]};
 }else throw Error(path);
 return new Response(JSON.stringify(result),{status:200});
};
"""
        checks=r"""
const q=s=>document.querySelector(s), find=(p,t)=>[...p.querySelectorAll('button')].find(b=>b.textContent===t);
const insist=(v,msg)=>{if(!v)throw Error(msg)};
async function until(fn,msg){for(let i=0;i<160;i++){if(fn())return;await wait(10)}throw Error(msg+' '+q('.room-browser')?.innerText+' calls '+requests.map(r=>r.payload?.action||r.path).slice(-12).join())}
const latest=action=>requests.filter(r=>r.payload?.action===action).at(-1);
async function openPage(){const box=q('.room-browser:not([hidden])'),field=box.querySelector('[type=url]');field.value=origin+'/';field.form.requestSubmit();await until(()=>!box.querySelector('[type=password]').disabled&&box.querySelector('img').getAttribute('src'),'ready');return box}
(async()=>{
 await until(()=>find(document,'대화 브라우저'),'personal trigger');insist(!requests.some(r=>r.path.startsWith('/api/browser/')),'no automatic launch');
 find(document,'대화 브라우저').click();await until(()=>q('.room-browser:not([hidden])'),'personal panel');
 let b=await openPage(), pass=b.querySelector('[type=password]');insist(location.hash==='#chat/p1'&&latest('open').path==='/api/browser/personal/p1','real personal id');
 pass.value='fixture-secret';pass.form.requestSubmit();insist(!pass.value,'synchronous password clear');await until(()=>manualGate,'private input pending');
 insist(latest('text').payload.secret&&latest('text').payload.expectedOrigin===origin,'protected origin');manualGate();await until(()=>!pass.disabled,'private returned');
 const pic=b.querySelector('img'),surface=pic.parentElement,r=pic.getBoundingClientRect();
 for(const e of ['pointerdown','pointerup'])surface.dispatchEvent(new PointerEvent(e,{pointerId:4,button:0,clientX:r.left+r.width*.5,clientY:r.top+r.height*.5,bubbles:true}));
 await until(()=>latest('click')&&!pass.disabled,'pointer');insist(Math.abs(latest('click').payload.x-160)<2,'pixel scale');
 surface.dispatchEvent(new WheelEvent('wheel',{deltaY:80,cancelable:true}));await until(()=>latest('scroll')&&!pass.disabled,'wheel');
 find(b,'Enter').click();await until(()=>latest('key')&&!pass.disabled,'remote Enter');
 const file=b.querySelector('[type=file]'),transfer=new DataTransfer();transfer.items.add(new File(['fixture bytes'],'private-image.png',{type:'image/png'}));file.files=transfer.files;file.form.requestSubmit();
 await until(()=>requests.some(r=>r.path.endsWith('/media'))&&!pass.disabled,'raw upload');const upload=requests.find(r=>r.path.endsWith('/media'));
 insist(!file.value&&upload.headers['X-Browser-Origin']===origin&&upload.payload instanceof File,'media isolated');
 find(b,'에이전트에 제어권 주기').click();await until(()=>b.querySelector('.rb-owner-controls').hidden,'delegated');
 insist(!submit && !find(b,'제어권 가져오기').disabled,'no automatic chat');
 find(b,'제어권 가져오기').click();await until(()=>!pass.disabled,'owner');
 const s=rooms.get('personal/p1');s.pendingShare=true;s.shareTicket='fixture-ticket';
 const approval=find(b,'현재 화면을 확인하고 게시 승인');await until(()=>!approval.hidden&&!approval.disabled,'review visible');
 insist(!latest('confirmShare'),'publication not automatic');approval.click();await until(()=>latest('confirmShare'),'explicit approval');
 insist(latest('confirmShare').payload.ticket==='fixture-ticket','exact approval');
 location.hash='projects';await until(()=>q('.screen-chat')&&!q('.room-browser'),'previous panel removed');
 if(innerWidth<940){q('[data-screen-toggle]').click();await until(()=>q('.screen-chat-sheet[open]'),'mobile chat')}
 await until(()=>!find(document,'대화 브라우저').disabled,'screen trigger');find(document,'대화 브라우저').click();await until(()=>q('.room-browser:not([hidden])'),'screen panel');
 b=await openPage();insist(latest('open').path==='/api/browser/screen/screen-1','selected server-issued screen session');
 const composer=q('.screen-chat-compose textarea');composer.value='테스트';composer.dispatchEvent(new Event('input'));composer.form.requestSubmit();await until(()=>submit,'screen send');
 insist(!JSON.stringify(submit).includes('fixture-secret')&&!JSON.stringify(submit).includes(origin)&&!submit.context.includes('비공개 입력')&&!submit.context.includes('private-image'),'browser absent from model context');
 find(b,'브라우저 종료').click();await until(()=>latest('close')&&b.querySelector('.rb-origin').parentElement.hidden,'close only current room');
 insist(rooms.get('personal/p1').active&&!rooms.get('screen/screen-1').active,'other room untouched');
 insist(!JSON.stringify({...localStorage,...sessionStorage}).includes('fixture-secret'),'secret not persisted');parent.postMessage('PASS','*');
})().catch(e=>parent.postMessage('FAIL '+e.message,'*'));
"""
        self.run_pages(fixture,checks,'chat')

    def run_pages(self,fixture,checks,route):
        live=ROOT/'live';html=(live/'studio.html').read_text()
        def local(m):return (ROOT/m[1] if m[1]=='style.css' else live/m[1]).as_uri()
        html=re.sub(r'(?<=href=")/([^"#]+\.css)(?=")',local,html)
        html=re.sub(r'(?<=src=")/([^"#]+\.js)(?=")',local,html)
        studio=f'<script src="{(live/"studio.js").as_uri()}"></script>'
        html=html.replace(studio,"<script>window.onerror=error=>parent.postMessage('FAIL '+error,'*')</script><script>"+fixture+'</script>'+studio+'<script>{'+checks+'}</script>')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'app.html').write_text(html)
            for width in (390,1200):
                with self.subTest(width=width):
                    outer=root/'test.html';outer.write_text(f'<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script><iframe width="{width}" height="1000" src="app.html#{route}"></iframe>')
                    self.assertEqual(browser_output(outer.as_uri(),root/f'profile-{width}',['PASS']).strip(),'PASS')

    def test_agent_browser_reveals_live_frame_preserves_dismissal_and_room(self):
        fixture=r"""
const requests=[], sessions=['p1','p2'].map(id=>({id,title:id,role:'자동'}));
const browserStates={},chatTurns={},messageRows={},answers={};
const ownerOrigin='https://example.org';let browserIndex=0,screenId='s1',holdState,releaseState;
const pixel=document.createElement('canvas');pixel.width=4;pixel.height=4;const image=pixel.toDataURL();
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms)), realTimer=setTimeout;
window.setTimeout=(fn,ms,...args)=>realTimer(fn,[1200,800,850].includes(ms)?35:ms,...args);
function openSession(key,by='chat'){browserStates[key]={active:true,mode:'owner',origin:ownerOrigin,instanceId:'instance-'+(++browserIndex),openedBy:by}}
function question(key,body){
  const turn={requestId:body.requestId,status:'running',text:body.text};
  chatTurns[key]=turn;(messageRows[key]||=[]).push(['user',body.text]);return turn;
}
function finishTurn(key){
  const turn=chatTurns[key];turn.status='completed';messageRows[key].push(['assistant','답변']);
  (answers[key]||=[]).push({requestId:turn.requestId,index:messageRows[key].length-1});
}
window.fetch=async(path,options={})=>{
 const body=options.body && JSON.parse(options.body);let result;
 requests.push({path,body});
 if(path.startsWith('/api/browser/')){
   const key=path.slice('/api/browser/'.length);
   const state=browserStates[key]||{active:false};
   if(body.action==='state'){
     if(holdState===key){holdState=null;await new Promise(resolve=>releaseState=resolve)}
     result=state;
   }else if(body.action==='frame')result={...state,image,width:4,height:4};
   else throw Error('unexpected action '+body.action);
 }else if(path==='/api/catalog/settings')result={name:'검증',providers:{}};
 else if(path==='/api/catalog/agents')result={agents:[{id:'fixed',system:true,name:'프로젝트 담당',engine:'Hermes'}],engines:{},bindings:{프로젝트:'fixed'}};
 else if(path==='/api/chats')result=sessions;
 else if(path.endsWith('/turns')){
   const id=path.split('/')[3],key='personal/'+id;
   if(body)result=question(key,body);
   else result={title:id,role:'자동',messages:messageRows[key]||[],turn:chatTurns[key]||null};
 }else if(path==='/api/operations')result={projects:[],hosts:[],frameworks:[]};
 else if(path==='/api/project-groups')result={groups:[],candidates:[]};
 else if(path==='/api/projects'||path==='/api/project-services')result=[];
 else if(path==='/api/assistant'){
   if(body.action==='new')screenId='s2';
   const key='screen/'+screenId,turn=chatTurns[key];
   if(body.action==='submit'){question(key,body);result={requestId:body.requestId,session:screenId,status:'pending'}}
   else if(body.action==='snapshot')result={session:screenId,messages:messageRows[key]||[],answers:answers[key]||[],
     pending:turn?.status==='running'?turn:null,failure:null};
   else result={sessions:[{id:screenId,title:screenId}],active:screenId};
 }else throw Error(path);
 return new Response(JSON.stringify(result));
};
"""
        checks=r"""
const q=selector=>document.querySelector(selector), panel=()=>q('.room-browser:not([hidden])');
const findButton=(p,name)=>[...p.querySelectorAll('button')].find(b=>b.textContent===name||b.ariaLabel===name);
const insist=(check,message)=>{if(!check)throw Error(message)};
async function until(fn,message){for(let i=0;i<160;i++){if(fn())return;await wait(10)}throw Error(message)}
const reads=key=>requests.filter(r=>r.path==='/api/browser/'+key&&r.body.action==='state').length;
function sendText(selector,text){const input=q(selector);input.focus();input.value=text;input.dispatchEvent(new Event('input'));input.form.requestSubmit();return input}
(async()=>{
 const key='personal/p1', other='personal/p2';
 await until(()=>reads(key)&&!q('.room-input textarea').disabled,'personal initial state');
 const count=reads(key);await wait(130);insist(reads(key)===count,'no idle discovery');
 findButton(document,'대화 브라우저').click();await until(()=>panel()&&reads(key)>count,'open empty browser controls');
 findButton(panel(),'접기').click();
 const input=sendText('.room-input textarea','공개 사이트 열어줘');
 await until(()=>chatTurns[key],'personal send');openSession(key);
 await until(()=>panel()?.querySelector('img').getAttribute('src'),'personal during turn');
 insist(document.activeElement===input,'auto reveal keeps composer focus');
 findButton(panel(),'접기').click();finishTurn(key);await until(()=>q('.agent-turn'),'personal completion');
 await wait(100);insist(!panel(),'dismissal respected on completion');
 location.hash='chat/p2';await until(()=>reads(other),'personal switch');
 const previous=reads(key);location.hash='chat/p1';
 await until(()=>reads(key)>previous,'old room state');
 await wait(80);insist(!panel(),'dismissal persists when reopened');
 openSession(key);document.dispatchEvent(new Event('visibilitychange'));
 await until(()=>panel()?.querySelector('img').getAttribute('src'),'new browser instance reveals');
 location.hash='projects';await until(()=>q('.screen-chat-compose textarea')&&!q('.screen-chat-compose textarea').disabled,'screen chat');
 if(innerWidth<940){q('[data-screen-toggle]').click();await until(()=>q('.screen-chat-sheet[open]'),'mobile chat')}
 await until(()=>reads('screen/s1'),'screen initial state');
 insist(!panel(),'no personal screenshot in screen room');
 sendText('.screen-chat-compose textarea','브라우저에서 확인해줘');
 await until(()=>chatTurns['screen/s1'],'screen send');openSession('screen/s1');finishTurn('screen/s1');
 await until(()=>panel()?.querySelector('img').getAttribute('src'),'screen after final answer');
 findButton(panel(),'접기').click();
 openSession('screen/s1');holdState='screen/s1';document.dispatchEvent(new Event('visibilitychange'));
 await until(()=>releaseState,'pending read in old room');
 findButton(q('.screen-chat-tools'),'새 대화').click();await until(()=>reads('screen/s2'),'new active screen room');
 releaseState();await wait(100);insist(!panel(),'stale state cannot open former room');
 openSession('screen/s2','owner');document.dispatchEvent(new Event('visibilitychange'));
 await wait(100);insist(!panel(),'manual browser stays folded until requested');
 insist(!requests.some(r=>r.path.startsWith('/api/browser/')&&!['state','frame'].includes(r.body.action)),'discovery never acts on site');
 parent.postMessage('PASS','*');
})().catch(error=>parent.postMessage('FAIL '+error.message,'*'));
"""
        self.run_pages(fixture,checks,'chat/p1')

    def test_representative_panel_follows_manager_session_and_preserves_chat(self):
        fixture=r"""
const offices=[], byRoom={}, clicks=[], states={}, frameReads={};
const canvas=document.createElement('canvas');canvas.width=8;canvas.height=5;const frameImage=canvas.toDataURL();
window.mountOfficeWorkboard=window.renderManagerOffice=undefined;
const realTimer=window.setTimeout;window.setTimeout=(fn,ms,...args)=>realTimer(fn,[1000,850].includes(ms)?40:ms,...args);
window.fetch=async(path,options={})=>{
 const body=options.body&&JSON.parse(options.body);let result;
 if(path==='/api/catalog/settings')result={name:'검증',providers:{}};
 else if(path==='/api/manager')result={agents:[],sessions:offices.map(({id,title})=>({id,title}))};
 else if(path==='/api/manager/sessions'){
  const id='office-'+(offices.length+1);result={id,title:'대표 대화 '+id,messages:[],runs:[]};offices.push(result);
 }else if(path.startsWith('/api/manager/sessions/')){
  const [, , , ,id,route]=path.split('/'),room=offices.find(s=>s.id===id);
  if(!room)throw Error('unknown manager room');
  if(!route)result=room;
  else if(route==='messages'){
   const run='run-'+id;room.messages.push({id:1,role:'user',text:body.text,runId:run});
   room.runs=[{id:run,status:'running',events:[]}];result={id:run,status:'running'};
  }else throw Error(path);
 }else if(path.startsWith('/api/browser/')){
  const [, , ,kind,id]=path.split('/');if(kind!=='manager'||!offices.some(s=>s.id===id))throw Error('unbound browser');
  clicks.push({id,body});let s=states[id]||{active:false};result=s;
  if(body.action==='open')result=states[id]={active:true,mode:'owner',origin:new URL(body.url).origin,openedBy:'owner',instanceId:id+'-manual'};
  if(body.action==='frame'){frameReads[id]=(frameReads[id]||0)+1;result={...s,image:frameImage,width:8,height:5};}
  if(body.action==='close')states[id]=result={active:false};
 }else throw Error(path);
 return new Response(JSON.stringify(result));
};
"""
        checks=r"""
const q=s=>document.querySelector(s),find=(p,title)=>[...p.querySelectorAll('button')].find(b=>b.ariaLabel===title||b.textContent===title);
const browser=()=>q('.manager-chat .room-browser:not([hidden])');
function assert(ok,msg){if(!ok)throw Error(msg)}
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,msg){for(let i=0;i<240;i++){if(fn())return;await delay(10)}throw Error(msg)}
(async()=>{
 await until(()=>!q('.manager-chat .room-input textarea')?.disabled&&find(document,'대화 브라우저'),'manager');
 assert(!clicks.length&&!offices.length,'unassigned room has no browser calls');
 const input=q('.manager-chat .room-input textarea'),type=text=>{input.value=text;input.dispatchEvent(new Event('input'))};
 type('초안 유지');find(document,'대화 브라우저').click();
 await until(()=>browser()&&location.hash==='#manager/office-1'&&clicks.length,'explicit creates real room');
 assert(input.value==='초안 유지'&&offices.length===1,'keep draft while creating');
 find(browser(),'접기').click();input.focus();type('사이트 열어줘');input.form.requestSubmit();
 await until(()=>offices[0].runs.length,'manager run');type('다음 초안');
 states['office-1']={active:true,mode:'agent',origin:'https://example.org',openedBy:'chat',instanceId:'first-chat-browser'};
 await until(()=>browser()?.querySelector('img').getAttribute('src'),'manager agent browser shown');
 assert(document.activeElement===input&&input.value==='다음 초안','preserve focus and draft');
 assert(browser().getBoundingClientRect().right<=innerWidth+1&&input.getBoundingClientRect().height>0,'panel fits');
 if(innerWidth<800){
  find(document,'업무 공간').click();assert(q('.manager-chat').hidden&&!browser(),'mobile office hides frame');
  const count=frameReads['office-1'];await delay(130);assert(frameReads['office-1']===count,'mobile workspace stops frames');
  find(document,'대화').click();await until(()=>browser()?.querySelector('img').getAttribute('src'),'mobile restores browser');
 }
 find(browser(),'접기').click();offices[0].runs[0].status='completed';
 offices[0].messages.push({id:2,role:'assistant',agent:'공방 대표',text:'조회 완료',runId:offices[0].runs[0].id});
 await until(()=>q('.manager-run')?.dataset.status==='completed','manager answer');assert(!browser(),'stay dismissed');
 const count=clicks.length;await delay(120);assert(clicks.length===count,'no idle browser polling');
 find(document,'새 대화').click();await until(()=>location.hash==='#manager/office-2'&&q('.manager-chat-head h1')?.textContent.includes('office-2'),'new room');
 assert(!browser()&&!q('.manager-thread').textContent.includes('조회 완료'),'separate rooms');
 find(document,'대화 브라우저').click();await until(()=>browser(),'manual browser');
 const addr=browser().querySelector('[type=url]');addr.value='https://example.net/';addr.form.requestSubmit();
 await until(()=>browser()?.querySelector('img').getAttribute('src'),'manual frame');find(browser(),'브라우저 종료').click();
 await until(()=>!states['office-2'].active,'close');assert(states['office-1'].active,'old browser untouched');
 const previous=q('.manager-chat-tools nav a[href="#manager/office-1"]');previous.closest('details').open=true;previous.click();
 await until(()=>q('.manager-chat-head h1')?.textContent.includes('office-1')&&q('.manager-thread').textContent.includes('조회 완료'),'reopened');
 assert(!browser()&&q('.manager-chat .room-input textarea').value==='다음 초안','previous room dismissal and draft');
 parent.postMessage('PASS','*');
})().catch(error=>parent.postMessage('FAIL '+error.message,'*'));
"""
        self.run_pages(fixture,checks,'manager')
