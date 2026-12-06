"""Exercise the shared desktop/mobile ttyd UI with a synthetic owner gateway in Chromium."""
from pathlib import Path
import shutil
import tempfile
import subprocess
import unittest

from test_project_ui import browser_output, CHROME, ROOT


@unittest.skipUnless(CHROME and shutil.which("node"), "requires Chromium and Node")
class TerminalSurfaceTests(unittest.TestCase):
    def test_owner_start_reconnect_expiry_and_dispose(self):
        checks = r"""
const url='/terminal-stream/gb-'+'a'.repeat(24)+'/';
const calls=[],frames=[];
let state, release, hold=false, mailError=false, openError=null, streamDenied=false;
async function api(path,body){
  calls.push({path,body});
  if(hold) return await new Promise(r=>release=r);
  if(body?.action==='open' && openError){const error=openError;openError=null;throw error}
  if(body?.action==='email-code'){
    if(mailError)throw Error('failed: synthetic@example.invalid');
    return {sent:true,retryAfter:60};
  }
  return state;
}
const delays=[],schedule=window.setTimeout;
window.setTimeout=(f,delay,...args)=>{delays.push(delay);return schedule(f,delay,...args)};
Object.defineProperty(HTMLIFrameElement.prototype,'src',{set(value){
  frames.push(value);
  if(streamDenied){queueMicrotask(()=>this.onerror?.());return}
  this.srcdoc='<div>fixture shell</div><textarea class="xterm-helper-textarea"></textarea>';
  this.addEventListener('load',()=>{this.contentWindow.term={rows:1,buffer:{active:{viewportY:0,
    getLine:()=>({translateToString:()=>'project $'})}}}},{once:true});
}});
const assert=(v,s)=>{if(!v)throw Error(s)}, tick=()=>new Promise(r=>setTimeout(r,10));
const until=async(test,label)=>{for(let i=0;i<200&&!test();i++)await tick();assert(test(),label)};
const active=(mount=url)=>({available:true,active:true,ttyd:mount,expiresAt:Date.now()/1000+4*3600});
const email=area=>[...area.querySelectorAll('button')].find(b=>b.textContent==='이메일로 확인 코드 받기');
(async()=>{
 for(const [i,host] of ['mac','group','mini'].entries()){
   const area=document.querySelector(i===1?'aside':'main'),q=s=>area.querySelector(s);
   state={available:true,active:false,requiresCode:true};
   const n=calls.length,f=frames.length;
   await renderTerminal(host,'샘플',area);
   assert(calls.length===n+1&&!calls[n].body&&calls[n].path==='/api/terminal/'+host+'/'+encodeURIComponent('샘플'),'capability');
   assert(host==='mini'?area.innerText.includes('15분')&&area.innerText.includes('사본'):
     !area.innerText.includes('원본 폴더')&&!area.innerText.includes('4시간'),'concise access');
   assert(!q('iframe')&&!q('textarea')&&frames.length===f,'no automatic shell');
   const input=q('input'),form=q('form');
   const send=email(area);assert(send&&!send.disabled&&form.hidden&&input.disabled,'explicit email before entry');
   assert(send.getClientRects().length>0 && getComputedStyle(send).color!==getComputedStyle(send).backgroundColor,'mail visible with contrasting label');
   if(host==='mac'){
     mailError=true;send.click();await tick();mailError=false;
     assert(!area.textContent.includes('synthetic@')&&q('[role=status]').textContent.includes('보내지 못'),'mail failure');
   }
   const before=calls.length;send.click();send.click();await tick();
   assert(calls.length===before+1&&calls.at(-1).body.action==='email-code'&&calls.at(-1).path===calls[n].path&&!q('iframe'),'email only');
   assert(input.type==='password'&&input.inputMode==='numeric'&&!form.hidden&&send.disabled&&send.textContent.includes('초'),'code entry and cooldown');
   input.value='123';form.requestSubmit();await tick();assert(calls.length===before+1,'short code');
   input.value='000234';hold=true;form.requestSubmit();
   assert(input.value===''&&q('[type=submit]').disabled&&calls.at(-1).body.code==='000234','confirm once');
   form.requestSubmit();assert(calls.length===before+2,'duplicate open');
   hold=false;release(active());
   await until(()=>q('[role=status]').textContent.includes('연결됨'),'connected');
   assert(q('iframe').title==='샘플 대화형 터미널'&&!q('iframe').inert&&frames.at(-1)===url,'real input surface');
   assert(!q('a').hidden&&q('a').rel.includes('noopener')&&q('a').getAttribute('href')===url,'safe tab');
   assert(!area.textContent.includes('000234'),'no displayed code');
   const connected=q('iframe');
   const surface=q('.interactive-terminal'),expand=q('[aria-pressed]');
   Object.defineProperty(surface,'requestFullscreen',{value:()=>Promise.reject(Error('not supported'))});
   const count=frames.length,shell=connected.contentDocument.querySelector('textarea');
   shell.value='session draft';shell.focus();expand.click();
   await until(()=>expand.getAttribute('aria-pressed')==='true','expanded fallback');
   assert(q('iframe')===connected && frames.length===count,'fullscreen shell');
   assert(shell===connected.contentDocument.activeElement,'fullscreen focus · '+connected.contentDocument.activeElement?.nodeName);
   const bounds=surface.getBoundingClientRect();assert(bounds.height>=innerHeight-2 && bounds.width>=innerWidth-2 &&
     connected.getBoundingClientRect().height>=innerHeight*.65,'fullscreen dimensions for standalone and dock');
   shell.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
   assert(expand.getAttribute('aria-pressed')==='false' && shell.value==='session draft' && !surface.hasAttribute('popover'),'escape from shell');
   state={...active(),sync:{saved:2,pending:1,conflicts:['src/demo.ts']}};
   [...area.querySelectorAll('button')].find(b=>b.textContent==='상태 다시 확인').click();await tick();
   assert(q('iframe')===connected,'status check keeps shell connected');
   assert(host==='mini'?q('details').hidden:q('details').open&&q('details').innerText.includes('충돌 1개')&&q('details').innerText.includes('src/demo.ts'),'write-through conflict');
   const max=(host==='mini'?15:240)*60*1000;
   assert(delays.some(delay=>delay>max-3000&&delay<=max),'session duration '+host);
   area.dispatchEvent(new Event('studio:dispose'));assert(area.querySelector('section').children.length===0,'dispose');
   state=active();const m=calls.length;
   await renderTerminal(host,'샘플',area);assert(!q('iframe')&&q('input').disabled,'reconnect requires click');
   q('[type=submit]').click();assert(calls.length===m+1,'reconnect did not launch');
   await until(()=>q('[role=status]').textContent.includes('연결됨'),'reconnect');
   const close=[...area.querySelectorAll('button')].find(x=>x.textContent==='세션 종료');
   state={available:true,active:false,requiresCode:false};
   close.click();await until(()=>!q('iframe'),'closed');
   assert(calls.at(-2).body.action==='close'&&calls.at(-2).body.session===url.split('/')[2]&&!calls.at(-1).body,'explicit close then state');
 }
 const area=document.querySelector('main'),q=s=>area.querySelector(s);
 state=active();await renderTerminal('mac','denied',area);
 state={available:true,active:false,requiresCode:true};streamDenied=true;q('[type=submit]').click();
 await until(()=>email(area)?.getClientRects().length&&!q('iframe'),'stream failure rechecks capability and restores visible authentication');
 streamDenied=false;
 state={available:true,active:false,requiresCode:true};
 await renderTerminal('group','existing-code',area);const before=calls.length;
 [...area.querySelectorAll('button')].find(b=>b.textContent==='이미 받은 코드 입력').click();
 assert(calls.length===before&&!q('input').disabled&&!q('form').hidden,'enter existing email code without resend');
 state=active();q('input').value='000234';q('form').requestSubmit();
 await until(()=>q('[role=status]').textContent.includes('연결됨'),'existing code works');
 state={available:true,active:false,requiresCode:false};await renderTerminal('mac','expired',area);
 state={...state,requiresCode:true};
 openError=Object.assign(Error('Code required'),{code:'terminal_confirmation'});
 const previous=calls.length;q('[type=submit]').click();
 await until(()=>email(area)&&!email(area).hidden&&!email(area).disabled,'expired grant immediately offers reauthorization');
 assert(calls.length===previous+2&&!calls.at(-1).body&&!q('iframe'),'capability refresh without mail or shell');
 [...area.querySelectorAll('button')].find(b=>b.textContent==='이미 받은 코드 입력').click();
 state={...state,requiresCode:false};openError=Error('synthetic shell error');
 q('input').value='000234';q('form').requestSubmit();
 await until(()=>q('[role=status]').textContent.includes('인증을 완료'),'accepted code survives failed launch');
 assert(!q('[type=submit]').disabled&&q('input').disabled&&!q('iframe'),'no second code required');
 state={available:true,active:false,requiresCode:false};
 await renderTerminal('group','other',area);
 assert(q('input').disabled&&!q('iframe'),'valid browser grant still requires explicit open');
 state=active();q('[type=submit]').click();
 assert(JSON.stringify(calls.at(-1).body)==='{"action":"open"}','no extra code sent');
 await until(()=>q('[role=status]').textContent.includes('연결됨'),'grant start');
 for(const mount of ['https://example.invalid/x','//evil.invalid/',url+'?token=1',url+'\n']){
   const count=frames.length;state=active(mount);
   await renderTerminal('mac','other',area);assert(!q('iframe')&&frames.length===count&&q('a').hidden,'invalid mount');
 }
 state={...active(),expiresAt:Date.now()/1000+.35};
 await renderTerminal('mac','other',area);q('[type=submit]').click();
 await until(()=>!q('iframe')&&q('[role=status]').textContent.includes('만료'),'expired removed');
 state={available:false,active:false,message:'격리 환경 준비 중'};
 await renderTerminal('mini','p',area);
 assert(q('[role=status]').textContent===state.message&&!q('iframe')&&q('form').parentElement.hidden,'unavailable');
 hold=true;const pending=renderTerminal('mac','stale',area);hold=false;
 state={available:false,active:false,message:'새 프로젝트'};await renderTerminal('mini','new',area);
 release(active());await pending;assert(!q('iframe')&&q('[role=status]').textContent==='새 프로젝트','stale GET');
 state={available:true,requiresCode:true,active:false};await renderTerminal('mini','new',area);
 email(area).click();await tick();
 await renderTerminal('mini','new',area);assert(!q('form').hidden,'cooldown remount');
 q('input').value='000234';hold=true;q('[type=submit]').click();hold=false;
 area.dispatchEvent(new Event('studio:dispose'));release(active());await tick();
 assert(!q('iframe')&&!q('section').children.length,'stale POST');
 const n=calls.length;await renderTerminal('mac','../private',area);assert(calls.length===n,'invalid project');
 parent.postMessage('PASS '+innerWidth,'*');
})().catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.message,'*'));
"""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            styles=''.join(f'<link rel="stylesheet" href="{path.as_uri()}">' for path in
                           (ROOT/'style.css',ROOT/'live/studio-ui.css',ROOT/'live/project-views.css',ROOT/'live/source-ide.css'))
            script = (ROOT/'live/terminal_live.js').as_uri()
            (work/'frame.html').write_text(f'<meta charset="utf-8">{styles}<main></main>'
                    f'<aside class="ide-terminal-body"></aside><script src="{script}"></script><script>{checks}</script>')
            page = work/'test.html'
            for width in (390,1200):
                with self.subTest(width=width):
                    page.write_text('<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script>'
                                    + f'<iframe width="{width}" height="850" src="frame.html"></iframe>')
                    verdict=browser_output(page.as_uri(),work/f'chrome-{width}',[f'PASS {width}'])
                    self.assertEqual(verdict.strip(),f'PASS {width}')

    def test_native_fullscreen_in_dock(self):
        driver = r"""
const {spawn}=require('child_process');
const [chrome,profile,url]=process.argv.slice(1);
const proc=spawn(chrome,['--headless','--disable-gpu','--disable-background-networking','--no-first-run','--remote-debugging-pipe','--user-data-dir='+profile],{stdio:['ignore','ignore','ignore','pipe','pipe']});
let seq=0,buffer='';const requests=new Map();
proc.stdio[4].setEncoding('utf8');proc.stdio[4].on('data',chunk=>{buffer+=chunk;let end;
 while((end=buffer.indexOf('\0'))>=0){const msg=JSON.parse(buffer.slice(0,end));buffer=buffer.slice(end+1);requests.get(msg.id)?.(msg);requests.delete(msg.id)}
});
function send(method,params,sessionId){return new Promise((resolve,reject)=>{const id=++seq;requests.set(id,m=>m.error?reject(Error(m.error.message)):resolve(m.result));proc.stdio[3].write(JSON.stringify({method,params,id,sessionId})+'\0')})}
(async()=>{try{
 const {targetId}=await send('Target.createTarget',{url:'about:blank'}),{sessionId}=await send('Target.attachToTarget',{targetId,flatten:true});
 await send('Page.navigate',{url},sessionId);
 const evaluate=async(expression,gesture=false)=>{const r=await send('Runtime.evaluate',{expression,userGesture:gesture,returnByValue:true},sessionId);if(r.exceptionDetails)throw Error(r.exceptionDetails.text);return r.result.value;};
 const until=async expr=>{for(let i=0;i<80;i++){if(await evaluate(expr))return;await new Promise(r=>setTimeout(r,25))}throw Error(expr)};
 await until('document.querySelector(".terminal-mail-action")?.getClientRects().length && !document.querySelector(".terminal-mail-action").disabled');
 await evaluate('document.querySelector("[aria-pressed]").click()',true);
 await until('document.fullscreenElement===document.querySelector(".interactive-terminal") && document.querySelector("[aria-pressed]").textContent==="전체 화면 종료"');
 await evaluate('document.querySelector("[aria-pressed]").click()',true);
 await until('!document.fullscreenElement && document.querySelector("[aria-pressed]").textContent==="전체 화면"');
 console.log('PASS');
 }catch(error){console.error(error.message);process.exitCode=1}finally{await send('Browser.close',{})}})();
"""
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp);page=work/'dock.html'
            page.write_text('<meta charset="utf-8"><div class="ide-terminal-body" id="dock"></div>'+
                            f'<script src="{(ROOT/"live/terminal_live.js").as_uri()}"></script>'+
                            '<script>async function api(){return {active:false,available:true,requiresCode:true}}renderTerminal("group","example",dock)</script>')
            result=subprocess.run(['node','-e',driver,CHROME,str(work/'profile'),page.as_uri()],capture_output=True,text=True,timeout=12)
            self.assertEqual((result.returncode,result.stdout.strip()),(0,'PASS'),result.stderr)
