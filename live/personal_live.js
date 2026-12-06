// Personal workspace. Conversations, role changes and documents use the studio gateway.
const personalActiveKey='gongbang-personal-active';
const personalOutboxKey=id=>'gongbang-personal-outgoing/'+id;
const personalDrafts=new Map();
function personalOutbox(id){
  if(!id)return null;
  try{return JSON.parse(sessionStorage.getItem(personalOutboxKey(id))||'null')}catch{return null}
}
function studioIcon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('class', 'ui-icon');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(ns, 'use');
  use.setAttribute('href', '/studio-icons.svg#' + name);
  svg.append(use);
  return svg;
}

function roomButton(parent, label, icon, iconOnly = false) {
  const button = el('button', undefined, parent);
  button.type = 'button';
  button.className = iconOnly ? 'btn icon-button' : 'btn room-action';
  button.append(studioIcon(icon));
  if (iconOnly) {
    button.setAttribute('aria-label', label);
    button.title = label;
  } else button.append(label);
  return button;
}

function roomDocument(shell, id, opener) {
  const doc = el('dialog', undefined, shell);
  doc.className = 'room-document';
  doc.setAttribute('aria-label', '작업 자료');
  const head = el('div', undefined, doc);
  head.className = 'document-head';
  const tabs = el('div', undefined, head);
  tabs.className = 'filters artifact-tabs';
  const noteTab = roomButton(tabs, '문서', 'notebook-pen');
  const browserTab = roomButton(tabs, '참고 주소', 'globe');
  const close = roomButton(head, '작업 자료 닫기', 'x', true);
  const fields = el('div', undefined, doc);
  fields.className = 'document-fields';
  const notesPanel = el('div', undefined, fields);
  const browserPanel = el('div', undefined, fields);
  const notes = el('textarea', undefined, el('label', '작업 문서', notesPanel));
  notes.placeholder = '초안이나 대화에서 보관할 내용을 적으세요';
  notes.maxLength = 100000;
  const url = el('input', undefined, el('label', '참고 주소', browserPanel));
  url.type = 'url';
  url.placeholder = 'https://';
  const viewer = el('div', undefined, browserPanel);
  viewer.className = 'document-links';
  const frame = el('iframe', undefined, browserPanel);
  frame.title = '저장한 참고 주소 미리보기';
  frame.setAttribute('sandbox', 'allow-scripts allow-forms');
  frame.referrerPolicy = 'no-referrer';
  frame.hidden = true;
  const controls = el('div', undefined, doc);
  controls.className = 'document-actions';
  const status = el('p', '', controls);
  status.setAttribute('role', 'status');
  const path = '/api/chats/' + encodeURIComponent(id) + '/workspace';
  const paneKey = 'gongbang-personal-pane-' + id;
  let workspace, loading, pendingSave = Promise.resolve(), noteTimer;
  function fill(data) {
    workspace = data;
    notes.value = data.notes;
    url.value = data.address;
  }
  function dirty() { return notes.value !== workspace.notes || url.value.trim() !== workspace.address }
  function persist(includeAddress) {
    clearTimeout(noteTimer);
    status.textContent = '저장 중…';
    pendingSave = pendingSave.catch(()=>{}).then(async () => {
      const address=includeAddress ? url.value.trim() : workspace.address;
      if(notes.value!==workspace.notes || address!==workspace.address){
        workspace=await api(path,{notes:notes.value,address,revision:workspace.revision});
      }
      status.textContent=dirty()?'저장하지 않은 변경':'저장됨';
    });
    return pendingSave;
  }
  notes.oninput = () => {
    status.textContent = '저장 중…';
    clearTimeout(noteTimer);
    noteTimer = setTimeout(()=>persist(false).catch(error=>{status.textContent=error.message}),650);
  };
  url.oninput = () => { status.textContent = dirty() ? '저장하지 않은 변경' : '' };
  shell.addEventListener('studio:dispose',()=>{
    if(shell.dataset.deleted){clearTimeout(noteTimer);return}
    if(workspace && notes.value!==workspace.notes)persist(false).catch(error=>{errorBox.textContent=error.message});
    else clearTimeout(noteTimer);
  },{once:true});
  function documentAction(label, action) {
    const button = el('button',label,controls);
    button.type = 'button';
    button.onclick = async () => {
      const buttons = controls.querySelectorAll('button');
      for (const item of buttons) item.disabled = true;
      try { await action() }
      catch (error) { status.textContent = error.message }
      finally { for (const item of buttons) item.disabled = false }
    };
    return button;
  }
  const save = documentAction('저장', () => persist(true));
  save.className = 'primary';
  documentAction('다시 불러오기', async () => {
    if (dirty() && !confirm('저장하지 않은 내용을 저장본으로 바꿀까요?')) return;
    clearTimeout(noteTimer);
    await pendingSave.catch(()=>{});
    fill(await api(path));
    status.textContent = '다시 불러옴';
  });
  btn(viewer, '주소 열기', () => {
    let target;
    try { target = new URL(url.value) } catch { /* show the same field error for every invalid address */ }
    if (!target || !['http:','https:'].includes(target.protocol) || target.username || target.password) {
      url.setCustomValidity('HTTP 또는 HTTPS 주소를 입력하세요.');
      url.reportValidity();
      return;
    }
    external.href = target.href;
    external.hidden = false;
    frame.hidden = target.protocol !== 'https:';
    if (frame.hidden) frame.removeAttribute('src'); else frame.src = target.href;
  });
  url.addEventListener('input', () => {
    url.setCustomValidity('');
    external.hidden = frame.hidden = true;
    frame.removeAttribute('src');
  });
  const external = el('a', '새 탭에서 열기 ↗', viewer);
  external.target = '_blank';
  external.rel = 'noopener noreferrer';
  external.hidden = true;
  function select(panel) {
    localStorage.setItem(paneKey,panel);
    notesPanel.hidden = panel === 'browser';
    browserPanel.hidden = !notesPanel.hidden;
    noteTab.setAttribute('aria-pressed', String(!notesPanel.hidden));
    browserTab.setAttribute('aria-pressed', String(!browserPanel.hidden));
  }
  noteTab.onclick = () => select('notes');
  browserTab.onclick = () => select('browser');
  function closePane() { doc.close(); opener.focus() }
  close.onclick = closePane;
  doc.onkeydown = event => { if (event.key === 'Escape') { event.preventDefault(); closePane() } };
  doc.onclose = () => {
    if (doc.open) return;
    shell.classList.remove('with-document','split-open');
    localStorage.removeItem(paneKey);
  };
  // Keep the first request shared when two controls open the same document together.
  return async function open(appendText, panel = 'notes') {
    if (!workspace) {
      if (!loading) loading = api(path).then(fill).finally(() => { loading = null });
      await loading;
    }
    if (!shell.isConnected) return;
    if (!doc.open) {
      doc.show();
      shell.classList.add('with-document','split-open');
    }
    if (appendText) {
      notes.value += (notes.value ? '\n\n' : '') + appendText;
      notes.oninput();
    }
    select(panel);
    (panel === 'browser' ? url : notes).focus();
  };
}

async function renderPersonalRoom(root, initialId) {
  const [catalog, account, chats] = await Promise.all([
    api('/api/catalog/agents'), api('/api/catalog/settings'), api('/api/chats')
  ]);
  if (!root.isConnected) return;
  const remembered=initialId||sessionStorage.getItem(personalActiveKey);
  let chat=chats.find(item=>item.id===remembered);
  const unacknowledged=personalOutbox(remembered);
  if(!chat && unacknowledged?.createRole){
    chat={id:remembered,title:'새 대화',role:unacknowledged.createRole,local:true};
    chats.unshift(chat);
  }
  if(initialId && !chat){sessionStorage.removeItem(personalActiveKey);location.replace('#chat');return}
  if(chat){
    sessionStorage.setItem(personalActiveKey,chat.id);
    if(!initialId)history.replaceState(null,'','#chat/'+encodeURIComponent(chat.id));
  }
  const shell = el('div', undefined, root);
  shell.className = 'personal-room chat-shell';
  const rail = el('nav', undefined, shell);
  rail.className = 'personal-rail';
  rail.setAttribute('aria-label','개인 작업실 대화');
  const toggle = roomButton(rail, '전체 대화', 'panel-left', true);
  toggle.className = 'rail-toggle';
  toggle.setAttribute('aria-controls','personal-history-list');
  el('span', '전체 대화', toggle);
  function fold(value) {
    shell.classList.toggle('rail-folded', value);
    toggle.setAttribute('aria-expanded', String(!value));
    toggle.setAttribute('aria-label', value ? '전체 대화 펼치기' : '전체 대화 접기');
  }
  const narrow = matchMedia('(max-width:760px)');
  function applyRailPreference() {
    fold(narrow.matches || localStorage.getItem('gongbang-room-list-collapsed')==='yes');
  }
  applyRailPreference();
  narrow.addEventListener('change',applyRailPreference);
  shell.addEventListener('studio:dispose',()=>narrow.removeEventListener('change',applyRailPreference),{once:true});
  toggle.onclick = () => {
    const next = !shell.classList.contains('rail-folded');
    fold(next);
    if(!narrow.matches)localStorage.setItem('gongbang-room-list-collapsed',next?'yes':'no');
  };
  shell.addEventListener('pointerdown',event=>{
    if(narrow.matches && !rail.contains(event.target) && !shell.querySelector('.room-chat-dialog[open]'))fold(true);
  });
  const recents = el('div', undefined, rail);
  recents.id = 'personal-history-list';
  const room = el('div', undefined, shell);
  room.className = 'chat-body';
  const actions = el('div', undefined, room);
  actions.className = 'chat-top';
  const title = el('strong', undefined, actions);
  const stage = el('div', undefined, room);
  stage.className = 'room-stage';
  function editConversation(item, deleting, opener) {
    const dialog=el('dialog',undefined,shell);
    dialog.className='room-chat-dialog';
    const form=el('form',undefined,dialog);
    const heading=el('h2',deleting?'대화 삭제':'이름 변경',form);
    heading.id='room-action-heading';dialog.setAttribute('aria-labelledby',heading.id);
    let field;
    if(deleting){
      el('p','「'+item.title+'」 대화의 메시지와 저장한 작업 자료를 함께 삭제합니다.',form);
    }else{
      const label=el('label','대화 이름',form);
      field=el('input',undefined,label);field.value=item.title;field.maxLength=100;field.required=true;
    }
    const feedback=el('p','',form);feedback.setAttribute('role','alert');
    const controls=el('div',undefined,form);controls.className='actions';
    const cancel=el('button','취소',controls);cancel.type='button';cancel.onclick=()=>dialog.close();
    const save=el('button',deleting?'삭제':'저장',controls);save.type='submit';save.className=deleting?'room-delete':'primary';
    dialog.oncancel=e=>{if(save.disabled)e.preventDefault()};
    dialog.onclose=()=>{
      dialog.remove();
      if(root.isConnected)(opener.isConnected?opener:recents.querySelector('[aria-current=page]')||toggle).focus();
    };
    form.onsubmit=async e=>{
      e.preventDefault();
      if(save.disabled)return;
      save.disabled=cancel.disabled=true;
      try{
        const endpoint='/api/chats/'+encodeURIComponent(item.id);
        if(deleting){
          await api(endpoint+'/delete',{});
          localStorage.removeItem('gongbang-personal-pane-'+item.id);
          sessionStorage.removeItem(personalOutboxKey(item.id));
          personalDrafts.delete(item.id);
          window.ChatComposer?.clear('personal',item.id);
          if(sessionStorage.getItem(personalActiveKey)===item.id)sessionStorage.removeItem(personalActiveKey);
          chats.splice(chats.indexOf(item),1);
          dialog.close();
          if(!root.isConnected)return;
          if(chat?.id===item.id){
            shell.dataset.deleted='true';
            location.replace(chats.length?'#chat/'+encodeURIComponent(chats[0].id):'#chat');
            return;
          }
        }else{
          const result=await api(endpoint+'/rename',{title:field.value.trim()});
          item.title=result.title;item.renamed=true;dialog.close();
        }
        if(root.isConnected) refreshLinks();
      }catch(error){feedback.textContent=error.message}
      finally{save.disabled=cancel.disabled=false}
    };
    dialog.showModal();
    if(field){field.focus();field.select()}else cancel.focus();
  }
  function refreshLinks() {
    document.querySelector('#crumb').textContent = chat?.title || '개인 작업실';
    document.querySelector('.crumb-parent').textContent = chat ? '개인 작업실' : 'Workspace';
    title.textContent = chat?.title || '새 대화';
    recents.replaceChildren();
    for (const item of chats) {
      const row=el('div',undefined,recents);row.className='room-history-row';
      const a=link(row,item.title,'chat/'+encodeURIComponent(item.id));a.title=item.title;
      if(item.id===chat?.id)a.setAttribute('aria-current','page');
      a.addEventListener('click',()=>{if(narrow.matches)fold(true)});
      const details=el('details',undefined,row);
      const more=el('summary','⋯',details);more.title=item.title+' 대화 관리';more.setAttribute('aria-label',more.title);
      const choices=el('div',undefined,details);choices.className='room-history-actions';
      for(const [label,deleting] of [['이름 변경',false],['삭제',true]]){
        const button=el('button',label,choices);button.type='button';
        button.onclick=()=>{details.open=false;editConversation(item,deleting,more)};
      }
      details.ontoggle=()=>{if(details.open)for(const other of recents.querySelectorAll('details[open]'))if(other!==details)other.open=false};
      details.onkeydown=e=>{if(e.key==='Escape'){details.open=false;more.focus()}};
      details.onfocusout=e=>{if(e.relatedTarget && !details.contains(e.relatedTarget))details.open=false};
    }
    if (!chats.length) el('p','아직 대화가 없습니다.',recents);
  }
  refreshLinks();
  const newChat = roomButton(actions, '새 대화', 'square-pen');
  newChat.onclick = () => { sessionStorage.removeItem(personalActiveKey);personalDrafts.delete('');window.ChatComposer?.clear('personal',''); if (location.hash === '#chat') route(); else location.hash = 'chat' };
  let openDocument, creatingBrowserRoom=false;
  const browserButton=window.roomBrowserLauncher?roomButton(actions,'대화 브라우저','globe'):null;
  const browserSlot=el('div',undefined,room);browserSlot.className='room-browser-slot';room.insertBefore(browserSlot,stage);
  const operator=browserButton && roomBrowserLauncher(browserSlot,browserButton,'personal');
  if(browserButton){
    browserButton.onclick=async()=>{
      if(creatingBrowserRoom||chat?.local)return;
      if(operator.expanded()){operator.hide(true);return}
      try{
        if(!chat){
          const here=location.hash,role=roles.value||'자동';
          creatingBrowserRoom=true;updateControls();
          const created=await api('/api/chats',{role});
          if(!shell.isConnected||location.hash!==here)return;
          chat={id:created.id,title:'새 대화',role};chats.unshift(chat);
          personalDrafts.delete('');if(input.value)personalDrafts.set(chat.id,input.value);
          extras?.room(chat.id,true);
          sessionStorage.setItem(personalActiveKey,chat.id);history.replaceState(null,'','#chat/'+encodeURIComponent(chat.id));
          refreshLinks();connectDocument();
        }
        operator.show(chat.id);
      }catch{if(shell.isConnected)status.textContent='대화 브라우저를 열 수 없습니다.'}
      finally{creatingBrowserRoom=false;if(shell.isConnected)updateControls()}
    };
    shell.addEventListener('studio:dispose',()=>operator?.dispose(),{once:true});
  }

  const thread = el('div', undefined, stage);
  thread.className = 'room-thread';
  thread.setAttribute('role','log');
  thread.setAttribute('aria-label','대화 기록');
  const body = el('div', undefined, thread);
  body.className = 'room-turns';
  const compose = el('div', undefined, stage);
  compose.className = 'room-compose';
  const greeting = el('h1','무엇을 도와드릴까요?',compose);
  const form = el('form', undefined, compose);
  form.className = 'input-group room-input';
  form.dataset.orientation = 'vertical';
  const input = el('textarea', undefined, form);
  input.value=personalDrafts.get(chat?.id||'')||'';
  input.rows = 1;
  input.maxLength = 10000;
  input.placeholder = '무엇이든 물어보세요';
  input.setAttribute('aria-label','메시지');
  const footer = el('div', undefined, form);
  footer.dataset.align = 'block-end';
  footer.className = 'room-input-tools';
  const options = roomButton(footer, '옵션', 'plus');
  options.setAttribute('aria-expanded','false');
  options.setAttribute('aria-controls','personal-options');
  const mode = el('small', '', footer);
  mode.className='room-mode';
  const menu = el('div', undefined, form);
  menu.id = 'personal-options';
  menu.className = 'compose-menu';
  menu.hidden = true;
  function menuOpen(open) { menu.hidden = !open; options.setAttribute('aria-expanded', String(open)) }
  options.onclick = () => menuOpen(menu.hidden);
  menu.onkeydown = e => {if(e.key==='Escape'){menuOpen(false);options.focus();}};
  const roleLabel = el('label', '담당 에이전트', menu);
  roleLabel.className = 'room-role';
  const roles = el('select', undefined, roleLabel);
  roles.className = 'select';
  roles.setAttribute('aria-label','대화 담당');
  roles.title = '대화 담당';
  const base = el('optgroup', undefined, roles);
  base.label = '작업 유형';
  function option(group, value, label, problem) {
    const o = el('option', label + (problem ? ' · ' + problem : ''), group);
    o.value = value;
    o.disabled = !!problem;
  }
  const provider = account.providers.OpenAI;
  const codexProblem = catalog.engines['Codex CLI'] || (provider?.method === 'env' && !provider.present ? '서버 인증 환경 변수 미설정' : '');
  for (const role of ['자동','일반','개발','문서 작성','웹 조사','상품 비교']) option(base,role,role === '자동' ? '자동 선택' : role,codexProblem);
  const personalAgents = catalog.agents.filter(agent => agent.type==='dialogue' && !agent.system);
  if(personalAgents.length){
    const custom = el('optgroup', undefined, roles);
    custom.label = '개인 대화 에이전트';
    for (const agent of personalAgents) option(custom,'agent/'+agent.id,agent.name+' · '+agent.engine,agent.chatProblem);
  }
  const workers=catalog.agents.filter(agent=>agent.type==='worker' && !agent.system);
  if(workers.length){
    const group=el('optgroup',undefined,roles);
    group.label='작업 에이전트';
    for(const agent of workers)option(group,'agent/'+agent.id,agent.name+' · '+agent.engine,agent.chatProblem);
  }
  if (chat && !Array.from(roles.options).some(o => o.value === chat.role)) {
    option(roles,'','담당을 다시 선택하세요',true);
    roles.value = '';
  } else roles.value = chat?.role || Array.from(roles.options).find(o => !o.disabled)?.value || '';
  const roleHelp=el('small', '자동 선택에서는 작업 유형이 바뀌어도 같은 대화를 이어갑니다. 담당을 직접 변경하면 새 세션에서 답합니다.', menu);
  roleHelp.className='personal-role-help';
  function connectDocument() {
    openDocument = roomDocument(shell, chat.id, options);
    for (const [name,pane] of [['문서 열기','notes'],['참고 주소 열기','browser']]) {
      const b = roomButton(menu,name,pane==='notes'?'notebook-pen':'globe');
      b.onclick = () => {menuOpen(false);openDocument(null,pane).catch(error=>{status.textContent=error.message})};
    }
    const previous = localStorage.getItem('gongbang-personal-pane-'+chat.id);
    if(previous==='notes'||previous==='browser')openDocument(null,previous).catch(error=>{status.textContent=error.message});
  }
  if (chat && !chat.local) connectDocument();
  const send = roomButton(footer, '메시지 보내기', 'arrow-up', true);
  const extras=window.ChatComposer?.mount(input,footer,{scope:'personal',room:chat?.id,change:updateControls,
    attachMenu:menu,closeMenu:()=>menuOpen(false)});
  shell.addEventListener('studio:dispose',()=>extras?.dispose(),{once:true});
  send.type = 'submit';
  send.classList.add('room-send');
  const chips = el('div', undefined, compose);
  chips.className = 'room-suggestions';
  for (const [role, icon, label, prompt] of [
    ['문서 작성','notebook-pen','신청서 작성','개발 동아리 신청서 초안을 만들어줘. '],
    ['웹 조사','globe','웹 검색','다음 주제를 조사해줘. '],
    ['상품 비교','shopping-bag','상품 비교','다음 조건에 맞는 상품을 비교해줘. ']
  ]) {
    const b = roomButton(chips,label,icon);
    b.disabled = !!codexProblem;
    b.onclick = async () => {
      roles.value=role;
      if (chat) await roles.onchange();
      menuOpen(false); input.value=prompt; input.oninput(); input.focus();
    };
  }
  const status = el('p', '', compose);
  status.className = 'room-status';
  status.setAttribute('role','status');
  let busy = false, savingRole = false;
  const showContent = hasTurns => {
    stage.classList.toggle('empty',!hasTurns);
    greeting.hidden = chips.hidden = !!hasTurns;
    thread.hidden = !hasTurns;
  };
  function updateControls() {
    const unavailable = !roles.selectedOptions[0] || roles.selectedOptions[0].disabled;
    input.disabled = unavailable;
    roles.disabled = creatingBrowserRoom || savingRole || (busy && (!chat || chat.local));
    mode.textContent = roles.selectedOptions[0]?.textContent || '';
    send.disabled = creatingBrowserRoom || busy || savingRole || unavailable || extras?.uploading || (!input.value.trim()&&!extras?.hasFiles);
    if(browserButton)browserButton.disabled=creatingBrowserRoom||!!chat?.local;
    if (unavailable) status.textContent = '사용 가능한 대화 담당을 선택하세요.';
    form.setAttribute('aria-busy',String(busy));
  }
  input.oninput = () => {
    if(input.value)personalDrafts.set(chat?.id||'',input.value);else personalDrafts.delete(chat?.id||'');
    input.style.height = 'auto';
    input.style.height = Math.min(160,input.scrollHeight) + 'px';
    updateControls();
  };
  input.onkeydown = event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      if (!send.disabled) form.requestSubmit();
    }
  };
  roles.onchange = async () => {
    menuOpen(false);
    status.textContent = '';
    if (!chat || chat.local) { if(chat)chat.role=roles.value;updateControls();return }
    savingRole = true; updateControls();
    try {
      chat.role = (await api('/api/chats/'+chat.id+'/role',{role:roles.value})).role;
      status.textContent = '다음 답변부터 '+roles.selectedOptions[0].textContent+' 담당이 새 세션에서 답합니다.';
    }
    catch (error) { roles.value=chat.role; status.textContent=error.message }
    finally { savingRole=false; updateControls() }
  };
  function line(role, text, responder,meta,confirmed=true) {
    const row = el('article', undefined, body);
    row.className = 'room-turn '+(role==='user'?'user-turn':'agent-turn');
    row.setAttribute('aria-label',role==='user'?'나':'공방');
    if (role !== 'user') {
      const byline = el('div',undefined,row);
      byline.className='room-byline';
      el('i', undefined, byline).setAttribute('aria-hidden','true');
      byline.append(responder ? [responder.automatic ? '자동 선택' : null,responder.name,responder.engine].filter(Boolean).join(' · ') : '공방');
    }
    const message = el('div',undefined,row);
    message.className='room-message';
    if (role==='user') {message.textContent=text;window.ChatComposer?.badges(row,meta,'personal',confirmed?chat?.id:null)}
    else {
      appendReplyLinks(message,text);
      const add=roomButton(row,'문서에 추가','notebook-pen');
      add.onclick=()=>openDocument(text).catch(error=>{status.textContent=error.message});
    }
    thread.scrollTop=thread.scrollHeight;
    return row;
  }
  input.disabled = roles.disabled = send.disabled = true;
  function typingBubble(){
    const row=el('article',undefined,body);row.className='room-turn room-typing';
    const dots=el('span',undefined,row);dots.className='typing-dots';dots.setAttribute('role','status');
    dots.setAttribute('aria-label','공방이 답변을 작성하는 중');
    for(let i=0;i<3;i++)el('i',undefined,dots).setAttribute('aria-hidden','true');
    thread.scrollTop=thread.scrollHeight;
    return row;
  }
  const retry=el('button','답변 다시 요청',compose);retry.type='button';retry.hidden=true;
  let currentTurn=null,timer,revision=0,drawn='',disposed=false,submitting=false,rejection='';
  const alive=()=>!disposed&&shell.isConnected;
  const endpoint=()=>'/api/chats/'+encodeURIComponent(chat.id)+'/turns';
  function visibilityChanged(){
    ++revision;clearTimeout(timer);
    if(!document.hidden&&!submitting&&chat && (!chat.local || personalOutbox(chat.id)))refresh(personalOutbox(chat.id));
  }
  document.addEventListener('visibilitychange',visibilityChanged);
  shell.addEventListener('studio:dispose',()=>{
    disposed=true;++revision;clearTimeout(timer);document.removeEventListener('visibilitychange',visibilityChanged);
  },{once:true});
  function remember(request){sessionStorage.setItem(personalOutboxKey(chat.id),JSON.stringify(request));}
  function clearSent(token){
    if(personalOutbox(chat.id)?.requestId===token)sessionStorage.removeItem(personalOutboxKey(chat.id));
  }
  async function refresh(unacknowledged=null){
    if(!alive()||!chat||document.hidden)return;
    clearTimeout(timer);
    const stamp=++revision;
    try{
      const state=await api(endpoint());
      if(!alive()||stamp!==revision)return;
      const rows=state.messages;
      const lastUser=rows.findLastIndex(row=>row[0]==='user');
      extras?.hydrate(rows[lastUser]?.[3]||state.messageExtras?.find(m=>m.index===lastUser));
      const turn=state.turn;
      if(chat.local){chat.local=false;connectDocument();}
      operator?.check(chat.id);
      if(chat.title!==state.title){chat.title=state.title;refreshLinks();}
      if(!savingRole && state.role!==chat.role){chat.role=state.role;roles.value=state.role;}
      currentTurn=turn;
      if(turn)clearSent(turn.requestId);
      if(unacknowledged && turn?.requestId===unacknowledged.requestId && input.value===unacknowledged.text){
        if(extras?.hasFiles && JSON.stringify(extras.snapshot().attachments)===JSON.stringify(unacknowledged.meta?.attachments))extras.take();
        input.value='';input.oninput();
      }
      busy=submitting||['running','queued'].includes(turn?.status);
      const signature=JSON.stringify([rows.length,turn?.requestId,turn?.status]);
      if(signature!==drawn){
        const follow=!body.children.length || thread.scrollHeight-thread.scrollTop-thread.clientHeight<45;
        const reading=thread.scrollTop;
        body.replaceChildren();showContent(rows.length>0);
        for(const [index,[role,text,responder,meta]] of rows.entries())line(role,text,responder,meta||state.messageExtras?.find(m=>m.index===index));
        if(busy)typingBubble();
        if(!follow)thread.scrollTop=reading;
        drawn=signature;
      }
      status.textContent=rejection||turn?.error||'';
      retry.hidden=turn?.status!=='failed';
      updateControls();
      if(busy&&!document.hidden)timer=setTimeout(refresh,800);
    }catch(error){
      if(!alive()||stamp!==revision)return;
      if(chat.local && unacknowledged)return;
      status.textContent=error.message;
      timer=setTimeout(refresh,2200);
    }
  }
  async function submit(request){
    rejection='';submitting=busy=true;updateControls();retry.hidden=true;
    ++revision;clearTimeout(timer);
    try{
      const {meta,...payload}=request;
      await api(endpoint(),{...payload,...window.ChatComposer?.fields(meta)});
      clearSent(request.requestId);
      if(!alive())return;
      submitting=false;await refresh();
    }catch(error){
      const rejected=error.code==='sensitive_input';
      if(rejected)clearSent(request.requestId);
      if(!alive())return;
      submitting=busy=false;
      if(rejected){
        ++revision;clearTimeout(timer);
        rejection=sensitiveInputNotice;status.textContent=rejection;
        body.querySelector('.room-typing')?.remove();
        body.querySelector('[data-unacknowledged]')?.remove();
        if(input.value===request.text)input.value='';
        if(chat.local){
          personalDrafts.delete(chat.id);
          window.ChatComposer?.clear('personal',chat.id);extras?.room('');
          chats.splice(chats.indexOf(chat),1);
          sessionStorage.removeItem(personalActiveKey);
          history.replaceState(null,'','#chat');
          chat=null;refreshLinks();
        }
        showContent(body.children.length>0);input.oninput();
        return;
      }
      // A missing acknowledgment can also mean that the server already accepted this token.
      status.textContent=error.message;
      if(!input.value){input.value=request.text;if(!extras?.hasFiles)extras?.restore(request.meta)}
      body.querySelector('.room-typing')?.remove();
      const optimistic=body.querySelector('[data-unacknowledged]');optimistic?.remove();
      showContent(body.children.length>0);input.oninput();
      refresh(request).then(()=>{if(alive()&&personalOutbox(chat.id)?.requestId===request.requestId)status.textContent=error.message;});
    }
  }
  function pendingLine(request){
    showContent(true);
    if(!request.retry)line('user',request.text,null,request.meta,false).dataset.unacknowledged='true';
    body.querySelector('.room-typing')?.remove();typingBubble();
    drawn='';status.textContent='';
  }
  retry.onclick=()=>{
    if(!currentTurn||busy)return;
    const request={requestId:currentTurn.requestId,text:currentTurn.text,retry:true};
    remember(request);pendingLine(request);submit(request);
  };
  form.onsubmit=event=>{
    event.preventDefault();
    if(send.disabled)return;
    const text=input.value,role=roles.value;
    if(!chat){
      personalDrafts.delete('');
      chat={id:crypto.randomUUID().replaceAll('-',''),role,title:'새 대화',local:true};
      extras?.room(chat.id,true);
      chats.unshift(chat);
      sessionStorage.setItem(personalActiveKey,chat.id);
      history.replaceState(null,'','#chat/'+encodeURIComponent(chat.id));refreshLinks();
    }
    const prior=personalOutbox(chat.id);
    const meta=extras?.take();
    const same=prior?.text===text&&JSON.stringify(prior?.meta)===JSON.stringify(meta);
    const request={requestId:same?prior.requestId:crypto.randomUUID(),text,expectedRole:role,meta};
    if(chat.local)request.createRole=role;
    remember(request);pendingLine(request);
    input.value='';input.oninput();submit(request);
  };
  if(chat){
    const unsent=personalOutbox(chat.id);
    if(unsent){pendingLine(unsent);await submit(unsent);}
    else await refresh();
  }else{showContent(false);updateControls();}
}
