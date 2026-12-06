// Project-scoped development service configuration and owner-initiated lifecycle controls.
window.ProjectDevServices=(()=>{
  function remoteLoopback(url){
    try{
      const local=host=>host==='localhost'||host.endsWith('.localhost')||host==='[::1]'||/^127\./.test(host);
      return local(new URL(url).hostname)&&!local(location.hostname);
    }catch{return false}
  }
  function fields(parent, initial=[], members=()=>[]) {
    const list=el('div',undefined,parent), rows=[];
    list.className='dev-service-fields';
    function sync(){
      const choices=members();
      for(const row of rows){
        const value=row.member.value||row.previousMember;
        row.member.replaceChildren(...choices.map(m=>new Option(m.label||m.name,m.name)));
        if(choices.some(m=>m.name===value))row.member.value=value;
        else if(value && choices.length>1){row.member.add(new Option('저장소를 다시 선택하세요.',''),0);row.member.value=''}
        row.previousMember=row.member.value||value;
      }
      add.disabled=rows.length>=8;
    }
    function append(value={}){
      const node=el('fieldset',undefined,list);
      el('legend','개발 서비스',node);
      const input=(label,name,tag='input')=>{
        const wrap=el('label',label,node), control=el(tag,undefined,wrap);control.name=name;control.ariaLabel=label;
        return control;
      };
      const name=input('서비스 이름','devName');name.required=true;name.maxLength=40;
      name.pattern='[a-z]([a-z0-9\\-]{0,38}[a-z0-9])?';name.placeholder='frontend';name.value=value.name||'';
      const member=input('실행할 저장소','devMember','select');member.required=true;
      const command=input('실행 명령 (선택)','devCommand');command.placeholder='npm run dev';command.value=value.command||'';
      const port=input('서비스 포트','devPort');port.type='number';port.min='1';port.max='65535';port.required=true;port.value=value.port??'';port.placeholder='3000';
      const hostPort=input('Mac 포트 (0은 자동)','devHostPort');hostPort.type='number';hostPort.min='0';hostPort.max='65535';hostPort.required=true;hostPort.value=value.hostPort??0;
      hostPort.oninput=()=>hostPort.setCustomValidity(Number(hostPort.value)>0&&Number(hostPort.value)<1024?'0 또는 1024 이상의 포트를 입력하세요.':'');
      const url=input('서비스 미리보기 URL (선택)','devUrl');url.type='url';url.placeholder='https://';url.value=value.url||'';
      const row={node,name,member,command,port,hostPort,url,previousMember:value.member};rows.push(row);
      const remove=el('button','서비스 제외',node);remove.type='button';remove.onclick=()=>{rows.splice(rows.indexOf(row),1);node.remove();sync()};
      sync();return row;
    }
    const add=el('button','개발 서비스 추가',parent);add.type='button';add.onclick=()=>append().name.focus();
    for(const value of initial)append(value);
    return {sync,values:()=>rows.map(row=>({name:row.name.value.trim(),member:row.member.value,command:row.command.value.trim(),
      port:Number(row.port.value),hostPort:Number(row.hostPort.value),url:row.url.value.trim()}))};
  }
  function configure(parent, options){
    const dialog=el('dialog',undefined,parent);dialog.className='ops-dialog project-view-settings';dialog.ariaLabel='개발 서비스 설정';
    const form=el('form',undefined,dialog);el('h2','개발 서비스 설정',form);
    el('p','실행할 구성 요소마다 명령과 포트를 지정하세요. 명령을 비우면 지원하는 프로젝트의 기본 실행기를 사용합니다.',form);
    let prefs=options.preferences, box=el('div',undefined,form), editor=fields(box,prefs.devServices||[],()=>options.members);
    const status=el('p',undefined,form);status.setAttribute('role','status');
    const actions=el('div',undefined,form);actions.className='project-view-actions';
    const reload=btn(actions,'최신 설정 불러오기',async()=>{
      try{prefs=await ProjectViews.load('mac',options.project);box.replaceChildren();editor=fields(box,prefs.devServices||[],()=>options.members);status.textContent='최신 설정을 불러왔습니다.';reload.hidden=true;}
      catch(error){status.textContent=error.message}
    });reload.type='button';reload.hidden=true;
    const cancel=btn(actions,'취소',()=>dialog.close());cancel.type='button';
    const save=el('button','저장',actions);save.type='submit';save.className='primary';
    form.onsubmit=async event=>{
      event.preventDefault();if(save.disabled)return;
      save.disabled=cancel.disabled=reload.disabled=true;
      try{
        const data=await api('/api/project-views/mac/'+encodeURIComponent(options.project),{revision:prefs.revision,devServices:editor.values()});
        if(dialog.isConnected){dialog.close();options.saved?.(data)}
      }catch(error){status.textContent=error.message;reload.hidden=false;}
      finally{save.disabled=cancel.disabled=reload.disabled=false;}
    };
    dialog.oncancel=e=>{if(save.disabled)e.preventDefault()};dialog.onclose=()=>dialog.remove();dialog.showModal();
  }
  function panel(area, options, selectPreview){
    const box=el('div',undefined,area);box.className='dev-services';
    const head=el('div',undefined,box);head.className='ops-toolbar';el('h3','개발 서비스',head);
    if(options.configure)btn(head,'개발 서비스 설정',options.configure);
    el('small','재시작하면 현재 소스로 다시 실행합니다. 이미 실행 중인 외부 서버는 미리보기 URL로 연결할 수 있습니다.',box);
    const status=el('p',undefined,box);status.setAttribute('role','status');
    const list=el('div',undefined,box), rows=new Map();
    const states={stopped:'중지됨',starting:'시작 중',ready:'준비됨',failed:'실패',unavailable:'실행 불가',external:'외부 서비스',running:'실행 중'};
    let disposed=false, version=0, busy=false, timer, pendingPreview='';
    function safeURL(value){try{const u=new URL(value);return ['http:','https:'].includes(u.protocol)&&!u.username&&!u.password&&u.origin!==location.origin?u.href:''}catch{return ''}}
    function paint(service){
      let row=rows.get(service.name);
      if(!row){
        const node=el('div',undefined,list);node.className='dev-service-row';
        const controls=el('div',undefined,node);controls.className='ops-toolbar';el('strong',service.name,controls);
        const action=(label,verb)=>{const button=el('button',label,controls);button.type='button';button.onclick=()=>act(verb,service.name);return button};
        const state=el('span',undefined,controls), start=action('실행','start'),stop=action('중지','stop');
        const restart=action('재시작','restart');
        const preview=el('button','미리보기',controls);preview.type='button';
        preview.onclick=()=>{pendingPreview='';selectPreview(row.url,service.name)};
        const launch=el('button','실행 후 미리보기',controls);launch.type='button';
        launch.onclick=()=>{pendingPreview=service.name;act('start',service.name,true)};
        const localLink=el('a','공방을 실행한 Mac에서 열기',controls);
        localLink.target='_blank';localLink.rel='noopener noreferrer';
        const details=el('details',undefined,node);el('summary','실행 로그',details);const logs=el('pre',undefined,details);
        const note=el('small',undefined,node);
        row={node,state,start,stop,restart,preview,launch,localLink,details,logs,note};rows.set(service.name,row);
      }
      row.url=safeURL(service.url);
      const unreachable=remoteLoopback(row.url);
      // A Mac browser can also be using the tailnet URL. Opening loopback must be an explicit choice.
      const localURL=safeURL(service.localUrl);
      row.localLink.hidden=!(unreachable && localURL && remoteLoopback(localURL) && service.ready && !service.stale &&
        /Mac/.test(navigator.platform) && navigator.maxTouchPoints===0);
      if(row.localLink.hidden)row.localLink.removeAttribute('href');else row.localLink.href=localURL;
      row.state.textContent=states[service.state]||'확인 중';
      row.start.disabled=busy||service.stale||service.owned||service.running||!['failed','stopped'].includes(service.state);
      row.stop.disabled=busy||!service.owned;
      row.restart.disabled=busy||!service.owned||service.stale||service.state==='starting';
      row.preview.disabled=service.stale||!service.ready||!row.url||unreachable;
      row.launch.hidden=!options.launchPreview || service.stale || service.owned || !['failed','stopped'].includes(service.state);
      row.launch.disabled=busy || unreachable;
      row.note.textContent=service.stale?'설정이 바뀌었습니다. 이전 실행을 중지한 후 새 설정으로 실행하세요.':unreachable?'Mac 로컬 주소입니다. 이 브라우저에서 열 수 있는 서비스 미리보기 URL을 설정하세요.':service.message||'';
      if(row.logs.textContent!==service.logs)row.logs.textContent=service.logs||'기록된 실행 로그가 없습니다.';
      if(pendingPreview===service.name && !busy){
        if(service.ready && !row.preview.disabled){pendingPreview='';selectPreview(row.url,service.name)}
        else if(['failed','unavailable'].includes(service.state)||unreachable)pendingPreview='';
      }
    }
    function schedule(){clearTimeout(timer);if(!disposed&&!document.hidden&&(rows.size||options.services?.length))timer=setTimeout(load,2500)}
    async function load(){
      if(disposed||!box.isConnected||busy||document.hidden)return;
      const id=++version;
      try{const snapshot=await api(options.endpoint);if(disposed||id!==version)return;
        for(const service of snapshot.services)paint(service);
        for(const [name,row] of rows)if(!snapshot.services.some(s=>s.name===name)){row.node.remove();rows.delete(name)}
        status.textContent='';
      }catch(error){if(!disposed&&id===version)status.textContent=error.message;}
      finally{if(id===version)schedule()}
    }
    async function act(action,name,previewAfter=false){
      if(busy||disposed)return;busy=true;++version;clearTimeout(timer);
      if(!previewAfter)pendingPreview='';
      for(const row of rows.values())row.start.disabled=row.stop.disabled=row.restart.disabled=row.launch.disabled=true;
      status.textContent=name+({start:' 시작 중…',stop:' 중지 중…',restart:' 재시작 중…'})[action];let error='';
      try{await api(options.endpoint,{action,name})}catch(e){error=e.message;pendingPreview=''}
      finally{busy=false;if(!disposed){await load();if(error)status.textContent=error;}}
    }
    const onVisible=()=>{if(document.hidden)clearTimeout(timer);else load()};document.addEventListener('visibilitychange',onVisible);
    load();
    const stop=()=>{disposed=true;pendingPreview='';++version;clearTimeout(timer);document.removeEventListener('visibilitychange',onVisible)};
    stop.cancelPreview=()=>{pendingPreview=''};return stop;
  }
  function showPreview(parent,url,name){
    parent.querySelector('.dev-service-preview')?.remove();
    const holder=el('div',undefined,parent);holder.className='dev-service-preview';
    const head=el('div',undefined,holder);head.className='ops-toolbar';
    const link=el('a',name+' 새 창에서 열기',head);link.href=url;link.target='_blank';link.rel='noopener noreferrer';
    btn(head,'미리보기 닫기',()=>holder.remove());
    const frame=el('iframe',undefined,holder);frame.title=name+' 서비스 미리보기';frame.referrerPolicy='no-referrer';
    frame.setAttribute('sandbox','allow-scripts allow-forms');frame.src=url;
  }
  return Object.freeze({fields,configure,panel,showPreview,remoteLoopback});
})();
