"""Compose, send, retry and reopen real studio chat surfaces with isolated HTTP fixtures."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"),"Chromium and Node required")
class ComposerUI(unittest.TestCase):
    def test_mentions_uploads_and_room_bound_history(self):
        fixture=r"""
window.onerror=error=>parent.postMessage('FAIL '+error,'*');
const qaRoster=[
 {id:'proj',name:'제품 담당',kind:'project',screen:'project/mac/studio-data',project:'studio-data'},
 {id:'dialog',name:'문서 담당',screen:'agent/dialog',kind:'custom'},
 {id:'a',name:'관리 담당',screen:'프로젝트',kind:'screen'}];
const personal=[{id:'p1',title:'첫 대화',role:'자동'},{id:'p2',title:'다른 대화',role:'자동'}],runs={},posts=[],files=new Map();
const meta=new Map(), messages={p1:[['user','이전 질문',null,{mentions:[qaRoster[1]],attachments:[]}]],p2:[],s1:[],s2:[]};
const manager={id:'m1',title:'본부 대화',messages:[],runs:[]};let seq=0,selected='s1',failOnce=true;
const dev={name:'studio-data',phase:'ready',canDevelop:true,framework:'web',target:'mac',mode:'new',current:'',steps:[]};
window.mountOfficeWorkboard=window.renderManagerOffice=undefined;
window.fetch=async(path,options={})=>{
 const body=options.body&&JSON.parse(options.body);let data;
 const extras=b=>({mentions:(b.mentions||[]).map(id=>qaRoster.find(x=>x.id===id)),attachments:(b.attachmentIds||[]).map(id=>files.get(id))});
 if(path==='/api/chat-mentions')data={agents:qaRoster};
 else if(path==='/api/chat-attachments'){
   if(body.name==='error.log')return new Response(JSON.stringify({error:'파일을 확인하세요.'}),{status:400});
   if(Object.keys(body).sort().join()!=='data,name'||typeof body.data!=='string')throw Error('invalid upload');
   data={id:'file'+ ++seq,name:body.name,kind:body.name.endsWith('.png')?'image':'text'};files.set(data.id,data);
 }else if(path==='/api/catalog/settings')data={name:'검증',providers:{}};
 else if(path==='/api/catalog/agents')data={agents:[{id:'a',system:true,name:'관리 담당',type:'dialogue',engine:'Hermes'}],engines:{},bindings:{프로젝트:'a'}};
 else if(path==='/api/chats')data=personal;
 else if(path.endsWith('/turns')){
   const id=path.split('/')[3];
   if(body){
    posts.push({id,body});if(failOnce){failOnce=false;throw Error('임시 연결 오류')}
    runs[id]={requestId:body.requestId,text:body.text,status:'completed'};
    messages[id].push(['user',body.text,null,extras(body)],['assistant','답변']);data=runs[id];
   }else data={role:'자동',title:personal.find(s=>s.id===id).title,messages:messages[id],turn:runs[id]||null};
 }else if(path==='/api/chats/p1/workspace')data={notes:'',address:'',revision:0};
 else if(path==='/api/operations')data={projects:[],hosts:[],frameworks:[]};
 else if(path==='/api/project-groups')data={groups:[],candidates:[]};
 else if(path==='/api/projects'||path==='/api/project-services')data=[];
 else if(path.startsWith('/api/browser/'))data={active:false};
 else if(path==='/api/assistant'){
   if(body.action==='new')selected='s2';if(body.action==='open')selected=body.session;
   if(body.action==='submit'){
     posts.push({id:selected,body});messages[selected].push(['user',body.text,extras(body)],['assistant','답변']);
     runs[selected]={index:messages[selected].length-1,requestId:body.requestId};data={session:selected,status:'completed',requestId:body.requestId};
   }else if(body.action==='snapshot')data={session:selected,messages:messages[selected],answers:runs[selected]?[runs[selected]]:[],pending:null,failure:null};
   else data={sessions:[{id:'s1',title:'기존'},{id:'s2',title:'새 대화'}],active:selected};
 }else if(path==='/api/manager')data={agents:[],sessions:[manager]};
 else if(path==='/api/manager/sessions/m1/messages'){
   posts.push({id:'m1',body});manager.messages.push({id:++seq,role:'user',text:body.text,runId:'r1',...extras(body)});data={id:'r1',status:'completed'};
 }else if(path==='/api/manager/sessions/m1')data=manager;
 else if(path==='/api/operations/studio-data/agent'){posts.push({id:'developer',body});data={message:'요청 완료'}}
 else if(path==='/api/operations/studio-data')data=dev;
 else throw Error(path);
 return new Response(JSON.stringify(data));
};
"""
        checks=r"""
const q=s=>document.querySelector(s), wait=ms=>new Promise(r=>setTimeout(r,ms));
function expect(value,message){if(!value)throw Error(message)}
async function until(check,label){for(let i=0;i<210;i++){if(check())return;await wait(8)}throw Error(label+' route '+location.hash)}
const by=(p,label)=>[...p.querySelectorAll('button')].find(b=>b.ariaLabel===label||b.textContent===label);
const chips=input=>input.parentElement.querySelector('.chat-composer-chips');
const type=(input,value)=>{input.focus();input.value=value;input.setSelectionRange(value.length,value.length);input.dispatchEvent(new Event('input',{bubbles:true}))};
async function mention(input,search,choice){
 type(input,'@'+search);await until(()=>input.parentElement.querySelector('.chat-mention-popup:not([hidden]) [role=option]'),'open mention');
 const first=input.parentElement.querySelector('[role=option]');
 expect(first.textContent===choice,'expected '+choice+' got '+first.textContent);
 input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));
 expect(chips(input).textContent.includes(choice)&&!input.value,'mention consumed without sending');
}
const blob=(name,type='text/plain')=>new File([name.endsWith('.png')?Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg=='),c=>c.charCodeAt(0)):'fixture content'],name,{type});
async function attach(input,name,how='paste'){
 const f=blob(name,name.endsWith('.png')?'image/png':'text/plain'),dt=new DataTransfer();dt.items.add(f);
 if(how==='paste')input.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}));
 else if(how==='drop')input.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));
 else{const file=input.parentElement.querySelector('input[type=file]');file.files=dt.files;file.dispatchEvent(new Event('change'))}
 await until(()=>chips(input).textContent.includes(name)||input.parentElement.querySelector('.chat-composer-tray small')?.textContent.includes('파일을 확인'),'uploaded '+name);
}
(async()=>{
 const personalInput=()=>q('.room-input textarea');
 await until(()=>personalInput()&&!personalInput().disabled&&chips(personalInput()).textContent.includes('문서 담당'),'restored saved mentions');
 let input=personalInput();by(chips(input),'문서 담당 멘션 제거').click();
 type(input,'대화방별 개인 초안');
 location.hash='chat/p2';await until(()=>q('.chat-top strong')?.textContent==='다른 대화','switch personal room');
 location.hash='chat/p1';await until(()=>q('.chat-top strong')?.textContent==='첫 대화'&&personalInput()&&!personalInput().disabled,'return');
 input=personalInput();expect(!chips(input).textContent&&input.value==='대화방별 개인 초안','local explicit clearing and personal room draft');
 await mention(input,'studio-data','제품 담당');expect(!posts.length,'choose tag never sends');
 by(input.form,'옵션').click();expect(!input.form.querySelector('.compose-menu').hidden&&by(input.form,'파일 첨부'),'plus offers attachment');
 by(input.form,'옵션').click();await attach(input,'capture.png');expect(chips(input).querySelector('img')?.src.startsWith('blob:'),'local thumbnail');
 input.form.requestSubmit();await until(()=>posts.length===1&&chips(input).textContent.includes('capture.png'),'uncertain request retains attachment');
 input.form.requestSubmit();await until(()=>q('.user-turn a.chat-file'),'attachment-only request restored');
 expect(posts[0].body.requestId===posts[1].body.requestId&&!posts[1].body.text&&posts[1].body.mentions[0]==='proj'&&posts[1].body.attachmentIds.length===1,'exact retry request');
 expect(Object.keys(posts[1].body).every(k=>k!=='meta')&&!JSON.stringify(posts[1].body).includes('iVBOR'),'no raw data in chat');
 expect(q('.user-turn .chat-file').href.includes('?kind=personal&room=p1')&&!chips(input).querySelector('.chat-file')&&chips(input).textContent.includes('제품 담당'),'bound history and sticky mention');
 location.hash='projects';await until(()=>q('.screen-chat-compose textarea')&&!q('.screen-chat-compose textarea').disabled,'screen chat');
 if(innerWidth<940){q('[data-screen-toggle]').click();await until(()=>q('.screen-chat-sheet[open]'),'mobile chat open')}
 input=q('.screen-chat-compose textarea');expect(!chips(input).textContent,'scope isolation');
 by(input.form,'담당자 멘션').click();await until(()=>input.form.querySelector('[role=option]'),'picker');
 expect(input.form.querySelector('[role=option]').textContent==='제품 담당','recent used across rooms is top suggestion');
 by(input.form,'제품 담당').click();await attach(input,'screen.log','drop');input.form.requestSubmit();
 await until(()=>q('.from-user .chat-message-extras a'),'screen saved');expect(q('.from-user .chat-file').href.includes('kind=screen&room=s1'),'screen URL');
 by(q('.screen-chat-tools'),'새 대화').click();await until(()=>q('.screen-chat-head small').textContent.includes('새 대화')&&!input.disabled,'new screen topic');expect(!chips(input).textContent,'fresh room has no previous sticky tags');
 await attach(input,'error.log','picker');expect(!chips(input).querySelector('.chat-file')&&input.form.querySelector('[type=submit]').disabled,'upload errors cannot send');
 const dt=new DataTransfer();dt.items.add(new File([],'empty.txt',{type:'text/plain'}));input.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));
 await until(()=>chips(input).textContent.includes('empty.txt'),'empty text file accepted');
 const before=files.size,tooMany=new DataTransfer();
 for(let i=0;i<4;i++)tooMany.items.add(blob('more'+i+'.txt'));
 input.dispatchEvent(new DragEvent('drop',{dataTransfer:tooMany,bubbles:true,cancelable:true}));
 expect(files.size===before&&input.form.querySelector('.chat-composer-tray small').textContent.includes('최대 4개'),'client rejects oversized batch');
 location.hash='manager/m1';await until(()=>q('.manager-chat textarea')&&!q('.manager-chat textarea').disabled,'manager');
 input=q('.manager-chat textarea');await mention(input,'문서','문서 담당');await attach(input,'overview.md','picker');input.form.requestSubmit();
 await until(()=>q('.manager-thread a.chat-file'),'manager durable record');expect(q('.manager-thread .chat-file').href.includes('kind=manager&room=m1')&&posts.at(-1).body.mentions[0]==='dialog','manager metadata');
 const host=document.createElement('div');document.body.append(host);ProjectOps.manage(host,dev,'manage');input=host.querySelector('textarea[name=brief]');
 await attach(input,'notes.txt','drop');await mention(input,'문서','문서 담당');const start=by(host,'프로젝트 개발 에이전트 시작');
 expect(start.disabled,'developer requires written instruction');type(input,'등록한 화면 수정을 검토해줘');start.click();
 await until(()=>posts.at(-1).id==='developer'&&host.textContent.includes('요청 완료'),'developer action');
 expect(posts.at(-1).body.mentions[0]==='dialog'&&posts.at(-1).body.attachmentIds.length===1&&posts.at(-1).body.brief.includes('검토'),'developer bound fields');
 parent.postMessage('PASS','*');
})().catch(e=>parent.postMessage('FAIL '+e.stack,'*'));
"""
        live=ROOT/'live'
        html=(live/'studio.html').read_text()
        def local(m):
            return (ROOT/m[1] if m[1]=='style.css' else live/m[1]).as_uri()
        html=re.sub(r'(?<=href=")/([^"#]+\.css)(?=")',local,html)
        html=re.sub(r'(?<=src=")/([^"#]+\.js)(?=")',local,html)
        studio=f'<script src="{(live/"studio.js").as_uri()}"></script>'
        html=html.replace(studio,'<script>'+fixture+'</script>'+studio+'<script>{'+checks+'}</script>')
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'app.html').write_text(html)
            for width in (390,1200):
                with self.subTest(width=width):
                    outer=root/'test.html'
                    outer.write_text(f'<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script><iframe width="{width}" height="1000" src="app.html#chat/p1"></iframe>')
                    self.assertEqual(browser_output(outer.as_uri(),root/f'profile-{width}',['PASS']).strip(),'PASS')
