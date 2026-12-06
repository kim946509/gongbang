// Conversation state stays in the gateway. Keep unsent text and in-flight requests across hash changes.
window.renderManagerRoom = (() => {
  const base='/api/manager', conversations=new Map();
  const url=id=>base+'/sessions/'+encodeURIComponent(id);
  const representative='공방 대표';
  const speaker=name=>!name || name==='총괄 매니저'?representative:name;
  const active=status=>status==='running'||status==='applying';
  const phases={running:'진행 중',awaiting_confirmation:'승인 대기',applying:'적용 중',completed:'완료',failed:'실패',declined:'거절됨',interrupted:'중단됨'};
  const kinds={queued:'접수',planning:'계획',delegated:'위임',result:'담당자 보고',peer_request:'협업 요청',peer_reply:'동료 보고',error:'오류',proposal:'변경 제안',
    applying:'적용 중',applied:'적용 완료',declined:'거절',completed:'완료',interrupted:'중단'};
  const actionLabels={rename_project:'프로젝트 이름 변경',run_project_tests:'Mac 로컬 테스트 실행',
    tool_change:'Mac 도구 변경',update_agent_duty:'에이전트 역할 변경'};
  const operationLabels={install:'설치',enable:'활성화',disable:'비활성화',remove:'제거'};
  function conversation(id){
    if(!conversations.has(id))conversations.set(id,{id,draft:'',pending:null,confirming:null});
    return conversations.get(id);
  }
  function bindRoom(state,id){
    state.id=id;
    conversations.set(id,state);
    if(conversations.get('')===state)conversations.delete('');
  }
  function button(parent,label,action){
    const b=el('button',label,parent);b.type='button';b.onclick=action;return b;
  }
  function received(pending,messages){
    return messages.some(m=>m.role==='user' && (pending.runId?m.runId===pending.runId:
      !pending.previous.has(m.id) && m.text===pending.text));
  }
  const notify=state=>window.dispatchEvent(new CustomEvent('manager:changed',{detail:state}));
  async function deliver(state){
    const pending=state.pending;
    if(!pending || pending.sending || pending.runId)return;
    pending.sending=true;pending.error='';notify(state);
    try{
      if(!state.id){
        const created=await api(base+'/sessions',{});
        bindRoom(state,created.id);
        notify(state);
      }
      const receipt=await api(url(state.id)+'/messages',{text:pending.text,requestId:pending.key,...window.ChatComposer?.fields(pending.meta)});
      pending.runId=receipt.runId||receipt.id;
    }catch(e){
      if(e.code==='sensitive_input'){
        state.pending=null;state.retry=null;state.rejection=sensitiveInputNotice;
      }else pending.error=e.message;
    }
    finally{pending.sending=false;notify(state)}
  }

  return async function renderManagerRoom(root,initialId,initialRunId){
    const shell=el('div',undefined,root);shell.className='manager-room';
    let state=conversation(initialId||''),id=initialId||'';
    let sessions=[],agents=[],managerProfile,snapshot=null,office=null,officeVersion,listed=false,ready=false;
    let timer,readVersion=0,disposed=false,feedback='',readError='',newBusy=false;
    const alive=()=>!disposed && shell.isConnected;
    const mobile=matchMedia('(max-width:800px)');
    const tabs=el('div',undefined,shell);tabs.className='manager-mobile-tabs';tabs.setAttribute('role','group');tabs.ariaLabel='공방 대표실 보기';
    const officeTab=button(tabs,'업무 공간',()=>choosePane(true)),chatTab=button(tabs,'대화',()=>choosePane(false));
    const officeHost=el('div',undefined,shell);officeHost.className='manager-office-host';
    const workboard=window.mountOfficeWorkboard?.(officeHost);
    const chat=el('section',undefined,shell);chat.className='manager-chat';chat.ariaLabel='공방 대표 대화';
    officeHost.id='manager-office-pane';chat.id='manager-chat-pane';
    officeTab.setAttribute('aria-controls',officeHost.id);chatTab.setAttribute('aria-controls',chat.id);
    let showingOffice=false,operator,restoreBrowser=false;
    function choosePane(value){
      const wasHidden=chat.hidden;
      showingOffice=value;officeHost.hidden=mobile.matches&&!value;chat.hidden=mobile.matches&&value;
      officeTab.setAttribute('aria-pressed',String(value));chatTab.setAttribute('aria-pressed',String(!value));
      if(chat.hidden&&!wasHidden){restoreBrowser=operator?.expanded();operator?.hide()}
      if(!chat.hidden&&wasHidden&&id){
        if(restoreBrowser)operator?.show(id);else operator?.check(id);
        restoreBrowser=false;
      }
    }
    const resize=()=>choosePane(showingOffice);
    mobile.addEventListener('change',resize);resize();

    const head=el('header',undefined,chat);head.className='manager-chat-head';
    const identity=el('div',undefined,head);
    el('small',representative,identity);
    const heading=el('h1','새 대화',identity);
    const tools=el('div',undefined,head);tools.className='manager-chat-tools';
    const historyBox=el('details',undefined,tools);
    el('summary','이전 대화',historyBox);
    const historyList=el('nav',undefined,historyBox);historyList.ariaLabel='공방 대표 대화 기록';
    const newChat=roomButton(tools,'새 대화','plus');
    const browserButton=window.roomBrowserLauncher?roomButton(tools,'대화 브라우저','globe',true):null;
    if(browserButton){
      const slot=el('div',undefined,chat);slot.className='room-browser-slot';
      operator=window.roomBrowserLauncher(slot,browserButton,'manager');
      browserButton.onclick=async()=>{
        if(!ready||newBusy||(!id&&state.pending))return;
        if(operator.expanded()){operator.hide(true);return}
        if(!id){
          newBusy=true;controls();
          try{
            const created=await api(base+'/sessions',{});
            if(!alive())return;
            bindRoom(state,created.id);adopt(created.id,true);
            sessions.unshift(created);showSessions();
          }catch(e){if(alive())feedback=e.message;return}
          finally{if(alive()){newBusy=false;controls()}}
        }
        operator.show(id);
      };
    }
    const thread=el('div',undefined,chat);thread.className='room-thread manager-thread';thread.setAttribute('role','log');thread.ariaLabel='대표 메시지와 업무 기록';thread.setAttribute('aria-live','polite');
    const turns=el('div',undefined,thread);turns.className='room-turns';
    const compose=el('div',undefined,chat);compose.className='room-compose';
    const form=el('form',undefined,compose);form.className='room-input';
    const input=el('textarea',undefined,form);input.rows=1;input.maxLength=10000;input.ariaLabel='공방 대표에게 보낼 메시지';input.placeholder='공방 대표에게 요청하세요';
    const footer=el('div',undefined,form);footer.className='room-input-tools';
    const send=roomButton(footer,'메시지 보내기','arrow-up',true);send.classList.add('room-send');send.type='submit';
    const extras=window.ChatComposer?.mount(input,footer,{scope:'manager',room:id,change:controls});
    const status=el('div',undefined,compose);status.className='manager-feedback';status.setAttribute('role','status');
    const retryRead=button(compose,'다시 불러오기',()=>initialize());retryRead.className='manager-read-retry';retryRead.hidden=true;
    let composing=false;
    function sizeInput(){input.style.height='auto';input.style.height=Math.min(156,input.scrollHeight)+'px'}
    input.value=state.draft;
    input.oninput=()=>{state.draft=input.value;sizeInput();controls()};
    input.oncompositionstart=()=>{composing=true};input.oncompositionend=()=>{composing=false};
    input.onkeydown=e=>{
      if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&!composing&&e.keyCode!==229){
        e.preventDefault();if(!send.disabled)form.requestSubmit();
      }
    };
    function controls(){
      const locked=!!state.pending || !!state.confirming || snapshot?.runs.some(r=>active(r.status));
      input.disabled=!listed || (!ready && !!id);
      send.disabled=!ready || newBusy || locked || extras?.uploading || (!input.value.trim()&&!extras?.hasFiles);
      form.setAttribute('aria-busy',String(Boolean(state.pending?.sending || state.confirming)));
      newChat.disabled=!listed || newBusy;
      if(browserButton)browserButton.disabled=!ready || newBusy || (!id&&!!state.pending);
      status.textContent=state.rejection||feedback||readError;
    }
    function showSessions(){
      historyList.replaceChildren();
      for(const s of sessions){
        const a=link(historyList,s.title||'새 대화','manager/'+encodeURIComponent(s.id));
        if(s.id===id)a.setAttribute('aria-current','page');
        a.onclick=()=>{historyBox.open=false};
      }
      if(!sessions.length)el('p','저장된 대화가 없습니다.',historyList);
    }
    function adopt(newId,inherit=false){
      extras?.room(newId,inherit);
      id=newId;
      if(location.hash==='#manager')window.history.replaceState(history.state,'','#manager/'+encodeURIComponent(id));
    }
    newChat.onclick=async()=>{
      if(newBusy || !listed)return;
      newBusy=true;controls();
      try{
        const result=await api(base+'/sessions',{});
        if(alive())location.hash='manager/'+encodeURIComponent(result.id);
      }catch(e){if(alive())feedback=e.message}
      finally{if(alive()){newBusy=false;controls()}}
    };
    const rows=new Map();
    function turn(key,signature,build,before){
      let node=rows.get(key);
      if(!node){node=el('article');rows.set(key,node)}
      if(node.managerSignature!==signature){
        node.managerSignature=signature;
        const expanded=node.querySelector('details')?.open;
        const refocus=node.contains(document.activeElement) && document.activeElement.tagName==='SUMMARY';
        node.replaceChildren();build(node,expanded);
        if(refocus)node.querySelector('summary')?.focus({preventScroll:true});
      }
      if(node!==before)turns.insertBefore(node,before);
      return node.nextElementSibling;
    }
    function message(node,role,text,agent,meta,confirmed=true){
      const user=role==='user';
      node.className='room-turn '+(user?'user-turn':'agent-turn');
      node.setAttribute('aria-label',user?'나':speaker(agent));
      if(!user){const byline=el('div',undefined,node);byline.className='room-byline';el('i',undefined,byline).ariaHidden='true';byline.append(speaker(agent))}
      const content=el('div',undefined,node);content.className='room-message';
      if(user){content.textContent=text;window.ChatComposer?.badges(node,meta,'manager',confirmed?id:null)}
      else window.renderReplyMarkdown(content,text);
    }
    async function decide(run,approve){
      if(state.confirming || state.pending || snapshot.runs.some(r=>active(r.status)) || run.status!=='awaiting_confirmation')return;
      const selected=state;state.confirming=run.id;notify(state);
      try{await api(url(selected.id)+'/confirm',{runId:run.id,approve});}
      catch(e){selected.confirming=null;if(alive())feedback=e.message}
      finally{notify(selected)}
    }
    function timeline(node,run,expanded,replies){
      node.className='manager-run';node.dataset.run=run.id;node.dataset.runId=run.id;node.dataset.status=run.status;
      const details=el('details',undefined,node);details.open=expanded??active(run.status);
      const summary=el('summary',undefined,details);summary.append('업무 기록');
      el('span',phases[run.status]||run.status,summary);
      const lastPeer=(run.events||[]).filter(e=>e.sender?.name&&e.recipient?.name).at(-1);
      if(lastPeer)el('small',(kinds[lastPeer.kind]||'협업')+' · '+lastPeer.sender.name+' → '+lastPeer.recipient.name,summary);
      const list=el('ol',undefined,details);
      for(const evt of run.events||[]){
        const li=el('li',undefined,list);
        const directed=evt.sender?.name&&evt.recipient?.name;
        el('strong',directed&&evt.kind==='error'?'협업 오류':kinds[evt.kind]||evt.kind,li);
        if(directed){
          el('span',evt.sender.name+' → '+evt.recipient.name,li).className='manager-event-participants';
        }else if(evt.agent){
          let participants=speaker(evt.agent);
          if(evt.kind==='delegated')participants=representative+' → '+participants;
          else if(evt.kind==='result')participants+=' → '+representative;
          if(evt.screen&&!evt.screen.includes('/')&&!participants.includes(evt.screen))participants+=' · '+evt.screen;
          el('span',participants,li).className='manager-event-participants';
        }else if(evt.screen)el('span',evt.screen,li).className='manager-event-participants';
        if(evt.text && !replies.has(evt.text))el('p',evt.text,li);
      }
    }
    function proposal(box,run,expanded,onlyPending){
        const p=run.proposal,args=p.args||{};box.className='manager-proposal';
        el('strong',actionLabels[p.action]||'변경 제안',box);el('p',p.summary,box);
        const facts=el('dl',undefined,box);
        const target=(label,value)=>{
          if(typeof value!=='string' || !value)return;
          el('dt',label,facts);el('dd',value,facts);
        };
        target('프로젝트',args.project);target('새 이름',args.title);target('새 역할',args.duty);
        if(p.action==='tool_change' || p.action==='update_agent_duty'){
          const id=args.id||'';
          target(p.action==='tool_change'?'도구':'에이전트',p.targetName || (id.length>18?id.slice(0,8)+'…'+id.slice(-4):id));
        }
        if(p.action==='tool_change')target('작업',operationLabels[args.operation]);
        const details=el('details',undefined,box);details.open=!!expanded;
        el('summary','작업 세부 정보',details);el('code',p.action,details);el('pre',JSON.stringify(args,null,2),details);
        if(run.status==='awaiting_confirmation'){
          if(onlyPending)el('p','대화에 ‘승인’ 또는 ‘거절’을 입력할 수 있습니다.',box);
          const actions=el('div',undefined,box);
          const yes=button(actions,'승인하고 적용',()=>decide(run,true));yes.className='primary';
          const no=button(actions,'거절',()=>decide(run,false));
          yes.disabled=no.disabled=!!state.confirming || !!state.pending || snapshot.runs.some(r=>active(r.status));
        }
    }
    function paint(){
      if(!alive())return;
      const follow=thread.scrollHeight-thread.scrollTop-thread.clientHeight<40;
      let before=turns.firstElementChild;
      const used=new Set();
      function add(key,model,build){used.add(key);before=turn(key,JSON.stringify(model),build,before)}
      const messages=snapshot?.messages||[],runs=snapshot?.runs||[];
      const onlyPending=runs.filter(r=>r.proposal && r.status==='awaiting_confirmation').length===1;
      const localEvents=runs.flatMap(r=>(r.events||[]).map(e=>({...e,runId:r.id,status:r.status})));
      const localIds=new Set(localEvents.map(e=>e.id));
      const external=(workboard?.events?.()||[]).filter(e=>e.session!==id && !localIds.has(e.id));
      const events=[...external,...localEvents].sort((a,b)=>a.id-b.id);
      const version=JSON.stringify([agents,events]);
      if(version!==officeVersion && (!id || snapshot)){
        officeVersion=version;
        if(office)office.update(agents,events);
        else if(typeof window.renderManagerOffice==='function')office=window.renderManagerOffice(workboard?.office || officeHost,agents,events,managerProfile);
      }
      const runMap=new Map(runs.map(r=>[r.id,r]));
      const proposals=new Map(runs.filter(r=>r.proposal).map(r=>[r.id,r]));
      const lastReply=new Map(),replies=new Map();
      for(const m of messages)if(m.role==='assistant'){
        lastReply.set(m.runId,m.id);
        if(!replies.has(m.runId))replies.set(m.runId,new Set());
        replies.get(m.runId).add(m.text);
      }
      function addRun(run){
        add('run/'+run.id,[run.status,run.events,lastReply.get(run.id)],(n,expanded)=>timeline(n,run,expanded,replies.get(run.id)||new Set()));
      }
      function addProposal(r){
        add('proposal/'+r.id,[r.proposal,r.status,!!state.confirming,!!state.pending,runs.some(run=>active(run.status)),onlyPending],(n,expanded)=>proposal(n,r,expanded,onlyPending));
        proposals.delete(r.id);
      }
      for(const m of messages){
        add('msg/'+m.id,m,n=>message(n,m.role,m.text,m.agent,m));
        if(m.role==='user' && runMap.has(m.runId)){addRun(runMap.get(m.runId));runMap.delete(m.runId)}
        if(lastReply.get(m.runId)===m.id && proposals.has(m.runId))addProposal(proposals.get(m.runId));
      }
      for(const run of runMap.values())addRun(run);
      for(const r of proposals.values())addProposal(r);
      const pending=state.pending;
      if(pending && !received(pending,messages)){
        add('out/'+pending.key,[pending.text,pending.error,pending.checked],n=>{
          message(n,'user',pending.text,null,pending.meta,false);
          if(pending.error){
            const note=el('p',pending.error,n);note.setAttribute('role','alert');
            button(n,'다시 보내기',()=>deliver(state));
            if(!id || pending.checked)button(n,'초안으로 복원',()=>{
              state.retry={text:pending.text,key:pending.key,meta:pending.meta};state.pending=null;extras?.restore(pending.meta);
              input.value=[pending.text,state.draft].filter(Boolean).join('\n');input.oninput();paint();input.focus();
            });
          }
        });
      }
      if((pending&&!pending.error) || runs.some(r=>active(r.status))){
        add('typing',true,n=>{
          n.className='room-turn room-typing';
          const dots=el('span',undefined,n);dots.className='typing-dots';dots.setAttribute('role','status');dots.ariaLabel='공방 대표 작업 중';
          for(let i=0;i<3;i++)el('i',undefined,dots).ariaHidden='true';
        });
      }
      for(const [key,node] of rows)if(!used.has(key)){node.remove();rows.delete(key)}
      if(follow)thread.scrollTop=thread.scrollHeight;
      if(snapshot && initialRunId){
        const selected=rows.get('run/'+initialRunId);
        initialRunId=null;
        if(selected){
          selected.querySelector('details').open=true;
          selected.querySelector('summary').focus({preventScroll:true});
          selected.scrollIntoView({block:'nearest'});
        }
      }
      controls();
    }
    function schedule(){
      clearTimeout(timer);
      if(alive() && id && (state.pending?.runId || state.confirming || snapshot?.runs.some(r=>active(r.status))))timer=setTimeout(refresh,1000);
    }
    async function refresh(){
      if(!alive() || !id)return;
      const ticket=++readVersion;clearTimeout(timer);
      try{
        const data=await api(url(id));
        if(!alive() || ticket!==readVersion)return;
        snapshot=data;ready=true;readError='';retryRead.hidden=true;
        extras?.hydrate(data.messages.findLast(m=>m.role==='user'));
        operator?.check(id);
        if(state.confirming && data.runs.find(r=>r.id===state.confirming)?.status!=='awaiting_confirmation')state.confirming=null;
        const pending=state.pending;
        if(pending && !pending.sending){
          if(received(pending,data.messages))state.pending=null;
          else if(pending.error)pending.checked=true;
        }
        const title=data.title||'새 대화';
        if(heading.textContent!==title)heading.textContent=title;
        const b=sessions.find(s=>s.id===id);
        if(!b || b.title!==title){sessions=sessions.filter(s=>s.id!==id);sessions.unshift({id,title});showSessions()}
      }catch(e){
        if(!alive() || ticket!==readVersion)return;
        readError=e.message;retryRead.hidden=false;
      }
      if(!alive() || ticket!==readVersion)return;
      paint();schedule();
    }
    function changed(e){
      if(!alive() || e.detail!==state)return;
      if(!id && state.id)adopt(state.id,true);
      paint();
      if(id && !state.pending?.sending)refresh();
    }
    window.addEventListener('manager:changed',changed);
    const browserVisible=()=>{if(ready&&id&&!chat.hidden&&!document.hidden)operator?.check(id)};
    document.addEventListener('visibilitychange',browserVisible);
    const updateOffice=()=>{if(ready)paint()};
    officeHost.addEventListener('hq:activity',updateOffice);
    form.onsubmit=e=>{
      e.preventDefault();if(send.disabled)return;
      const text=input.value.trim();state.rejection='';
      const awaiting=snapshot?.runs.filter(r=>r.proposal && r.status==='awaiting_confirmation')||[];
      if(awaiting.length===1 && !extras?.hasFiles && ['승인','거절'].includes(input.value)){
        input.value=state.draft='';sizeInput();feedback='';
        decide(awaiting[0],text==='승인');return;
      }
      const meta=extras?.take(),same=state.retry?.text===text&&JSON.stringify(state.retry?.meta)===JSON.stringify(meta);
      state.pending={key:same?state.retry.key:crypto.randomUUID(),text,meta,previous:new Set((snapshot?.messages||[]).map(m=>m.id))};
      state.retry=null;
      input.value=state.draft='';sizeInput();feedback='';deliver(state);thread.scrollTop=thread.scrollHeight;
    };
    async function initialize(){
      retryRead.hidden=true;feedback='';controls();
      try{
        const index=await api(base);
        if(!alive())return;
        sessions=index.sessions||[];agents=index.agents||[];managerProfile=index.representative;listed=true;
        if(!id && state.id)adopt(state.id,true);
        if(!id && !state.pending && sessions.length){adopt(sessions[0].id);state=conversation(id);input.value=state.draft;sizeInput()}
        showSessions();
        if(id)await refresh();else {ready=true;paint()}
      }catch(e){if(alive()){feedback=e.message;retryRead.hidden=false;controls()}}
    }
    shell.addEventListener('studio:dispose',()=>{
      disposed=true;++readVersion;clearTimeout(timer);
      extras?.dispose();
      document.removeEventListener('visibilitychange',browserVisible);operator?.dispose();
      officeHost.removeEventListener('hq:activity',updateOffice);
      window.removeEventListener('manager:changed',changed);mobile.removeEventListener('change',resize);office?.dispose();workboard?.dispose();
    },{once:true});
    await initialize();
  };
})();
