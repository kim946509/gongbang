'use strict';

const {spawn} = require('node:child_process');
const {createHash, randomBytes, timingSafeEqual} = require('node:crypto');
const dns = require('node:dns').promises;
const fs = require('node:fs/promises');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');

const WIDTH = 1000, HEIGHT = 720;
async function browserExecutable(){
  if(process.env.GONGBANG_CHROME_BIN)return process.env.GONGBANG_CHROME_BIN;
  for(const binary of ['/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']){
    try{await fs.access(binary,fs.constants.X_OK);return binary}catch{}
  }
  throw new Notice('Mac에 Chromium 또는 Chrome을 설치하거나 GONGBANG_CHROME_BIN을 지정하세요.');
}
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
class Notice extends Error {}
const denied = () => new Notice('허용된 공개 HTTPS 주소를 사용하세요.');
const reserved = new net.BlockList();
for (const [ip, prefix] of [
  ['0.0.0.0',8], ['10.0.0.0',8], ['100.64.0.0',10], ['127.0.0.0',8], ['169.254.0.0',16],
  ['172.16.0.0',12], ['192.0.0.0',24], ['192.0.2.0',24], ['192.88.99.0',24], ['192.168.0.0',16],
  ['198.18.0.0',15], ['198.51.100.0',24], ['203.0.113.0',24], ['224.0.0.0',4], ['240.0.0.0',4]
]) reserved.addSubnet(ip,prefix,'ipv4');
for (const [ip,prefix] of [['2001::',23],['2001:db8::',32],['2002::',16],['3fff::',20]]) reserved.addSubnet(ip,prefix,'ipv6');

function publicIP(ip) {
  const family=net.isIP(ip);
  if(!family)return false;
  const kind=family===4?'ipv4':'ipv6';
  for(const nic of Object.values(os.networkInterfaces()).flat()){
    if(!nic?.cidr || net.isIP(nic.address)!==family)continue;
    const attached=new net.BlockList();
    attached.addSubnet(nic.address.split('%')[0],Number(nic.cidr.split('/')[1]),kind);
    if(attached.check(ip,kind))return false;
  }
  if (family===4) return !reserved.check(ip,'ipv4');
  return family===6 && /^[23]/i.test(ip) && !ip.includes('%') && !reserved.check(ip,'ipv6');
}
function hostName(value) {
  const host=value.replace(/^\[|\]$/g,'').replace(/\.$/,'').toLowerCase();
  if (net.isIP(host)) {
    if (!publicIP(host)) throw denied();
  } else if (!host.includes('.') || host.length>253 || !host.split('.').every(p=>/^[a-z\d](?:[a-z\d-]{0,61}[a-z\d])?$/i.test(p)) ||
             /(?:^|\.)(?:local|localhost|internal|home|lan|onion|test|invalid|arpa)$/.test(host)) throw denied();
  return host;
}
function webURL(raw) {
  if (typeof raw!=='string' || raw.length>4096 || /[\x00-\x20\\]/.test(raw)) throw denied();
  let url;
  try { url=new URL(raw); } catch { throw denied(); }
  if (url.protocol!=='https:' || url.username || url.password || url.port) throw denied();
  hostName(url.hostname);
  return url;
}
async function resolvePublic(host,lookup=dns.lookup) {
  host=hostName(host);
  const answers=net.isIP(host)?[{address:host}]:await lookup(host,{all:true,verbatim:true});
  if (!answers.length || answers.some(a=>!publicIP(a.address))) throw denied();
  return answers.find(a=>net.isIP(a.address)===4)?.address || answers[0].address;
}
async function connectProxy() {
  const user='gb', pass=randomBytes(24).toString('hex');
  const expected=Buffer.from('Basic '+Buffer.from(user+':'+pass).toString('base64'));
  const server=http.createServer((req,res)=>{res.writeHead(403,{'Connection':'close'});res.end();});
  server.headersTimeout=5000;
  const sockets=new Set();
  server.on('connection',s=>{
    if (sockets.size>=128) return s.destroy();
    sockets.add(s);s.on('error',()=>{});s.once('close',()=>sockets.delete(s));
  });
  server.on('connect',async (req,client,head)=>{
    let upstream;
    try {
      const auth=Buffer.from(req.headers['proxy-authorization']||'');
      if (auth.length!==expected.length || !timingSafeEqual(auth,expected)) {
        client.end('HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm="Gongbang"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n');
        return;
      }
      if (!/^(?:[a-zA-Z\d.-]+|\[[a-fA-F\d:]+\]):443$/.test(req.url)) throw denied();
      const host=webURL('https://'+req.url).hostname;
      const ip=await resolvePublic(host);
      if (client.destroyed || !server.listening) return client.destroy();
      upstream=net.createConnection({host:ip,port:443});
      upstream.setTimeout(15000,()=>upstream.destroy());
      upstream.on('error',()=>client.destroy());
      upstream.on('close',()=>client.destroy());
      client.on('close',()=>upstream.destroy());
      upstream.once('connect',()=>{
        upstream.setTimeout(0);
        client.write('HTTP/1.1 200 Connection Established\r\n\r\n');
        if (head.length) upstream.write(head);
        client.pipe(upstream);upstream.pipe(client);
      });
    } catch { upstream?.destroy();client.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n'); }
  });
  await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
  return {port:server.address().port,user,pass,close(){
    server.close();
    for(const s of sockets)s.destroy();
  }};
}
class Pipe {
  constructor(proc) {
    this.proc=proc;this.serial=0;this.pending=new Map();this.onEvent=()=>{};let buffer=Buffer.alloc(0);
    const fail=()=>{
      for(const {reject,timer} of this.pending.values()){clearTimeout(timer);reject(new Notice('브라우저가 닫혔습니다.'));}
      this.pending.clear();
    };
    proc.once('exit',fail);proc.once('error',fail);
    proc.stdio[3].on('error',fail);
    proc.stdio[4].on('data',data=>{
      buffer=Buffer.concat([buffer,data]);let i;
      if(buffer.length>24*1024*1024){proc.kill('SIGKILL');return;}
      while((i=buffer.indexOf(0))>=0) {
        let obj;try{obj=JSON.parse(buffer.subarray(0,i));}catch{proc.kill('SIGKILL');return;}
        buffer=buffer.subarray(i+1);
        if(obj.id) {
          const rec=this.pending.get(obj.id);
          if(!rec)continue;
          this.pending.delete(obj.id);clearTimeout(rec.timer);
          if(obj.error)rec.reject(new Notice('브라우저 명령을 완료하지 못했습니다.'));
          else rec.resolve(obj.result);
        } else this.onEvent(obj);
      }
    });
  }
  call(method,params={},sessionId) {
    if(this.proc.exitCode!==null || this.proc.signalCode || !this.proc.stdio[3].writable)
      return Promise.reject(new Notice('브라우저가 닫혔습니다.'));
    const id=++this.serial;
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>{this.pending.delete(id);reject(new Notice('브라우저 응답 시간이 초과되었습니다.'));},14000);
      this.pending.set(id,{resolve,reject,timer});
      this.proc.stdio[3].write(JSON.stringify({id,method,params,sessionId})+'\0');
    });
  }
}
function chromeFlags(home,port) {
  return ['--headless=new','--remote-debugging-pipe','--user-data-dir='+home,'--no-first-run','--no-default-browser-check',
    '--disable-extensions','--disable-sync','--disable-background-networking','--disable-component-update','--disable-quic',
    '--disable-default-apps','--disable-breakpad','--disable-crash-reporter',
    '--disable-notifications','--no-pings','--disable-gpu','--use-mock-keychain','--password-store=basic',
    '--force-webrtc-ip-handling-policy=disable_non_proxied_udp','--disable-features=WebTransport,MediaRouter,OptimizationHints,Translate,WebUSB,WebBluetooth,WebSerial,WebHID,FileSystemAccessAPI',
    '--proxy-server=http://127.0.0.1:'+port,'--proxy-bypass-list=<-loopback>',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--disable-dev-shm-usage','about:blank'];
}
const sensitivePath=/(?:^|[\s/_.?#&=-])(?:log[-_]?in|sign[-_]?in|sign[-_]?up|register|login|auth|oauth|account(?:s)?|checkout|payment|pay|cart|captcha|challenge|verify|password|billing|banking|direct|messages?|inbox|settings|compose|create|upload|publish|logout|delete|remove|confirm|subscribe|purchase|token)(?:$|[\s/_.?#&=-])/i;
function observe(readPublic) {
  const visible=n=>n.getClientRects().length>0 && getComputedStyle(n).visibility!=='hidden';
  const privateInput=[...document.querySelectorAll('input,iframe')].some(n=>visible(n) &&
    (['password','email','tel','file'].includes(n.type) || /password|one-time-code|cc-|username|captcha|recaptcha|payment/i.test(
      [n.name,n.autocomplete,n.getAttribute('src'),n.getAttribute('title')].join(' '))));
  const clean=s=>s.replace(/[\x00-\x1f\x7f]/g,' ').replace(/\s+/g,' ').trim();
  const root=document.querySelector('main,article') || document.body;
  const passages=[];
  if(readPublic && !privateInput && root){
    for(const n of Array.from(root.querySelectorAll('p,h1,h2,h3')).slice(0,60)){
      if(!visible(n) || n.closest('form,dialog,[role=dialog],[contenteditable],[aria-hidden=true],nav,footer,header') ||
        n.querySelector('input,textarea,[contenteditable]'))continue;
      const line=clean(n.innerText);
      if(line && line.length<=700)passages.push(line);
      if(passages.length>=16)break;
    }
  }
  return {passages,url:location.href,title:clean(document.title).slice(0,100),privateInput,anchors:[...document.querySelectorAll('a[href]')].slice(0,400)
    .filter(n=>visible(n) && !n.hasAttribute('download') && (!n.target || n.target==='_self'))
    .map(n=>({label:clean(n.innerText).slice(0,100),href:n.href})).filter(a=>a.label).slice(0,80)};
}
const keys={
  Enter:['Enter',13,'\r'],Tab:['Tab',9],Escape:['Escape',27],Backspace:['Backspace',8],Delete:['Delete',46],
  ArrowLeft:['ArrowLeft',37],ArrowUp:['ArrowUp',38],ArrowRight:['ArrowRight',39],ArrowDown:['ArrowDown',40],
  Home:['Home',36],End:['End',35],PageUp:['PageUp',33],PageDown:['PageDown',34],Space:[' ',32,' ']
};
const instagram=origin=>['https://www.instagram.com','https://instagram.com'].includes(origin);
function privateLabel(text) {
  return /(?:[\w.+-]+@[\w.-]+\.[a-z]{2,}|\+?\d[\d() .-]{7,}\d|\b(?:gh[pousr]_|sk-|eyJ)[\w.-]{10,}|@[\w.]{2,}|로그인|로그아웃|결제|인증|구독|삭제|구매|게시하기|보내기)/i.test(text);
}
function composeDOM(mode, value, expected) {
  if (!['https://www.instagram.com','https://instagram.com'].includes(location.origin)) return {};
  const visible=n=>{
    if(!n || n.closest('[hidden],[aria-hidden=true]') || getComputedStyle(n).visibility==='hidden' || Number(getComputedStyle(n).opacity)===0)return false;
    const r=n.getBoundingClientRect();
    return r.width>0 && r.height>0 && r.bottom>0 && r.right>0 && r.top<innerHeight && r.left<innerWidth;
  };
  const dialogs=[...document.querySelectorAll('[role=dialog],dialog[open]')].filter(visible);
  if(dialogs.length!==1)return {};
  const dialog=dialogs[0];
  const label=n=>(n.getAttribute('aria-label') || n.innerText || '').trim();
  const titles=[...dialog.querySelectorAll('h1,h2,h3,[role=heading]')].filter(visible).map(label);
  const story=titles.some(t=>/^(create (?:a |new )?story|new story|새 스토리 만들기|스토리 만들기|새 스토리)$/i.test(t));
  const post=titles.some(t=>/^(create new post|new post|edit|crop|새 게시물 만들기|새 게시물|편집|자르기)$/i.test(t));
  if(story===post || titles.some(t=>/로그인|로그아웃|login|password|결제|verify|메시지|받는 사람|수신인|send to|recipients?/i.test(t)) ||
     [...dialog.querySelectorAll('input[type=password],input[autocomplete=one-time-code]')].some(visible))return {};
  const one=list=>list.length===1?list[0]:null;
  const actions=[...dialog.querySelectorAll('button,[role=button]')].filter(n=>visible(n)&&!n.disabled&&n.getAttribute('aria-disabled')!=='true');
  const next=one(actions.filter(n=>/^(next|다음)$/i.test(label(n))));
  if(story && (actions.some(n=>/close friends|send to|recipient|친한 친구|받는 사람|수신인|메시지 보내/i.test(label(n))) ||
       [...dialog.querySelectorAll('[role=listbox],[role=option],input[type=search]')].some(visible)))return {};
  const finalLabel=story?/^(?:share to (?:your|my) story|your story|내 스토리에 공유|내 스토리)$/i:/^(share|공유|공유하기|게시|게시하기)$/i;
  const share=one(actions.filter(n=>finalLabel.test(label(n))));
  const caption=one([...dialog.querySelectorAll('textarea,[contenteditable=true][role=textbox]')].filter(n=>
    visible(n) && !n.disabled && /caption|문구|캡션|story text|스토리 텍스트/i.test([n.getAttribute('aria-label'),n.getAttribute('placeholder'),n.dataset.placeholder].join(' '))));
  const previews=[...dialog.querySelectorAll('img,video')].filter(n=>{
    const r=n.getBoundingClientRect();
    return visible(n)&&r.width>=96&&r.height>=96&&((n.currentSrc||n.src||n.poster||'').length>0);
  }).map(n=>[n.currentSrc||n.src||'',n.poster||'',n.naturalWidth||n.videoWidth||0,n.naturalHeight||n.videoHeight||0]);
  const accounts=[...dialog.querySelectorAll('a[href]')].filter(visible).map(n=>{
    const url=new URL(n.href,location.href), name=(n.innerText||'').trim().replace(/^@/,'');
    return url.origin===location.origin && /^[a-z\d._]{1,30}$/i.test(name) &&
      url.pathname.replace(/^\/|\/$/g,'').toLowerCase()===name.toLowerCase()?name:'';
  }).filter(Boolean);
  for(const avatar of dialog.querySelectorAll('img[alt]')){
    if(!visible(avatar))continue;
    const match=/^([a-z\d._]{1,30})(?:['’]s profile picture|님의 프로필 사진)$/i.exec(avatar.alt.trim());
    if(match && avatar.parentElement?.parentElement?.innerText?.split(/\s+/).includes(match[1]))accounts.push(match[1]);
  }
  const account=[...new Set(accounts)];
  const content=caption?('value' in caption?caption.value:caption.innerText):'';
  if((dialog.innerText||'').length>24000)return {};
  const options=[...dialog.querySelectorAll('input[type=checkbox],input[type=radio],select,[aria-checked],[aria-pressed]')]
    .filter(visible).map(n=>[label(n),n.checked,n.value,n.getAttribute('aria-checked'),n.getAttribute('aria-pressed')]);
  const signature=JSON.stringify([performance.timeOrigin,location.href,titles,account,previews,content,dialog.innerText,options,!!next,!!share]);
  const state={available:true,kind:story?'story':'post',mediaPresent:previews.length>0,canNext:!!next&&previews.length>0,
    canCaption:!!caption&&previews.length>0,canShare:!!share&&(story||!!caption)&&previews.length>0&&account.length===1,signature};
  if(mode==='inspect')return state;
  if(signature!==expected)return {};
  if(mode==='caption' && state.canCaption){
    caption.focus();
    if('value' in caption){
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(caption,value);
      caption.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:value}));
    }else{
      const range=document.createRange();range.selectNodeContents(caption);
      const selection=document.getSelection();selection.removeAllRanges();selection.addRange(range);
      if(!document.execCommand('insertText',false,value))return {};
    }
  }else if(mode==='next' && state.canNext)next.click();
  else if(mode==='share' && state.canShare)share.click();
  else return {};
  return {done:true};
}
function typeInDocument(expected,text){
  if(location.origin!==expected || !document.hasFocus())return false;
  const n=document.activeElement;
  if(!n || (!n.isContentEditable && !['INPUT','TEXTAREA'].includes(n.tagName)) || n.disabled || n.readOnly)return false;
  return {inserted:document.execCommand('insertText',false,text),sensitive:['password','email','tel'].includes(n.type) || /password|username|one-time-code|cc-/i.test([n.name,n.autocomplete].join(' '))};
}
class RoomBrowser {
  constructor(){this.privateSites=new Set();this.links=new Map();this.main='';this.origin='';this.guard='';this.generation=0;this.closed=false;}
  async start(){
    this.home=await fs.mkdtemp(path.join(await fs.realpath(os.tmpdir()),'gb-browser-'));
    await fs.chmod(this.home,0o700);
    this.proxy=await connectProxy();
    this.chrome=spawn(await browserExecutable(),chromeFlags(path.join(this.home,'profile'),this.proxy.port),{
      stdio:['ignore','ignore','ignore','pipe','pipe'],env:{HOME:this.home,TMPDIR:this.home,PATH:'/usr/bin:/bin',LANG:'en_US.UTF-8'},
      cwd:this.home,detached:true});
    this.cdp=new Pipe(this.chrome);
    this.cdp.onEvent=event=>this.event(event);
    const {browserContextId}=await this.cdp.call('Target.createBrowserContext',{disposeOnDetach:true});
    this.context=browserContextId;
    // No browser permission prompts can grant access to Mac devices, location or clipboard.
    await this.cdp.call('Browser.grantPermissions',{permissions:[],browserContextId});
    await this.cdp.call('Browser.setDownloadBehavior',{behavior:'deny',browserContextId});
    const {targetId}=await this.cdp.call('Target.createTarget',{url:'about:blank',browserContextId});
    this.target=targetId;
    const {sessionId}=await this.cdp.call('Target.attachToTarget',{targetId,flatten:true});this.sid=sessionId;
    await this.cdp.call('Target.setDiscoverTargets',{discover:true});
    await this.page('Page.enable');await this.page('Runtime.enable');
    await this.page('Page.setInterceptFileChooserDialog',{enabled:true});
    await this.page('Emulation.setDeviceMetricsOverride',{width:WIDTH,height:HEIGHT,deviceScaleFactor:1,mobile:false});
    await this.page('Network.enable');
    await this.page('Network.setBypassServiceWorker',{bypass:true});
    await this.page('Fetch.enable',{handleAuthRequests:true,patterns:[{urlPattern:'*',requestStage:'Request'}]});
  }
  page(method,params={}){return this.cdp.call(method,params,this.sid);}
  invalidate(){this.links.clear();this.confirmation=null;this.generation++;}
  event({method,params:p,sessionId}){
    if(method==='Target.targetCreated' && p.targetInfo.browserContextId===this.context && p.targetInfo.type==='page' && p.targetInfo.targetId!==this.target){
      this.cdp.call('Target.closeTarget',{targetId:p.targetInfo.targetId}).catch(()=>{});return;
    }
    if(sessionId!==this.sid)return;
    const send=(m,args)=>this.page(m,args).catch(()=>{});
    if(method==='Fetch.authRequired'){
      const challenge=p.authChallenge;
      const proxy=challenge.source==='Proxy' && challenge.origin==='http://127.0.0.1:'+this.proxy.port;
      send('Fetch.continueWithAuth',{requestId:p.requestId,authChallengeResponse:proxy?
        {response:'ProvideCredentials',username:this.proxy.user,password:this.proxy.pass}:{response:'CancelAuth'}});
    }else if(method==='Fetch.requestPaused'){
      try{
        const u=webURL(p.request.url);
        if(this.guard && p.resourceType==='Document' && p.frameId===this.main && u.origin!==this.guard)throw denied();
        send('Fetch.continueRequest',{requestId:p.requestId});
      }catch{send('Fetch.failRequest',{requestId:p.requestId,errorReason:'BlockedByClient'});}
    }else if(method==='Page.frameNavigated' && !p.frame.parentId) {
      this.main=p.frame.id;this.invalidate();
      this.mediaNonce=null;this.chooser=null;
      try{const url=webURL(p.frame.url);this.origin=url.origin;if(sensitivePath.test(url.pathname))this.privateSites.add(url.origin);}catch{this.origin='';}
    }else if(method==='Page.fileChooserOpened' && p.frameId===this.main){
      this.chooser=p.backendNodeId;
    }else if(method==='Page.navigatedWithinDocument' && p.frameId===this.main){this.invalidate();}
    else if(method==='Page.javascriptDialogOpening')send('Page.handleJavaScriptDialog',{accept:false});
  }
  async current(){
    const {frameTree}=await this.page('Page.getFrameTree');
    this.main=frameTree.frame.id;
    const url=webURL(frameTree.frame.url);
    return url;
  }
  async navigate(url,guard=''){
    this.invalidate();this.guard=guard;
    await resolvePublic(url.hostname);
    const result=await this.page('Page.navigate',{url:url.href});
    if(result.errorText || result.isDownload) throw new Notice('공개 HTTPS 페이지를 열지 못했습니다.');
    return {origin:(await this.current()).origin};
  }
  async evalTrusted(expression){
    // Run only constant code in an isolated world, separate from site overrides of DOM APIs.
    const {executionContextId}=await this.page('Page.createIsolatedWorld',{frameId:this.main,worldName:'gongbang-reader'});
    const out=await this.page('Runtime.evaluate',{expression,contextId:executionContextId,returnByValue:true});
    if(out.exceptionDetails)throw new Notice('이 페이지를 확인할 수 없습니다.');
    return out.result.value;
  }
  async inspection(){
    const current=await this.current();
    if(this.privateSites.has(current.origin) || sensitivePath.test(current.pathname+current.search+current.hash) || current.search || privateLabel(current.pathname))
      return {sensitive:true};
    const obs=await this.evalTrusted('('+observe.toString()+')('+Boolean(this.publicReading)+')');
    if(obs.privateInput)this.privateSites.add(current.origin);
    if(obs.url!==current.href || obs.privateInput || privateLabel(obs.title) || sensitivePath.test(obs.title))return {sensitive:true};
    return {current,obs};
  }
  async list(){
    this.invalidate();const version=this.generation;
    const {current,obs,sensitive}=await this.inspection();
    if(sensitive || version!==this.generation)return {sensitive:true,title:'',links:[]};
    const links=[];
    for(const a of obs.anchors){
      let u;try{u=webURL(a.href);}catch{continue;}
      if(u.origin!==current.origin || u.search || u.hash || u.href===current.href || privateLabel(a.label) ||
         privateLabel(u.pathname) || sensitivePath.test(u.pathname+' '+a.label))continue;
      const id=randomBytes(12).toString('hex');
      this.links.set(id,{href:u.href,label:a.label,page:current.href});links.push({id,label:a.label});
      if(links.length>=24)break;
    }
    const info={sensitive:false,title:obs.title,links};
    if(this.publicReading)info.passages=obs.passages.filter(line=>!privateLabel(line));
    return info;
  }
  async follow(id){
    const target=this.links.get(id);this.invalidate();
    if(!target)throw new Notice('링크가 변경되었습니다. 다시 확인하세요.');
    const {sensitive,current,obs}=await this.inspection();
    if(sensitive || target.page!==current.href || !obs.anchors.some(a=>a.href===target.href && a.label===target.label))
      throw new Notice('링크를 다시 확인하세요.');
    return this.navigate(webURL(target.href),current.origin);
  }
  async media(mediaPath){
    if(!instagram((await this.current()).origin))throw new Notice('Instagram 게시물 작성 화면에서 파일을 선택하세요.');
    const dir=process.env.GONGBANG_BROWSER_MEDIA_DIR;
    if(!dir || typeof mediaPath!=='string' || !path.isAbsolute(dir) || await fs.realpath(dir)!==dir ||
       path.dirname(mediaPath)!==dir || !/^[\w-]{1,110}\.(?:jpg|jpeg|png|webp|mp4|mov)$/i.test(path.basename(mediaPath)))throw denied();
    const folder=await fs.lstat(dir), file=await fs.lstat(mediaPath);
    if(!folder.isDirectory() || folder.uid!==process.getuid() || (folder.mode&0o077) || !file.isFile() ||
       file.uid!==process.getuid() || file.nlink!==1 || (file.mode&0o077) || file.size===0 || file.size>100*1024*1024)throw denied();
    const fd=await fs.open(mediaPath,require('node:fs').constants.O_RDONLY | require('node:fs').constants.O_NOFOLLOW);
    try{
      const opened=await fd.stat(), header=Buffer.alloc(24);
      if(opened.ino!==file.ino || opened.dev!==file.dev || opened.nlink!==1 || opened.size!==file.size)throw denied();
      const {bytesRead}=await fd.read(header,0,header.length,0);
      const ext=path.extname(mediaPath).toLowerCase();
      const valid=ext==='.png'?header.subarray(0,8).equals(Buffer.from('89504e470d0a1a0a','hex')):
        ['.jpeg','.jpg'].includes(ext)?header.subarray(0,3).equals(Buffer.from('ffd8ff','hex')):
        ext==='.webp'?header.toString('ascii',0,4)==='RIFF' && header.toString('ascii',8,12)==='WEBP':
        bytesRead>=12 && header.toString('ascii',4,8)==='ftyp';
      if(!valid)throw new Notice('선택한 파일의 미디어 형식을 확인하세요.');
    }finally{await fd.close();}
    if(!(await this.composer({op:'composeState'})).available)throw new Notice('Instagram 게시물 또는 스토리 작성창을 여세요.');
    const {root}=await this.page('DOM.getDocument');
    const {nodeIds}=await this.page('DOM.querySelectorAll',{nodeId:root.nodeId,selector:'[role=dialog] input[type=file]:not([disabled]),dialog[open] input[type=file]:not([disabled])'});
    const input=this.chooser?{backendNodeId:this.chooser}:nodeIds.length===1?{nodeId:nodeIds[0]}:null;
    if(!input || !instagram((await this.current()).origin))throw new Notice('파일 선택 항목을 찾지 못했습니다.');
    this.chooser=null;
    await this.page('DOM.setFileInputFiles',{...input,files:[mediaPath]});
    this.mediaNonce=randomBytes(24).toString('hex');
    return {};
  }
  async composer(req){
    const url=await this.current();
    const unavailable={origin:url.origin,available:false,mediaPresent:false,canNext:false,canCaption:false,canShare:false};
    const inspect=req.op==='composeState';
    if(!instagram(url.origin) || sensitivePath.test(url.pathname) && !/^\/create(?:\/|$)/.test(url.pathname)){
      if(inspect)return unavailable;
      throw new Notice('Instagram 게시물 작성 화면을 확인하세요.');
    }
    const evaluate=(mode,value='',expected='')=>this.evalTrusted('('+composeDOM.toString()+')('+[mode,value,expected].map(v=>JSON.stringify(v)).join(',')+')');
    const data=await evaluate('inspect');
    if(!data.available){
      if(inspect)return unavailable;
      throw new Notice('활성 게시물 작성창을 확인하세요.');
    }
    const digest=createHash('sha256').update(JSON.stringify([this.mediaNonce,this.generation,data.signature])).digest('hex');
    const state={...unavailable,available:true,kind:data.kind,mediaPresent:!!data.mediaPresent,canNext:!!data.canNext,
      canCaption:!!data.canCaption,canShare:!!this.mediaNonce&&!!data.canShare};
    if(inspect){
      if(state.canShare){
        if(this.confirmation?.digest!==digest)this.confirmation={digest,token:randomBytes(24).toString('hex')};
        state.composeToken=this.confirmation.token;
      }else this.confirmation=null;
      return state;
    }
    if(req.op==='share' && (!state.canShare || !this.confirmation || this.confirmation.digest!==digest ||
       req.composeToken!==this.confirmation.token))throw new Notice('게시물 미리보기가 변경되었습니다. 다시 확인하세요.');
    if(req.op==='caption' && (typeof req.text!=='string'||req.text.length>2200))throw denied();
    this.invalidate();
    const action=await evaluate(req.op,req.op==='caption'?req.text:'',data.signature);
    if(!action.done)throw new Notice('게시물 작성 화면이 변경되었습니다.');
    if(req.op==='share')this.mediaNonce=null;
    return {origin:url.origin};
  }
  async op(req){
    if(req.op==='open'){
      const target=webURL(req.url);
      this.publicReading=!this.cdp && req.publicReading===true && !target.search && !target.hash && !privateLabel(target.pathname);
      if(!this.cdp)await this.start();
      return this.navigate(target);
    }
    if(!this.cdp)throw new Notice('먼저 공개 HTTPS 주소를 여세요.');
    if(req.op==='links')return this.list();
    if(req.op==='follow')return this.follow(req.linkId);
    if(req.op==='frame'){
      const url=await this.current(), version=this.generation;
      const {data}=await this.page('Page.captureScreenshot',{format:'jpeg',quality:72,captureBeyondViewport:false});
      if(data.length>4*1024*1024 || version!==this.generation || (await this.current()).origin!==url.origin)
        throw new Notice('화면을 다시 불러오세요.');
      return {image:'data:image/jpeg;base64,'+data,width:WIDTH,height:HEIGHT,origin:url.origin};
    }
    if(req.expectedOrigin!==undefined && (typeof req.expectedOrigin!=='string' || req.expectedOrigin!==(await this.current()).origin))
      throw new Notice('접속 사이트가 변경되었습니다. 현재 화면을 확인하세요.');
    this.publicReading=false;
    if(['composeState','caption','next','share'].includes(req.op))return this.composer(req);
    this.invalidate();this.guard='';
    if(req.op==='chooseMedia')return this.media(req.path);
    if(req.op==='click'){
      if(!Number.isFinite(req.x)||!Number.isFinite(req.y)||req.x<0||req.x>=WIDTH||req.y<0||req.y>=HEIGHT)throw denied();
      for(const type of ['mousePressed','mouseReleased'])await this.page('Input.dispatchMouseEvent',{type,x:req.x,y:req.y,button:'left',clickCount:1});
    }else if(req.op==='text'){
      if(typeof req.text!=='string' || req.text.length>4096)throw denied();
      const expected=req.expectedOrigin || (await this.current()).origin;
      const result=await this.evalTrusted('('+typeInDocument.toString()+')('+JSON.stringify(expected)+','+JSON.stringify(req.text)+')');
      if(result?.sensitive)this.privateSites.add(expected);
      if(!result?.inserted)
        throw new Notice('현재 사이트의 입력란을 다시 선택하세요.');
    }else if(req.op==='key'){
      if(!Object.hasOwn(keys,req.key))throw new Notice('지원되는 키를 선택하세요.');
      const [key,code,text]=keys[req.key];
      await this.page('Input.dispatchKeyEvent',{type:'keyDown',key,windowsVirtualKeyCode:code,text});
      await this.page('Input.dispatchKeyEvent',{type:'keyUp',key,windowsVirtualKeyCode:code});
    }else if(req.op==='scroll'){
      if(!Number.isFinite(req.dy) || Math.abs(req.dy)>4000)throw denied();
      await this.page('Input.dispatchMouseEvent',{type:'mouseWheel',x:WIDTH/2,y:HEIGHT/2,deltaX:0,deltaY:req.dy});
    }else throw new Notice('지원되는 브라우저 작업을 선택하세요.');
    return {};
  }
  async close(){
    if(this.closed)return;this.closed=true;this.proxy?.close();
    if(this.chrome){
      const exited=new Promise(r=>{if(this.chrome.exitCode!==null||this.chrome.signalCode)r();else this.chrome.once('exit',r);});
      if(this.chrome.pid){
        this.cdp?.call('Browser.close').catch(()=>{});
        await Promise.race([exited,wait(600)]);
        try{process.kill(-this.chrome.pid,'SIGKILL');}catch{}
        await Promise.race([exited,wait(600)]);
      }
    }
    if(this.home)await fs.rm(this.home,{recursive:true,force:true,maxRetries:4,retryDelay:80});
  }
}
async function main(){
  const browser=new RoomBrowser();
  const reader=readline.createInterface({input:process.stdin,crlfDelay:Infinity,terminal:false});
  let exiting=false;
  const end=async()=>{if(exiting)return;exiting=true;await browser.close();process.exit(0);};
  for(const event of ['SIGTERM','SIGHUP','SIGINT'])process.once(event,end);
  try{
    for await(const line of reader){
      let req;
      try{
        if(line.length>16000)throw denied();
        req=JSON.parse(line);
        if(!req || (typeof req.id!=='string' && typeof req.id!=='number') || String(req.id).length>120)throw denied();
        if(req.op==='close'){
          await browser.close();process.stdout.write(JSON.stringify({id:req.id,ok:true,result:{}})+'\n');break;
        }
        const result=await browser.op(req);process.stdout.write(JSON.stringify({id:req.id,ok:true,result})+'\n');
      }catch(e){process.stdout.write(JSON.stringify({id:req?.id??null,ok:false,error:e instanceof Notice?e.message:'브라우저 작업을 완료하지 못했습니다.'})+'\n');}
    }
  }finally{await browser.close();}
}
module.exports={RoomBrowser,publicIP,webURL,resolvePublic,connectProxy,chromeFlags};
if(require.main===module)main().catch(()=>{process.exitCode=1;});
