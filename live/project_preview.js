// Assemble local text assets before displaying them in an opaque-origin frame.
window.renderProjectPreview = async function renderProjectPreview(base, area, {opened=new Map(), preferred}={}) {
  const files = [...new Set([...(await api(base+'files')),...opened.keys()])];
  if (!area.isConnected) return;
  const pages = files.filter(file=>/\.html?$/i.test(file));
  if (!pages.length) { el('p','미리 볼 HTML 파일을 추가하세요.',area); return; }
  const toolbar = el('div',undefined,area);
  toolbar.className='ops-toolbar';
  const selection = el('select',undefined,toolbar);
  selection.ariaLabel='미리보기 HTML 파일';
  for(const page of pages)selection.add(new Option(page,page));
  const firstPage=pages.includes(preferred)?preferred:pages.find(name=>name==='index.html');
  if (firstPage)selection.value=firstPage;
  const stage=el('div',undefined,area);
  stage.className='preview-stage';
  const holder=el('div',undefined,stage);
  const frame=el('iframe',undefined,holder);
  frame.title='프로젝트 미리보기';
  frame.setAttribute('sandbox','allow-scripts');
  frame.referrerPolicy='no-referrer';
  frame.style.cssText='display:block;border:0;transform-origin:top left;background:white';
  const size=el('small',undefined,toolbar);
  let desktop=true, sequence=0;
  const pc=btn(toolbar,'PC',()=>{desktop=true;resize();});
  const mobile=btn(toolbar,'모바일',()=>{desktop=false;resize();});
  function resize(){
    const width=desktop?1280:390, height=desktop?800:844;
    const scale=Math.min(1,stage.clientWidth/width);
    holder.style.cssText='margin:auto;width:'+width*scale+'px;height:'+height*scale+'px';
    frame.style.width=width+'px';frame.style.height=height+'px';frame.style.transform='scale('+scale+')';
    size.textContent=width+' × '+height;
    pc.setAttribute('aria-pressed',String(desktop));mobile.setAttribute('aria-pressed',String(!desktop));
  }
  const observer=new ResizeObserver(resize);
  observer.observe(stage);
  area.addEventListener('studio:dispose',()=>{++sequence;observer.disconnect();},{once:true});
  resize();
  const status=el('p',undefined,area);
  status.setAttribute('role','status');
  const allowed=new Set(files);
  async function read(path){return opened.has(path)?opened.get(path):(await api(base+'read',{path})).text;}
  function dataUrl(text, mime) {
    const bytes=new TextEncoder().encode(text);
    let encoded='';
    for(const byte of bytes)encoded+=String.fromCharCode(byte);
    return 'data:'+mime+';base64,'+btoa(encoded);
  }
  async function load(){
    const ticket=++sequence, page=selection.value;
    status.textContent='미리보기를 불러오는 중…';
    try {
      const source=await read(page);
      // A document without a browsing context keeps resource elements and scripts inert.
      const doc=document.implementation.createHTMLDocument('');
      doc.documentElement.innerHTML=source;
      const csp=doc.createElement('meta');
      csp.httpEquiv='Content-Security-Policy';
      csp.content="default-src 'none'; script-src 'unsafe-inline' data:; style-src 'unsafe-inline' data:; img-src data:; font-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'; frame-src 'none'";
      doc.head.prepend(csp);
      for(const meta of doc.querySelectorAll('base,meta[http-equiv="refresh" i]'))meta.remove();
      const assets=new Map();
      for(const tag of doc.querySelectorAll('link[rel~="stylesheet" i][href],script[src]')){
        const script=tag.localName==='script', attr=script?'src':'href';
        const ref=tag.getAttribute(attr);
        const root='https://preview.invalid';
        const url=new URL(ref, root+'/'+page.split('/').map(encodeURIComponent).join('/'));
        const asset=decodeURIComponent(url.pathname.slice(1));
        if(!ref || /^[a-z][a-z0-9+.-]*:|^\/\/|\\/i.test(ref) || url.origin!==root || !allowed.has(asset)) {tag.remove();continue;}
        if(!assets.has(asset)){
          if(assets.size>=24)throw Error('한 페이지에서 최대 24개의 CSS와 JavaScript 파일을 미리 볼 수 있습니다.');
          assets.set(asset,await read(asset));
          if(ticket!==sequence || !area.isConnected)return;
        }
        tag.removeAttribute('integrity');tag.removeAttribute('crossorigin');
        tag.setAttribute(attr,dataUrl(assets.get(asset),script?'text/javascript':'text/css'));
      }
      if(ticket!==sequence || !area.isConnected)return;
      frame.srcdoc='<!doctype html>\n'+doc.documentElement.outerHTML;
      status.textContent=page+(assets.size?' · 연결된 CSS·JavaScript '+assets.size+'개':'');
    }catch(error){
      if(ticket===sequence){frame.srcdoc='';status.textContent=error.message;}
    }
  }
  btn(toolbar,'다시 불러오기',load);
  selection.onchange=load;
  await load();
};

// A project can use its own development server or a local browser-rendered preview.
window.renderWorkspacePreview = async function renderWorkspacePreview(base,area,options) {
  let selectedService=null, stopServices;
  if(options.dev && window.ProjectDevServices){
    stopServices=ProjectDevServices.panel(area,{...options.dev,launchPreview:true},(url,name)=>{
      selectedService={url,name};restore.hidden=false;++generation;render();
    });
  }
  const controls=el('div',undefined,area);controls.className='ops-toolbar';
  if(options.share || options.url){
    const address=el('a',options.url || new URL(options.share,location.href).href,controls);
    address.href=options.url || options.share;address.target='_blank';address.rel='noopener noreferrer';
  }
  if(options.edit)btn(controls,'미리보기 URL 설정',options.edit);
  const restore=btn(controls,'기본 미리보기로',()=>{stopServices?.cancelPreview();selectedService=null;restore.hidden=true;++generation;render()});restore.hidden=true;
  const status=el('p','',area);status.setAttribute('role','status');
  const content=el('section',undefined,area);
  let generation=0, stopped=false, refreshing=false, pending=false, metadata=options.meta, pageKey, selector;
  const channel=('BroadcastChannel' in window)?new BroadcastChannel('gongbang-source-saved'):null;
  function clear(){
    content.dispatchEvent(new Event('studio:dispose'));
    content.replaceChildren();
  }
  function frame(){
    const viewport=el('iframe',undefined,content);
    viewport.title='프로젝트 화면 미리보기';viewport.setAttribute('sandbox',selectedService||options.url?'allow-scripts allow-forms':'allow-scripts');
    viewport.referrerPolicy='no-referrer';
    viewport.style.cssText='display:block;width:100%;min-height:65vh;border:0;background:white';
    return viewport;
  }
  async function render(check=false){
    if(stopped || !area.isConnected)return;
    if(refreshing){if(!check)pending=true;return}
    refreshing=true;
    const version=++generation;
    try{
      if(selectedService || options.url){
        if(!check){
          selector?.remove();selector=null;clear();const address=selectedService?.url||options.url;
          if(window.ProjectDevServices?.remoteLoopback(address)){
            status.textContent='Mac 로컬 주소입니다. Mac에서 열거나 이 브라우저에서 접근할 수 있는 미리보기 URL을 설정하세요.';
            return;
          }
          frame().src=address;
          status.textContent=selectedService?selectedService.name+' · ':'이미 실행 중인 개발 서버의 주소를 표시합니다. ';
          const open=el('a','새 창에서 열기',status);open.href=address;open.target='_blank';open.rel='noopener noreferrer';
        }
        return;
      }
      if(options.endpoint && (check || !metadata)){
        const next=await api(options.endpoint);
        if(stopped || version!==generation || !area.isConnected)return;
        if(check && metadata?.revision===next.revision && metadata?.kind===next.kind)return;
        metadata=next;
      }
      if(metadata?.kind==='client'){
        const pages=metadata.pages || [];
        if(!selector){selector=el('select',undefined,controls);selector.ariaLabel='미리보기 페이지';
          selector.onchange=()=>{pageKey=selector.value;render()};}
        selector.replaceChildren();
        for(const page of pages)selector.add(new Option(page,page));
        pageKey=pages.includes(pageKey)?pageKey:pages[0];selector.value=pageKey;
        status.textContent='프로젝트 소스로 미리보기를 만드는 중…';
        const result=await api(options.endpoint,{page:pageKey});
        if(stopped || !area.isConnected || version!==generation)return;
        clear();frame().srcdoc=result.html;status.textContent='소스 저장 시 갱신 · 브라우저 페이지 미리보기';
      }else{
        selector?.remove();selector=null;
        const preferred=content.querySelector('select')?.value;
        clear();
        if(metadata?.kind==='none'){
          status.textContent='개발 서버 URL을 연결하면 이곳에서 화면을 볼 수 있습니다.';
        }else{
          status.textContent='소스 저장 시 갱신';
          await renderProjectPreview(base,content,{preferred});
        }
      }
    }catch(error){if(!stopped)status.textContent=error.message;}
    finally{
      refreshing=false;
      if(pending){pending=false;render();}
    }
  }
  function saved(sourceBase){if(sourceBase===base)render()}
  function local(event){saved(event.detail)}
  window.addEventListener('studio:source-saved',local);
  if(channel)channel.onmessage=event=>saved(event.data);
  btn(controls,'새로고침',()=>render());
  const timer=options.endpoint && !options.url?setInterval(()=>{if(!document.hidden)render(true)},4000):null;
  area.addEventListener('studio:dispose',()=>{
    stopped=true;++generation;clearInterval(timer);stopServices?.();channel?.close();window.removeEventListener('studio:source-saved',local);clear();
  },{once:true});
  await render();
};
