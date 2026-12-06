"""Use the agents route and chat composer to update cards without remounting either pane."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class AgentChatCatalogUI(unittest.TestCase):
    def test_new_and_edited_agent_keep_chat_selection_focus_and_draft(self):
        fixture=r"""
window.onerror=msg=>parent.postMessage('FAIL '+msg,'*');
const fixed={id:'fixed',name:'에이전트 담당',system:true,type:'dialogue',engine:'Hermes',duty:'담당'};
const custom={id:'custom',name:'문서 담당',type:'dialogue',engine:'Hermes',duty:'문서 작성'};
const agents=[fixed];const messages=[],answers=[],submits=[];
let release,room='room-fixture',change=0;
window.fetch=async(path,options={})=>{
 const body=options.body && JSON.parse(options.body);let data;
 if(path==='/api/catalog/settings')data={name:'테스트'};
 else if(path==='/api/catalog/agents')data={agents,screens:['에이전트'],bindings:{에이전트:'fixed'},engines:{},providers:{}};
 else if(path==='/api/discovery/agents')data=[];
 else if(path==='/api/catalog/operational-agents')data={agents:[]};
 else if(path==='/api/assistant'){
  if(body.action==='sessions')data={sessions:[{id:room,title:'담당자 관리'}],active:room};
  if(body.action==='submit'){
   submits.push(body);
   if(body.session!==room || body.scope!=='agents' || body.screen!=='에이전트')throw Error('wrong room');
   messages.push(['user',body.text]);
   data={status:'pending',session:room,requestId:body.requestId};
  }
  if(body.action==='snapshot'){
   if(change<submits.length){
    await new Promise(resolve=>release=resolve);release=null;
    if(change===0)agents.push(custom);else custom.duty='문서 검토와 요약';
    messages.push(['assistant',change===0?'문서 담당 에이전트를 추가했습니다.':'문서 담당 에이전트의 역할을 변경했습니다.']);
    answers.push({index:messages.length-1,requestId:submits[change++].requestId});
   }
   data={session:room,messages,answers,pending:null};
  }
 }else throw Error(path);
 return new Response(JSON.stringify(data));
};
"""
        checks=r"""
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const until=async(fn,msg)=>{for(let i=0;i<180;i++){if(fn())return;await wait(10)}throw Error(msg)};
const q=s=>document.querySelector(s),findButton=(root,text)=>[...root.querySelectorAll('button')].find(b=>b.textContent===text);
const expect=(ok,msg)=>{if(!ok)throw Error(msg)};
(async()=>{
 await until(()=>q('.screen-chat-compose textarea')&&!q('.screen-chat-compose textarea').disabled,'initial chat');
 const tab=findButton(document,'개인 대화 에이전트');tab.click();
 const list=q('.agent-list'),chat=q('.screen-chat'),input=chat.querySelector('textarea'),form=input.form;
 const write=t=>{input.value=t;input.dispatchEvent(new Event('input'))};
 if(innerWidth<940){q('[data-screen-toggle]').click();await until(()=>q('.screen-chat-sheet[open]'),'mobile conversation')}
 const checkPanes=()=>{
  expect(q('.agent-list')===list && q('.screen-chat')===chat && chat.querySelector('textarea')===input,'preserve pane nodes');
  expect(tab.isConnected && tab.getAttribute('aria-pressed')==='true','user group preserved');
  expect(q('.screen-chat-head small').textContent.includes('담당자 관리') && location.hash==='#agents','keep active room and route');
 };
 write('문서 담당 에이전트를 추가해줘');form.requestSubmit();await until(()=>release,'pending create');
 write('다음 질문 초안');input.focus();release();
 await until(()=>list.textContent.includes('문서 작성'),'created card visible');
 checkPanes();expect(input.value==='다음 질문 초안' && document.activeElement===input,'preserve draft focus');
 write('문서 담당의 역할을 문서 검토와 요약으로 바꿔줘');form.requestSubmit();await until(()=>release,'pending edit');
 if(innerWidth>940)findButton(list,'설정').focus();
 release();await until(()=>list.textContent.includes('문서 검토와 요약'),'updated card visible');
 checkPanes();expect(submits.length===2&&list.querySelectorAll('article').length===1,'no duplicate');
 if(innerWidth>940)expect(document.activeElement===findButton(list,'설정'),'restore focus to matching agent and action');
 expect(chat.querySelectorAll('.from-agent').length===2,'conversation preserved');
 parent.postMessage('PASS '+innerWidth,'*');
})().catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.message,'*'));
"""
        live=ROOT/'live'
        html=(live/'studio.html').read_text()
        def local(match):
            return (ROOT/match[1] if match[1]=='style.css' else live/match[1]).as_uri()
        html=re.sub(r'(?<=href=")/([^"#]+\.css)(?=")',local,html)
        html=re.sub(r'(?<=src=")/([^"#]+\.js)(?=")',local,html)
        studio=f'<script src="{(live/"studio.js").as_uri()}"></script>'
        html=html.replace(studio,'<script>'+fixture+'</script>'+studio+'<script>'+checks+'</script>')
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            (folder/'app.html').write_text(html)
            for width in (390,1200):
                with self.subTest(width=width):
                    outer=folder/'test.html'
                    outer.write_text(f'<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script><iframe width="{width}" height="900" src="app.html#agents"></iframe>')
                    self.assertEqual(browser_output(outer.as_uri(),folder/f'profile-{width}',[f'PASS {width}']).strip(),f'PASS {width}')
