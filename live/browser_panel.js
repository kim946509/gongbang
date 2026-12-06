// Room-owned browser frames and direct operator input never pass through chat storage.
window.roomBrowser = function roomBrowser(parent, kind, id) {
  if(!['personal','screen','manager'].includes(kind)||typeof id!=='string'||!id||/[\s/\\]/.test(id))throw Error('대화를 먼저 선택하세요.');
  const path='/api/browser/'+kind+'/'+encodeURIComponent(id);
  const node=(tag,text,holder)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;holder?.append(n);return n};
  const button=(holder,label,fn)=>{const b=node('button',label,holder);b.type='button';b.onclick=fn;return b};
  const field=(holder,label,type)=>{const c=node('input',undefined,node('label',label,holder));c.type=type;c.ariaLabel=label;return c};
  const box=node('section',undefined,parent);box.className='room-browser';box.ariaLabel='대화 브라우저';box.hidden=true;
  const head=node('div',undefined,box);head.className='rb-head';node('strong','대화 브라우저',head);
  const owner=node('span','',head), hideButton=button(head,'접기',hide);
  const status=node('p','',box);status.setAttribute('role','status');
  const bar=node('form',undefined,box);bar.className='rb-address';
  const address=field(bar,'열 주소','url');address.placeholder='https://';address.required=true;address.autocomplete='off';
  const open=node('button','주소 열기',bar);open.type='submit';
  const activeUI=node('div',undefined,box);
  const destination=node('strong','',activeUI);destination.className='rb-origin';
  const surface=node('div',undefined,activeUI);surface.className='rb-surface';surface.tabIndex=0;
  surface.setAttribute('role','group');surface.ariaLabel='브라우저 화면. 클릭하거나 스크롤하세요.';
  const img=node('img',undefined,surface);img.alt='현재 웹페이지 화면';img.draggable=false;
  const controls=node('div',undefined,activeUI);controls.className='rb-controls';
  const notice=node('p','',activeUI);notice.setAttribute('role','status');
  const toggle=button(controls,'에이전트에 제어권 주기',()=>perform({action:'control',mode:mode==='agent'?'owner':'agent'}));
  const stop=button(controls,'브라우저 종료',()=>perform({action:'close'}));
  const approve=button(controls,'현재 화면을 확인하고 게시 승인',()=>{if(shareTicket&&paintedTicket===shareTicket)perform({action:'confirmShare',ticket:shareTicket})});
  const inputUI=node('div',undefined,activeUI);inputUI.className='rb-owner-controls';
  const textForm=node('form',undefined,inputUI);textForm.className='rb-text';
  const text=field(textForm,'웹페이지에 입력할 글','text');text.autocomplete='off';text.maxLength=4000;
  const type=node('button','글 입력',textForm);type.type='submit';
  const loginForm=node('form',undefined,inputUI);loginForm.className='rb-text';
  const secret=field(loginForm,'비밀번호 또는 인증 코드','password');secret.autocomplete='off';secret.spellcheck=false;secret.maxLength=1024;
  const enterSecret=node('button','비공개 입력',loginForm);enterSecret.type='submit';
  const keys=node('div',undefined,inputUI);keys.className='rb-keys';
  for(const key of ['Tab','Enter','Backspace','Escape'])button(keys,key,()=>perform({action:'key',key}));
  const media=node('form',undefined,inputUI);media.className='rb-media';const file=field(media,'Instagram에 올릴 파일','file');
  file.accept='image/jpeg,image/png,video/mp4';
  const upload=node('button','파일 첨부',media);upload.type='submit';
  let active=false, mode='', origin='', width=0,height=0, paintedOrigin='',shareTicket='',paintedTicket='', busy=false, disposed=false, generation=0, timer;
  const connected=()=>!disposed&&box.isConnected&&!box.hidden;
  const visible=()=>connected()&&!document.hidden&&box.getClientRects().length>0;
  const current=ticket=>connected()&&generation===ticket;
  const extractOrigin=value=>{try{const u=new URL(value);return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.origin:''}catch{return ''}};
  const ownerInput=()=>active&&mode==='owner'&&paintedOrigin&&origin===paintedOrigin;
  const isInstagram=()=>origin==='https://www.instagram.com'||origin==='https://instagram.com';
  function forget(){text.value='';secret.value='';file.value=''}
  function draw(){
    activeUI.hidden=!active;owner.textContent=active?(mode==='agent'?'에이전트 제어 중':'직접 제어 중'):'';
    destination.textContent=origin?'현재 사이트 · '+origin:'현재 사이트 확인 중';
    bar.hidden=active&&mode==='agent';open.disabled=busy;
    toggle.disabled=busy||(mode!=='agent'&&!ownerInput());toggle.textContent=mode==='agent'?'제어권 가져오기':'에이전트에 제어권 주기';stop.disabled=busy;
    approve.hidden=!shareTicket||!isInstagram();approve.disabled=busy||!paintedOrigin||paintedOrigin!==origin||paintedTicket!==shareTicket;
    inputUI.hidden=!active||mode!=='owner';media.hidden=!isInstagram();surface.setAttribute('aria-disabled',String(!ownerInput()||busy));
    for(const c of inputUI.querySelectorAll('input,button'))c.disabled=!ownerInput()||busy;
  }
  function clearFrame(){width=height=0;paintedOrigin=paintedTicket='';img.removeAttribute('src');img.hidden=true}
  function setState(state){
    const next=extractOrigin(state.origin);if(next!==origin||state.mode!==mode||!state.active){forget();clearFrame()}
    active=state.active===true;mode=state.mode==='agent'?'agent':state.mode==='owner'?'owner':'';origin=next;
    shareTicket=active&&state.pendingShare&&typeof state.shareTicket==='string'?state.shareTicket:'';
    notice.textContent=active&&typeof state.notice==='string'?state.notice:'';controller.onState?.(state);draw();
  }
  function schedule(retry){clearTimeout(timer);if((active||retry)&&visible())timer=setTimeout(refresh,retry?2500:850)}
  async function refresh(){
    if(!visible()||busy)return;const ticket=++generation;let retry=false;
    try{
      const s=await api(path,{action:'state'});if(!current(ticket))return;setState(s);
      if(active){
        const frame=await api(path,{action:'frame'});if(!current(ticket))return;
        const at=extractOrigin(frame.origin);
        if(at!==origin || (frame.mode&&frame.mode!==mode)){forget();origin=at;shareTicket='';clearFrame();if(frame.mode)mode=frame.mode;draw()}
        if(typeof frame.image!=='string'||!/^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(frame.image)||
          !Number.isInteger(frame.width)||!Number.isInteger(frame.height)||frame.width<=0||frame.height<=0)throw Error();
        // A pending decode must not receive clicks using the coordinates of the previous origin.
        const next=new Image();next.src=frame.image;await next.decode();if(!current(ticket))return;
        img.src=frame.image;img.hidden=false;width=frame.width;height=frame.height;paintedOrigin=at;paintedTicket=shareTicket;draw();
      }
    }catch{if(current(ticket)){retry=true;forget();clearFrame();draw();status.textContent='브라우저 상태를 확인할 수 없습니다.'}}
    finally{if(current(ticket))schedule(retry)}
  }
  async function perform(body){
    if(!connected()||busy)return;
    if(['click','text','key','scroll'].includes(body.action)&&!ownerInput())return;
    const ticket=++generation;busy=true;clearTimeout(timer);draw();
    try{
      if(['click','scroll','key','text'].includes(body.action))body.expectedOrigin=paintedOrigin;
      await api(path,body);if(!current(ticket))return;
      if(body.action==='open'){address.value='';status.textContent=''}
      else if(body.action==='control'){forget();status.textContent=body.mode==='agent'?'다음 채팅 메시지로 브라우저 작업을 요청하세요.':'직접 제어합니다.'}
      else if(body.action==='close'){forget();address.value='';setState({active:false});status.textContent='브라우저를 종료했습니다.'}
      else status.textContent='';
    }catch{if(current(ticket))status.textContent='요청을 처리하지 못했습니다. 현재 사이트와 제어권을 확인하세요.'}
    finally{if(current(ticket)){busy=false;draw();await refresh()}}
  }
  bar.onsubmit=e=>{e.preventDefault();const url=address.value.trim();if(extractOrigin(url).startsWith('https://'))perform({action:'open',url});else status.textContent='계정 정보가 없는 공개 HTTPS 주소를 입력하세요.'};
  textForm.onsubmit=e=>{e.preventDefault();const value=text.value;text.value='';if(value)perform({action:'text',text:value})};
  loginForm.onsubmit=e=>{e.preventDefault();const value=secret.value;secret.value='';if(value&&origin.startsWith('https://'))perform({action:'text',text:value,secret:true});else status.textContent='비공개 입력은 HTTPS에서만 사용할 수 있습니다.'};
  let touch;
  surface.onpointerdown=e=>{if(!ownerInput()||busy||e.button!==0)return;touch={x:e.clientX,y:e.clientY,id:e.pointerId,origin};if(e.isTrusted)surface.setPointerCapture?.(e.pointerId)};
  surface.onpointercancel=()=>{touch=null};
  surface.onpointerup=e=>{
    const start=touch;touch=null;if(!start||e.pointerId!==start.id||start.origin!==origin||!ownerInput())return;
    const rect=img.getBoundingClientRect();if(!rect.width||!rect.height)return;
    const move=start.y-e.clientY;
    if(Math.abs(move)>8){perform({action:'scroll',dy:Math.max(-1000,Math.min(1000,Math.round(move*height/rect.height)))});return}
    if(Math.abs(start.x-e.clientX)>8||e.clientX<rect.left||e.clientX>=rect.right||e.clientY<rect.top||e.clientY>=rect.bottom)return;
    perform({action:'click',x:Math.floor((e.clientX-rect.left)*width/rect.width),y:Math.floor((e.clientY-rect.top)*height/rect.height)});
  };
  surface.addEventListener('wheel',e=>{if(ownerInput()&&e.deltaY){e.preventDefault();if(!busy)perform({action:'scroll',dy:Math.max(-1000,Math.min(1000,Math.round(e.deltaY*(e.deltaMode===1?16:1))))})}},{passive:false});
  surface.onkeydown=e=>{if(!ownerInput()||e.metaKey||e.altKey||e.ctrlKey||e.isComposing)return;
    if(['Enter','Backspace','Escape','ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();e.stopPropagation();perform({action:'key',key:e.key})}};
  media.onsubmit=async e=>{
    e.preventDefault();const chosen=file.files[0];file.value='';if(!chosen||!ownerInput()||busy||!isInstagram())return;
    if(!['image/jpeg','image/png','video/mp4'].includes(chosen.type)||chosen.size<=0||chosen.size>30*1024*1024){status.textContent='30 MiB 이하의 JPEG, PNG 또는 MP4를 선택하세요.';return}
    const ticket=++generation;busy=true;clearTimeout(timer);draw();
    try{const res=await fetch(path+'/media',{method:'POST',credentials:'same-origin',headers:{'Content-Type':chosen.type,'X-Browser-Origin':paintedOrigin},body:chosen});if(!res.ok)throw Error();
      if(current(ticket))status.textContent='파일을 첨부했습니다. 게시 전 화면에서 내용을 확인하세요.'}
    catch{if(current(ticket))status.textContent='파일을 첨부하지 못했습니다. Instagram 작성 화면을 확인하세요.'}
    finally{if(current(ticket)){busy=false;draw();await refresh()}}
  };
  function hide(){++generation;busy=false;clearTimeout(timer);forget();address.value='';clearFrame();status.textContent='';box.hidden=true;touch=null}
  function visibility(){if(document.hidden){++generation;busy=false;clearTimeout(timer);forget();clearFrame();draw()}else if(connected())refresh()}
  document.addEventListener('visibilitychange',visibility);
  hideButton.onclick=()=>{hide();controller.onHide?.()};activeUI.hidden=true;
  const controller={show(){if(disposed)return;box.hidden=false;draw();refresh()},hide,dispose(){hide();disposed=true;document.removeEventListener('visibilitychange',visibility);box.remove()}};
  return controller;
};

// Check for a chat-opened browser alongside the conversation's existing snapshots.
// Dismissal belongs to one browser instance in this tab, including after a route change.
window.roomBrowserLauncher = function roomBrowserLauncher(slot, button, kind) {
  let room='', panel, instance='', pending, disposed=false, generation=0, stateKnown=false, suppressUnknown=false;
  const expanded=()=>button.getAttribute('aria-expanded')==='true';
  const visible=()=>!disposed&&slot.isConnected&&!document.hidden&&button.getClientRects().length>0;
  const key=()=>'gongbang-browser-hidden/'+kind+'/'+room;
  function dismissed(){try{return sessionStorage.getItem(key())}catch{return null}}
  function remember(id){try{if(id)sessionStorage.setItem(key(),id);else sessionStorage.removeItem(key())}catch{}}
  function select(id){
    if(room===id)return;
    generation++;pending=null;panel?.dispose();panel=null;instance='';stateKnown=false;suppressUnknown=false;
    button.setAttribute('aria-expanded','false');room=id||'';
  }
  function hide(byOwner=false) {
    generation++;pending=null;
    if(byOwner){
      if(instance)remember(instance);
      else if(!stateKnown)suppressUnknown=true;
    }
    panel?.hide();button.setAttribute('aria-expanded','false');
  }
  function show(id){
    select(id);
    if(!room||!visible())return;
    if(!panel){
      panel=window.roomBrowser(slot,kind,room);
      panel.onState=state=>{stateKnown=true;instance=state.active ? state.instanceId||'' : ''};
      panel.onHide=()=>{hide(true);button.focus()};
    }
    button.setAttribute('aria-expanded','true');panel.show();
  }
  async function check(id){
    if(!id||!visible())return;
    select(id);
    if(expanded()&&instance)return;
    if(pending){pending.again=true;return}
    const read={again:false}, stamp=generation;pending=read;
    try{
      const state=await api('/api/browser/'+kind+'/'+encodeURIComponent(room),{action:'state'});
      if(stamp!==generation||!visible())return;
      stateKnown=true;
      const current=state.active&&typeof state.instanceId==='string'?state.instanceId:'';
      if(suppressUnknown){suppressUnknown=false;if(current)remember(current)}
      if(!state.active){instance='';remember('');return}
      instance=current;
      if(expanded() || (state.openedBy==='chat'&&current&&current!==dismissed()))show(room);
    }catch{} // Automatic discovery is optional; the explicit button reports connection errors.
    finally{
      if(pending===read){
        pending=null;
        if(read.again&&stamp===generation)check(id);
      }
    }
  }
  button.setAttribute('aria-expanded','false');
  return {select,show,check,hide,expanded,dispose(){disposed=true;select('')}};
};
