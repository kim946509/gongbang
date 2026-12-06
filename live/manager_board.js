/* Shared view of work delegated from all conversations with the representative. */
window.mountOfficeWorkboard = function(host) {
  const strip = el('div',undefined,host);
  strip.className = 'hq-view-switch';
  strip.setAttribute('role','group');
  strip.setAttribute('aria-label','본부 보기');
  const officeButton = el('button','사무실',strip);
  const boardButton = el('button','업무 현황',strip);
  const office = el('div',undefined,host);
  const board = el('section',undefined,host);
  board.className = 'hq-workboard';
  board.setAttribute('aria-label','전체 대화의 업무 현황');
  const feedback = el('p',undefined,board);
  feedback.setAttribute('role','status');
  const list = el('div',undefined,board);
  const ongoing = new Set(['running','applying','awaiting_confirmation']);
  const states = {running:'진행 중',applying:'적용 중',awaiting_confirmation:'승인 대기',completed:'완료',
    declined:'거절',failed:'실패',interrupted:'중단',delegated:'작업 중',result:'보고 완료',error:'실패',
    peer_request:'협업 중',peer_reply:'동료 보고 완료'};
  let disposed = false, viewing = false, timer, version = 0, previous;
  let activityTimer, cursor=null, feed=[];
  async function follow(stamp) {
    if (stamp!==version || disposed || viewing || document.hidden || host.hidden) return;
    let delay=2400;
    try {
      const batch=await api('/api/manager/activity'+(cursor===null?'':'/'+cursor));
      if (disposed || stamp!==version) return;
      if (cursor!==null && batch.cursor<cursor) feed=[];
      cursor=batch.cursor;
      if (batch.events.length) {
        const combined=feed.concat(batch.events);
        const recent=new Map();
        for (const event of combined) {
          recent.delete(event.runId);
          recent.set(event.runId,event.status);
        }
        const keep=new Set([...recent.keys()].slice(-12));
        feed=combined.filter(e=>ongoing.has(recent.get(e.runId)) || keep.has(e.runId));
        host.dispatchEvent(new Event('hq:activity'));
      }
      if (batch.events.length>=256) delay=100;
    } catch {
      // Preserve the last observed assignments while the authenticated gateway reconnects.
    }
    if (!disposed && stamp===version) activityTimer=setTimeout(()=>follow(stamp),delay);
  }
  function draw(rows) {
    const focused = document.activeElement;
    const href = list.contains(focused) ? focused.getAttribute('href') : null;
    list.replaceChildren();
    for (const active of [true,false]) {
      const items = rows.filter(row=>ongoing.has(row.status)===active);
      if (!items.length) continue;
      const section = el('section',undefined,list);
      el('h2',active?'진행 중인 업무':'최근 업무',section);
      for (const row of items) {
        const card = el('a',undefined,section);
        card.className = 'hq-work';
        card.href = '#manager/'+encodeURIComponent(row.session)+'/'+encodeURIComponent(row.id);
        card.onclick = e=>{
          if (!e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey && location.hash===card.hash) {
            e.preventDefault();
            window.dispatchEvent(new HashChangeEvent('hashchange'));
          }
        };
        el('strong',row.question,card);
        el('span',states[row.status] || row.status,card).className = 'hq-status';
        if (row.staff.length) {
          const people = el('ul',undefined,card);
          for (const actor of row.staff) el('li',actor.name+' · '+(states[actor.state] || actor.state),people);
        }
        if (href===card.getAttribute('href')) card.focus({preventScroll:true});
      }
    }
  }
  async function refresh(stamp) {
    if (stamp!==version || disposed || !viewing || document.hidden || host.hidden) return;
    try {
      const {work} = await api('/api/manager/work');
      if (stamp!==version || disposed) return;
      feedback.textContent = work.length?'':'대표에게 요청하면 이곳에 업무가 표시됩니다.';
      const current = JSON.stringify(work);
      if (previous!==current) {draw(work);previous=current}
    } catch(e) {
      if (stamp!==version || disposed) return;
      feedback.textContent = e.message || '업무 현황을 불러오지 못했습니다.';
    }
    if (!disposed && stamp===version && viewing) timer=setTimeout(()=>refresh(stamp),2500);
  }
  function reload() {
    clearTimeout(timer);clearTimeout(activityTimer);
    ++version;
    if (viewing) refresh(version);else follow(version);
  }
  function choose(show) {
    board.hidden=!show; office.hidden=show; viewing=show;
    officeButton.setAttribute('aria-pressed',String(!show));
    boardButton.setAttribute('aria-pressed',String(show));
    if (show && previous===undefined) feedback.textContent='업무를 불러오는 중…';
    reload();
  }
  officeButton.type=boardButton.type='button';
  officeButton.onclick=()=>choose(false);boardButton.onclick=()=>choose(true);
  const observer=new MutationObserver(reload);
  observer.observe(host,{attributes:true,attributeFilter:['hidden']});
  document.addEventListener('visibilitychange',reload);
  choose(false);
  return {office,events:()=>feed,dispose(){
    disposed=true;clearTimeout(timer);clearTimeout(activityTimer);observer.disconnect();
    document.removeEventListener('visibilitychange',reload);
  }};
};
