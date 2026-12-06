"""Drive the real personal workspace at two widths against an isolated, deterministic API."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import browser_output, CHROME

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "live"


@unittest.skipUnless(CHROME and shutil.which("node"), "requires Chromium and Node")
class PersonalWorkspaceBrowser(unittest.TestCase):
    def test_blank_send_retry_switch_document_history_and_mobile_navigation(self):
        reply = """| 지금 고민 | 추천 책 | 배울 수 있는 것 |
|---|---|---|
| 아이디어는 있는데 사람들이 돈을 낼지 모르겠어 | **『린 스타트업』** · 에릭 리스 | 돈과 시간을 크게 쓰기 전에, 작은 제품이나 서비스로 실제 수요를 확인하는 법 |
| 팔고 싶은 건 있는데 어떻게 알려야 할지 모르겠어 | **『마케팅 불변의 법칙』** · 알 리스, 잭 트라우트 | 고객이 내 상품을 어떤 말로 기억하게 할지 정하는 법. 사례는 오래됐지만 포지셔닝의 기본을 배우기 좋아요. |
| 혼자 시작해서 꾸준히 운영하고 싶어 | **『사업을 한다는 것』** · 마이클 E. 거버 | 제작, 주문, 고객 응대처럼 반복되는 일을 절차로 만들어 운영하는 법 |"""
        paragraph = ("아틀라스를 이미 만들었고 이제 사람들에게 알리고 싶다면, **『트랙션』(가브리엘 와인버그·저스틴 메어스)**부터 추천해요. "
                     "앞서 추천한 『퍼스널 MBA』가 사업 전반을 훑는 책이라면, 『트랙션』은 지금 궁금한 "
                     "**“첫 사용자를 어디서, 어떻게 데려오지?”**를 다루는 책이에요.")
        reply = paragraph + "\n\n" + reply
        api = """
let releaseAnswer, activeTurn=null;
const sessions = [], messages = [], settings = {providers:{},name:'공방'};
let saved = {revision:0,address:'',notes:''}, first=true, requests=0,rejected=0;
const restored=JSON.parse(sessionStorage.getItem('fixture-accepted')||'null');
if(restored){
  sessions.push(restored.chat);messages.push(...restored.messages);
  activeTurn=restored.turn;first=false;
  releaseAnswer=()=>{messages.push(['assistant','새로고침 후 답변',{name:'일반'}]);activeTurn.status='completed'};
}
window.fetch=async(path,options={})=>{
  const value=options.body && JSON.parse(options.body);
  let data;
  if(path==='/api/catalog/agents')data={engines:{'Codex CLI':''},agents:[
    {id:'fixed',type:'dialogue',system:true,name:'화면 담당',engine:'Hermes'},
    {id:'worker',type:'worker',system:false,name:'작업 담당',engine:'Hermes'},
    {id:'mine',type:'dialogue',system:false,name:'내가 만든 편집자',engine:'Hermes'}]};
  else if(path==='/api/catalog/settings')data=settings;
  else if(path==='/api/chats'&&!value)data=sessions;
  else if(path==='/api/chats'){sessions.unshift({id:'only',role:value.role,title:'새 대화'});data={id:'only'};}
  else if(path.endsWith('/rename')){sessions.find(x=>path.includes('/'+x.id+'/')).title=value.title;data={title:value.title};}
  else if(path.endsWith('/delete')){const id=path.split('/')[3];sessions.splice(sessions.findIndex(x=>x.id===id),1);data={deleted:id};}
  else if(path.endsWith('/role')){sessions[0].role=value.role;data=value;}
  else if(path.endsWith('/workspace')){
    if(value){if(value.revision!==saved.revision)throw Error('wrong revision');saved={...value,revision:saved.revision+1};}
    data=saved;
  } else if(path.endsWith('/turns')){
    const id=path.split('/')[3];
    if(!value)data={messages,turn:activeTurn,role:sessions[0].role,title:sessions[0].title};
    else{
      if(value.text==='비공개 예문 PERSONAL'){
        rejected++;return new Response(JSON.stringify({error:value.text,code:'sensitive_input'}),{status:400});
      }
      requests++;
      if(first){first=false;return new Response(JSON.stringify({error:'잠시 후 다시 보내세요.'}),{status:503});}
      if(!sessions.some(x=>x.id===id))sessions.unshift({id,role:value.createRole,title:value.text});
      if(activeTurn?.requestId!==value.requestId){
        activeTurn={requestId:value.requestId,text:value.text,status:'running',error:''};
        messages.push(['user',value.text,null]);
        const automatic=value.expectedRole==='자동';
        const responder={name:automatic?'문서 작성':value.expectedRole,engine:'Codex CLI',automatic};
        releaseAnswer=()=>{messages.push(['assistant',tableReply,responder]);activeTurn.status='completed'};
      }
      if(value.text==='새로고침 중 질문'&&!restored){
        sessionStorage.setItem('fixture-accepted',JSON.stringify({chat:sessions[0],messages,turn:activeTurn}));
        await new Promise(()=>{}); // Simulate navigation after acceptance but before the reply headers.
      }
      data={chat:id,requestId:value.requestId,status:activeTurn.status};
    }
  } else throw Error(path);
  return new Response(JSON.stringify(data));
};
"""
        literal_cases = [
            (r'\*\*“따옴표”\*\*를', '**“따옴표”**를'),
            ('`**“인라인”**를`', '**“인라인”**를'),
            ('```text\n**“코드”**를\n```', '**“코드”**를'),
            ('** “공백”**를', '** “공백”**를'),
            ('짝 없는 **“별표”', '짝 없는 **“별표”'),
        ]
        api = ("const tableReply="+json.dumps(reply)+",paragraph="+json.dumps(paragraph)+
               ",literalCases="+json.dumps(literal_cases)+";\n"+api)
        checks = """
const qs=s=>document.querySelector(s);
const wait=async fn=>{for(let i=0;i<200;i++){if(fn())return;await new Promise(r=>setTimeout(r,10));}throw Error('timeout '+fn)};
const test=(v,s)=>{if(!v)throw Error(s)};
function checkEmphasis(node){
  const p=node.querySelector('p'),marks=[...p.querySelectorAll('strong')];
  test(p.textContent===paragraph.replaceAll('**','') && marks.length===2,'rendered paragraph');
  test(marks[0].textContent==='『트랙션』(가브리엘 와인버그·저스틴 메어스)'&&marks[0].nextSibling.data.startsWith('부터'),'author and suffix');
  test(marks[1].textContent==='“첫 사용자를 어디서, 어떻게 데려오지?”'&&marks[1].nextSibling.data.startsWith('를'),'quote and suffix');
}
async function run(){
  if(restored){
    await wait(()=>qs('.room-typing')&&qs('.user-turn'));
    test(requests===1&&activeTurn.requestId===restored.turn.requestId,'same token recovered after reload');
    test(messages.filter(m=>m[1]==='새로고침 중 질문').length===1,'single durable outgoing message');
    releaseAnswer();await wait(()=>qs('.room-turns').textContent.includes('새로고침 후 답변')&&!qs('.room-typing'));
    test(sessions.length===1,'no duplicate personal chat after reload');return;
  }
  await wait(()=>qs('.room-suggestions button')&&!qs('.room-input textarea').disabled);
  const phone=innerWidth<761, input=qs('.room-input textarea'), send=qs('.room-send'), role=qs('.room-role select');
  test(!sessions.length && send.disabled,'blank screen');
  if(phone){
    test(qs('.personal-room').classList.contains('rail-folded'),'mobile recents collapsed');
    qs('.rail-toggle').click();test(!qs('.personal-room').classList.contains('rail-folded'),'recent conversations opened');qs('.rail-toggle').click();
    qs('#nav-open').click();test(qs('#nav-drawer').matches(':modal'),'open navigation');
    qs('#nav-close').click();await wait(()=>qs('body>#studio-nav'));
  }
  qs('.room-suggestions button').click();test(role.value==='문서 작성'&&input.value,'suggestion');
  test(!role.querySelector('[value="agent/fixed"]')&&role.querySelector('[value="agent/worker"]')&&role.querySelector('[value="agent/mine"]'),'personal dialogue options only');
  role.value='자동';role.dispatchEvent(new Event('change'));
  input.value='비공개 예문 PERSONAL';input.dispatchEvent(new Event('input'));send.click();
  await wait(()=>qs('.room-status').textContent.includes('민감한 정보'));
  test(rejected===1&&!messages.length&&!input.value&&!qs('.room-typing')&&!qs('#personal-history-list a')&&location.hash==='#chat','rejection removes personal optimistic turn and blank conversation');
  test(!document.body.innerText.includes('비공개 예문 PERSONAL') && !Object.keys(sessionStorage).some(k=>(sessionStorage.getItem(k)||'').includes('비공개 예문 PERSONAL')),'personal rejected input absent from history, draft and outbox');
  document.dispatchEvent(new Event('visibilitychange'));await new Promise(r=>setTimeout(r,35));
  test(rejected===1&&!qs('.user-turn'),'visibility change does not resend rejected personal question');
  input.value='검증 질문';input.dispatchEvent(new Event('input'));
  input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true}));test(!requests,'IME');
  send.click();await wait(()=>qs('.room-status').textContent.includes('다시 보내세요'));
  test(input.value==='검증 질문' && !sessions.length && !messages.length,'failed send kept draft');
  input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',shiftKey:true}));test(requests===1,'newline');
  input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}));
  await wait(()=>releaseAnswer&&qs('.room-typing .typing-dots'));
  test(qs('.room-typing').previousElementSibling.classList.contains('user-turn') && qs('.typing-dots').children.length===3 && !qs('.room-status').textContent,'inline waiting bubble');
  qs('.chat-top button').click();await wait(()=>qs('.room-compose h1') && !qs('.room-compose h1').hidden);
  if(qs('.personal-room').classList.contains('rail-folded'))qs('.rail-toggle').click();
  qs('#personal-history-list a').click();await wait(()=>qs('.room-typing'));
  releaseAnswer();await wait(()=>qs('.agent-turn .room-action') && !qs('.room-typing'));
  const sample=document.createElement('div');
  renderReplyMarkdown(sample, '<b>raw</b> [unsafe](javascript:alert) [문서](https://example.org)');
  test(!sample.querySelector('b,script') && sample.querySelectorAll('a').length===1 && sample.querySelector('a').rel==='noopener noreferrer','safe Markdown');
  for(const [source,literal] of literalCases){
    renderReplyMarkdown(sample,source);test(!sample.querySelector('strong')&&sample.textContent.trim()===literal,'literal: '+source);
  }
  renderReplyMarkdown(sample,'**“<img src=x>”**를 [문서](javascript:noop)');
  test(sample.querySelector('strong').textContent==='“<img src=x>”'&&!sample.querySelector('img,a'),'escaped markup inside bold');
  const table=qs('.reply-table table');
  checkEmphasis(qs('.agent-turn .reply-markdown'));
  test(table.tHead.rows[0].cells.length===3 && table.tBodies[0].rows.length===3 && table.querySelectorAll('strong').length===3,'Korean book table');
  if(phone)test(table.parentElement.scrollWidth>table.parentElement.clientWidth && document.documentElement.scrollWidth<=innerWidth,'contained table scroll');
  test(sessions.length===1&&messages.length===2&&location.hash==='#chat/'+sessions[0].id,'first real conversation');
  test(qs('#crumb').textContent==='검증 질문'&&qs('#personal-history-list a').textContent==='검증 질문','title');
  test(qs('.room-byline').textContent.includes('자동 선택 · 문서 작성 · Codex CLI'),'auto attribution after reopen');
  qs('.room-input-tools .room-action').click();test(!qs('.compose-menu').hidden,'options menu');const currentRole=qs('.room-role select');currentRole.value='일반';currentRole.dispatchEvent(new Event('change'));await wait(()=>!currentRole.disabled);
  test(sessions[0].role==='일반','persist role');
  qs('.agent-turn button').click();await wait(()=>qs('.room-document[open]'));
  const pane=qs('.room-document').getBoundingClientRect(),room=qs('.chat-body').getBoundingClientRect();
  test(phone ? pane.top>=room.bottom-1 : pane.left>=room.right-1,'responsive document position');
  const notes=qs('.document-fields textarea');test(notes.value===tableReply,'append answer');
  notes.value+=' 정리';notes.dispatchEvent(new Event('input'));await wait(()=>saved.notes===notes.value);
  qs('.artifact-tabs button:last-child').click();test(!qs('.document-fields input').closest('[hidden]'),'browser tab');
  qs('.document-fields input').value='https://example.com';qs('.document-actions .primary').click();
  await wait(()=>qs('.document-actions [role=status]').textContent==='저장됨');
  test(saved.address==='https://example.com','reference URL');
  qs('[aria-label="작업 자료 닫기"]').click();await wait(()=>!qs('.room-document[open]'));
  qs('.chat-top button').click();await wait(()=>qs('.room-compose h1') && !qs('.room-compose h1').hidden);
  test(sessions.length===1,'new composer creates no blank record');
  if(qs('.personal-room').classList.contains('rail-folded'))qs('.rail-toggle').click();
  qs('#personal-history-list a').click();await wait(()=>qs('.agent-turn .room-action'));
  test(qs('.room-role select').value==='일반','history opened');
  checkEmphasis(qs('.agent-turn .reply-markdown'));
  const liveInput=qs('.room-input textarea');liveInput.value='같은 문장';liveInput.dispatchEvent(new Event('input'));
  releaseAnswer=null;qs('.room-send').click();await wait(()=>releaseAnswer);
  const nextRole=qs('.room-role select');test(!nextRole.disabled,'can change next responder while waiting');
  nextRole.value='agent/mine';nextRole.dispatchEvent(new Event('change'));await wait(()=>!nextRole.disabled);
  releaseAnswer();
  await wait(()=>document.querySelectorAll('.agent-turn .reply-markdown').length===2);
  checkEmphasis([...document.querySelectorAll('.agent-turn .reply-markdown')].at(-1));
  test([...document.querySelectorAll('.room-byline')].at(-1).textContent.includes('일반 · Codex CLI')&&sessions[0].role==='agent/mine','pending reply retains actual responder');
  test(document.documentElement.scrollWidth<=innerWidth,'horizontal overflow');
  const rail=qs('.personal-rail');test(rail.closest('.chat-shell')&&!rail.closest('#studio-nav'),'internal rail');
  if(qs('.personal-room').classList.contains('rail-folded'))qs('.rail-toggle').click();
  const action=label=>{const d=qs('.room-history-row details');d.querySelector('summary').click();[...d.querySelectorAll('button')].find(b=>b.textContent===label).click();return qs('.room-chat-dialog')};
  let dialog=action('이름 변경');dialog.querySelector('input').value='사업 책';dialog.querySelector('[type=submit]').click();
  await wait(()=>qs('#personal-history-list a').textContent==='사업 책' && !qs('.room-chat-dialog'));
  test(qs('.chat-top strong').textContent==='사업 책' && qs('#crumb').textContent==='사업 책','renamed live title');
  dialog=action('삭제');dialog.querySelector('[type=button]').click();
  test(sessions.length===1 && !dialog.open,'cancel deletion');
  dialog=action('삭제');dialog.querySelector('[type=submit]').click();
  await wait(()=>location.hash==='#chat' && qs('#personal-history-list p'));
  test(!sessions.length && !qs('.agent-turn'),'deleted last chat');
  for(let n=0;n<80;n++)sessions.push({id:'old-'+n,title:'저장된 대화 '+n,role:'자동'});
  await route();
  if(qs('.personal-room').classList.contains('rail-folded'))qs('.rail-toggle').click();
  const all=qs('#personal-history-list');const links=all.querySelectorAll('a');
  test(links.length===80 && all.scrollHeight>all.clientHeight,'entire list scrolls');
  all.scrollTop=all.scrollHeight;test(links[79].getBoundingClientRect().bottom<=all.getBoundingClientRect().bottom+1,'oldest room reachable');
  messages.length=0;
  const question=qs('.room-input textarea');question.value='새로고침 중 질문';question.oninput();
  qs('.room-send').click();await wait(()=>sessionStorage.getItem('fixture-accepted'));
  location.reload();await new Promise(()=>{});
}
run().then(()=>parent.postMessage('PASS '+innerWidth,'*')).catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.message,'*'));
"""
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            for name in ["studio.js","personal_live.js","reply_markdown.js","studio-icons.svg"] + [p.name for p in LIVE.glob("*.css")]:
                shutil.copy2(LIVE/name,work/name)
            shutil.copy2(ROOT/"style.css",work)
            html = (LIVE/"studio.html").read_text()
            html = html[:html.index('<script src="/runtime_live.js">')] + (
                '<script>'+api+'</script><script src="reply_markdown.js"></script><script src="personal_live.js"></script>'
                '<script src="studio.js"></script><script>'+checks+'</script></body></html>')
            (work/"room.html").write_text(html.replace('href="/','href="'))
            for width in (390,1200):
                outer = '<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'
                outer += f'<iframe width="{width}" height="830" src="room.html?width={width}#chat"></iframe>'
                page = work/"index.html"
                page.write_text(outer)
                verdict = browser_output(page.as_uri(),work/("profile-"+str(width)),["PASS "+str(width)])
                self.assertIn("PASS "+str(width),verdict)
