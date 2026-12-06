"""Browser checks for the screen assistant with an isolated session API."""
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import CHROME, browser_output

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class ScreenChatBrowser(unittest.TestCase):
    def test_sessions_composition_consent_retry_and_proposals(self):
        studio = (ROOT / 'live/studio.js').read_text()
        code = studio.split('async function projectList(')[0]
        code += 'function appendReplyLinks(' + studio.split('function appendReplyLinks(', 1)[1].split('async function chatPage(', 1)[0]
        code += 'async function screenAssistant(' + studio.split('async function screenAssistant(', 1)[1]
        styles = (ROOT / 'live/studio.html').read_text().split('<style>')[1].split('</style>')[0]
        checks = r"""
const storageKey='screen-chat-test/'+innerWidth;
const seed=JSON.parse(sessionStorage.getItem(storageKey)||'null');
const sessionData=seed?.db||{}, sends=[], reads=[];
let counter=seed?.counter||0,failOnce=!seed,releaseReceipt,holdReceipt=!seed,failSnapshot=false;
const assert=(check,message)=>{if(!check)throw Error(message)};
const realTimer=window.setTimeout;window.setTimeout=(fn,ms,...args)=>realTimer(fn,ms===1200?60:ms,...args);
const tick=()=>new Promise(r=>setTimeout(r,0));
async function settle(){for(let i=0;i<5;i++)await tick();}
async function until(fn,label){for(let i=0;i<200;i++){if(fn())return;await new Promise(r=>setTimeout(r,8))}throw Error(label)}
const clone=value=>JSON.parse(JSON.stringify(value));
function complete(scope,id,fail=false){
  const chat=sessionData[scope].chats[id],turn=chat.pending;assert(turn,'no pending model');
  chat.pending=null;
  if(fail){chat.failure={...turn,error:'테스트 모델 오류'};return}
  chat.answers.push({requestId:turn.requestId,index:chat.messages.length});
  chat.messages.push(['assistant','**“추천?”**를 확인하세요.\n\n수정안\n```js\nconst n=2;\n```\nhttps://example.org/ref']);
}
async function api(path,body){
  if(path==='/api/catalog/agents')return {agents:[{id:'fixed',name:'소스 담당',engine:'Codex CLI'}],bindings:{소스:'fixed',Git:'fixed'}};
  assert(path==='/api/assistant' && ['소스','Git'].includes(body.screen),'wrong endpoint/screen');
  const state=sessionData[body.scope] ||= {active:null,sessions:[],chats:{}};
  const result=()=>clone({sessions:state.sessions,active:state.active});
  function fresh(title){const id='s'+ ++counter;state.sessions.unshift({id,title});state.chats[id]={session:id,messages:[],answers:[],pending:null,failure:null};state.active=id;return id}
  if(body.action==='sessions')return result();
  if(body.action==='snapshot'){
    reads.push([body.scope,body.session]);
    if(failSnapshot){failSnapshot=false;throw Error('조회 연결 끊김')}
    return clone(state.chats[body.session||state.active] || {session:null,messages:[],answers:[],pending:null,failure:null});
  }
  if(body.action==='new'){fresh('새 대화');return result()}
  if(body.action==='open'){assert(state.chats[body.session],'wrong scope');state.active=body.session;return result()}
  assert(body.action==='submit','UI must not wait for synchronous model');sends.push(clone(body));
  assert(/^[0-9a-f-]{36}$/i.test(body.requestId),'request id');
  if(body.text==='비공개 예문 SCREEN'){
    throw Object.assign(Error(body.text),{code:'sensitive_input'});
  }
  if(failOnce){failOnce=false;throw Error('연결 끊김')}
  const id=body.session||fresh(body.text),chat=state.chats[id];
  if(!chat.failure)chat.messages.push(['user',body.text]);
  else assert(body.retry===true && body.requestId===chat.failure.requestId && body.text===chat.failure.text,'retry must retain identity');
  chat.pending={text:body.text,requestId:body.requestId};chat.failure=null;
  if(holdReceipt){holdReceipt=false;await new Promise(resolve=>releaseReceipt=resolve)}
  return {session:id,requestId:body.requestId,status:'pending'};
}
let root,center;
async function mount(scope,screen='소스'){
  root?.querySelector('.screen-chat')?.dispatchEvent(new Event('studio:dispose'));
  document.querySelector('#page-actions').replaceChildren();
  root=el('div');root.className='studio-view project-detail';main.replaceChildren(root);center=panel(root);center.style.height='auto';
  const p=el('input',undefined,center);p.placeholder='파일 경로';p.value='source.js';
  const code=el('textarea',undefined,center);code.ariaLabel='소스 편집';code.value='const n=1;';
  await screenAssistant(root,screen,scope+'/'+innerWidth,center);
  if(screen==='소스'){
    root.querySelector('.desk-columns').classList.add('source-ide-layout');
    root.querySelector('.screen-chat').classList.add('ide-chat');
  }
  if(innerWidth<=940){
    document.querySelector('#page-actions button').click();
    assert(root.querySelector('dialog:modal>.screen-chat'),'mobile chat sheet');
  }
}
const q=s=>root.querySelector(s), b=text=>[...root.querySelectorAll('button')].find(n=>n.textContent===text), input=()=>q('.screen-chat-compose textarea');
function fill(value){input().value=value;input().dispatchEvent(new Event('input'));}
function enter(options={}){input().dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true,...options}));}
async function open(name){q('.screen-chat-tools details').open=true;await tick();b(name).click();await settle();}
(async()=>{
 const scope='mac/a/files/'+innerWidth,otherScope='mac/a/git/'+innerWidth;
 await mount('mac/a/files');
 if(seed){
   const chat=sessionData[scope].chats[seed.first];
   await until(()=>q('.room-typing'),'reload restores accepted pending turn');
   assert(q('.screen-chat-thread').querySelectorAll('.from-user').length===2,'reload inserted duplicate user');
   complete(scope,seed.first,true);
   await until(()=>b('다시 보내기'),'persisted model failure');
   await mount('mac/a/git','Git');await mount('mac/a/files');
   assert(q('.screen-chat-thread').textContent.includes('테스트 모델 오류'),'failed state on revisit');
   b('다시 보내기').click();await until(()=>chat.pending,'model retry');
   assert(sends[0].retry && sends[0].requestId===seed.token,'persisted failure same-token retry');
   complete(scope,seed.first);await until(()=>q('.screen-chat-thread').querySelectorAll('.from-agent').length===2,'completed after reloaded retry');
   assert(q('.screen-chat-thread').querySelectorAll('.from-user').length===2,'retry duplicated user bubble');
   assert(b('source.js 편집기에 적용'),'source proof survives reload and remote rerun');
   parent.postMessage('PASS '+innerWidth,'*');return;
 }
 const white='rgb(255, 255, 255)',dark='rgb(34, 35, 34)';
 const bg=selector=>getComputedStyle(q(selector)).backgroundColor;
 assert(bg('.screen-chat')===dark && bg('.screen-chat-compose textarea')==='rgb(25, 26, 25)' &&
        getComputedStyle(input()).color===white && bg('.screen-chat-footer .primary')==='rgb(218, 232, 199)','IDE palette');
 assert(q('.screen-chat-head').textContent.includes('소스 담당') && !q('.screen-chat select') && !q('.screen-chat input[type=checkbox]'),'fixed agent');
 const bounds=q('.screen-chat').getBoundingClientRect(), sendBox=b('보내기').getBoundingClientRect();
 assert(sendBox.width>30 && sendBox.right<=bounds.right && sendBox.bottom<=bounds.bottom,'composer layout '+innerWidth);
 fill('한글 질문');input().dispatchEvent(new CompositionEvent('compositionstart'));enter();
 input().dispatchEvent(new CompositionEvent('compositionend'));enter({isComposing:true});enter({shiftKey:true});await settle();
 assert(!sends.length,'IME or shift submitted');
 input().focus();assert(getComputedStyle(input()).outlineStyle==='none' && getComputedStyle(q('.screen-chat-compose')).outlineStyle==='solid','single source editor focus outline');
 enter();assert(q('.from-user')?.textContent.includes('한글 질문') && !input().value && q('.room-typing'),'instant optimistic send');
 await until(()=>b('다시 보내기'),'network retry');
 assert(sends.length===1 && q('.screen-chat-thread').textContent.includes('연결 끊김'),'failed submit receipt');
 b('다시 보내기').click();await until(()=>releaseReceipt,'backend accepted before receipt');
 const first=sessionData[scope].active;
 assert(sends[1].requestId===sends[0].requestId && sends[1].context.includes('const n=1;'),'retry identity and source context');
 assert(!b('새 대화').disabled && q('.room-typing') && b('보내기').disabled,'navigation available while awaiting receipt');
 fill('다음 초안');await mount('mac/a/git','Git');
 await mount('mac/a/files');await until(()=>q('.room-typing'),'reopened before receipt, server model still waiting');
 assert(q('.screen-chat-thread').querySelectorAll('.from-user').length===1,'pending row once');
 releaseReceipt();await settle();
 b('새 대화').click();await until(()=>!q('.from-user') && !b('새 대화').disabled,'new conversation during prior run');
 fill('다른 대화 초안');const readsNow=reads.length;
 await new Promise(r=>setTimeout(r,190));assert(reads.length===readsNow,'no polling previous or idle conversation');
 await open('한글 질문');assert(input().value==='다음 초안' && q('.room-typing'),'working conversation and draft restored');
 input().focus();input().setSelectionRange(1,3);failSnapshot=true;
 await until(()=>q('.screen-chat-status').textContent.includes('조회 연결 끊김'),'snapshot failure');
 await until(()=>!q('.screen-chat-status').textContent,'transient snapshot failure recovered');
 assert(input().selectionStart===1 && input().selectionEnd===3,'polling changed caret');
 const toggle=document.querySelector('[data-screen-toggle]');
 if(innerWidth<=940)b('담당 대화 닫기')?.click() || q('dialog').close();else toggle.click();
 await settle();const hidden=reads.length;await new Promise(r=>setTimeout(r,190));
 assert(reads.length===hidden,'polled hidden panel');toggle.click();
 complete(scope,first);await until(()=>q('.from-agent'),'background reply received');
 assert(input().value==='다음 초안' && q('.screen-chat-head small').textContent.includes('한글 질문'),'preserved next draft and title');
 assert(q('.from-agent .reply-markdown strong').outerHTML==='<strong>“추천?”</strong>' && q('.from-agent .reply-markdown strong').nextSibling.data.startsWith('를'),'live Korean emphasis');
 assert(q('.from-agent a').rel==='noopener noreferrer','safe links');
 assert(bg('.from-user .screen-chat-bubble')==='rgba(0, 0, 0, 0)' && getComputedStyle(q('.from-agent .screen-chat-bubble')).color==='rgb(238, 238, 238)','IDE replies');
 const source=q('textarea[aria-label="소스 편집"]'), path=q('input[placeholder="파일 경로"]');
 path.value='other.js';b('source.js 편집기에 적용').click();await settle();assert(source.value==='const n=1;','wrong file overwritten');
 path.value='source.js';source.value='newer';b('source.js 편집기에 적용').click();await settle();assert(source.value==='newer','new draft overwritten');
 source.value='const n=1;';b('source.js 편집기에 적용').click();await until(()=>source.value==='const n=2;','approved proposal');
 await mount('mac/b/files');assert(!input().value&&!q('.from-user'),'scope leaked');
 await mount('mac/a/files');assert(input().value==='다음 초안' && q('.from-user'),'reopen mounted scope');
 await mount('mac/a/git','Git');
 assert(bg('.screen-chat')==='rgb(242, 245, 237)' && bg('.screen-chat-compose textarea')===white &&
        getComputedStyle(q('.screen-chat-head small')).color==='rgb(99, 113, 94)','project tab palette');
 input().focus();assert(getComputedStyle(input()).outlineStyle==='none' && getComputedStyle(q('.screen-chat-compose')).outlineStyle==='solid','single project chat focus outline');
 fill('비공개 예문 SCREEN');enter();await until(()=>q('.screen-chat-status').textContent.includes('민감한 정보'),'rejection reason');
 const rejected=sends.at(-1).requestId;
 const roomBuffer=JSON.parse(sessionStorage.getItem('screen-chat-v2:'+JSON.stringify(['Git',otherScope])));
 assert(!roomBuffer.outbox[rejected]&&!roomBuffer.proofs[rejected]&&!JSON.stringify(roomBuffer).includes('비공개 예문 SCREEN'),'screen outgoing and source proof purged');
 assert(!q('.screen-chat').textContent.includes('비공개 예문 SCREEN')&&!b('다시 보내기')&&!q('.room-typing')&&!input().value,'rejected screen turn and retry removed');
 const deniedCount=sends.length;await mount('mac/a/git','Git');await settle();
 assert(sends.length===deniedCount&&!q('.screen-chat').textContent.includes('비공개 예문 SCREEN'),'reopen never redelivers rejected screen turn');
 fill('Git 상태');enter();await until(()=>sessionData[otherScope].active,'Git task started');complete(otherScope,sessionData[otherScope].active);await until(()=>q('.from-agent'),'Git answer');
 assert(bg('.from-user .screen-chat-bubble')===white && bg('.from-agent .screen-chat-bubble')===white,'project reply palette');
 assert(getComputedStyle(document.querySelector('.personal-room .chat-body')).backgroundColor===white &&
        getComputedStyle(document.querySelector('.personal-room .room-input')).backgroundColor===white,'personal palette');
 await mount('mac/a/files');fill('새로고침 후 받을 질문');enter();await until(()=>sessionData[scope].chats[first].pending,'pending before reload');
 sessionStorage.setItem(storageKey,JSON.stringify({db:sessionData,counter,first,token:sends.at(-1).requestId}));location.reload();
})().catch(error=>parent.postMessage('FAIL '+innerWidth+' '+error.message,'*'));
"""
        markdown = (ROOT / 'live/reply_markdown.js').as_uri()
        sheets = (ROOT/'live/ui-components.css', ROOT/'style.css')
        css = ''.join(f'<link rel="stylesheet" href="{path.as_uri()}">' for path in sheets)
        css += f'<style>{styles}</style>'
        for name in ('studio-ui.css','design-layout.css','project-views.css','project-groups.css','catalog-room.css','source-ide.css'):
            css += f'<link rel="stylesheet" href="{(ROOT/"live"/name).as_uri()}">'
        personal=(ROOT/'live/personal_live.js').as_uri()
        doc = f'<meta charset="utf-8">{css}<div id="page-actions"></div><main id="app"></main><p id="err"></p><div class="personal-room"><div class="chat-body"><div class="room-input"></div></div></div><script src="{markdown}"></script><script src="{personal}"></script><script>{code}\n{checks}</script>'
        outer = '<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'
        for width in (390, 1200):
            outer += f'<iframe style="width:{width}px;height:1100px" src="frame.html"></iframe>'
        with tempfile.TemporaryDirectory() as profile:
            folder=Path(profile)
            (folder/'frame.html').write_text(doc)
            page=folder/'test.html'
            page.write_text(outer)
            verdict = browser_output(page.as_uri(), folder/'chrome', ['PASS 390', 'PASS 1200'])
        self.assertIn('PASS 390', verdict)
        self.assertIn('PASS 1200', verdict)
