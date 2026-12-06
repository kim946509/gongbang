// ttyd owns shell input and scrollback. Only the owner gateway may return a stream mount.
(() => {
  const mounts = new WeakMap();
  function add(parent, tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    parent.append(node);
    return node;
  }

  window.renderTerminal = function renderTerminal(host, project, element) {
    mounts.get(element)?.();
    const hostId = typeof host === 'string' ? host : host?.id;
    const name = typeof project === 'string' ? project : project?.name;
    if (!['mac', 'mini', 'group'].includes(hostId) || typeof name !== 'string' ||
        !name || name === '.' || name === '..' || /[/\\\u0000-\u001f]/.test(name)) {
      element.textContent = '터미널을 열 프로젝트를 선택하세요.';
      return;
    }
    const endpoint = '/api/terminal/' + encodeURIComponent(hostId) + '/' + encodeURIComponent(name);
    const surface = document.createElement('section');
    surface.className = 'interactive-terminal';
    surface.setAttribute('aria-label', '프로젝트 터미널');
    element.replaceChildren(surface);
    const bar = add(surface, 'div');
    bar.className = 'terminal-controls';
    const message = add(bar, 'span');
    message.setAttribute('role', 'status');
    const refresh = add(bar, 'button', '상태 다시 확인');
    refresh.type = 'button';
    const expand = add(bar, 'button', '전체 화면');
    expand.type = 'button';
    expand.setAttribute('aria-pressed','false');
    const end = add(bar, 'button', '세션 종료');
    end.type = 'button';
    end.hidden = true;
    const tab = add(bar, 'a', '새 탭에서 열기 ↗');
    tab.target = '_blank';
    tab.rel = 'noopener noreferrer';
    tab.hidden = true;
    const sync = add(surface,'details');
    sync.hidden = true;
    const syncSummary = add(sync,'summary');
    const syncDetail = add(sync,'ul');
    const entry = add(surface, 'div');
    entry.className = 'terminal-access';
    const mini = hostId === 'mini';
    const mail = add(entry, 'button', '이메일로 확인 코드 받기');
    mail.type = 'button';mail.className='terminal-mail-action';
    const received = add(entry,'button','이미 받은 코드 입력');
    received.type='button';
    const form = add(entry, 'form');
    form.style.cssText = 'display:flex;align-items:center;flex-wrap:wrap;gap:6px;max-width:100%;margin:0';
    const label = add(form, 'label', '이메일 확인 코드 (6자리) ');
    label.style.margin = '0';
    const code = add(label, 'input');
    code.type = 'password';
    code.inputMode = 'numeric';
    code.pattern = '[0-9]{6}';
    code.maxLength = 6;
    code.required = true;
    code.autocomplete = 'one-time-code';
    code.enterKeyHint = 'go';
    code.style.cssText = 'width:8ch;min-width:7em;display:inline-block;margin:0;font-size:16px';
    const start = add(form, 'button', '터미널 열기');
    start.type = 'submit';
    if(mini)add(entry,'small','미니 PC 임시 사본 · 최대 15분');
    let current = null, frame = null, mount = '', readiness, expiry, generation = 0, disposed = false;
    let mailed = false, sendingMail = false, retryAt = 0, retryTimer;
    const mailKey = 'gongbang-terminal-email-retry:' + endpoint;
    try {
      const stored = Number(sessionStorage.getItem(mailKey));
      if (stored > Date.now()) { retryAt = stored; mailed = true; }
      else sessionStorage.removeItem(mailKey);
    } catch { /* Storage can be unavailable in private browsers. */ }
    const mounted = () => !disposed && surface.parentNode === element && surface.isConnected;
    const live = ticket => mounted() && ticket === generation;

    let focusTarget, frameDoc, fallback=false, wasNative=false;
    const nativeFull=()=>document.fullscreenElement===surface;
    function fullState() {
      const active=nativeFull()||fallback;
      expand.textContent=active?'전체 화면 종료':'전체 화면';
      expand.setAttribute('aria-pressed',String(active));
    }
    function refocus(){
      if(!mounted())return;
      if(frame && !frame.inert){
        const input=frame.contentDocument?.querySelector('.xterm-helper-textarea');
        (input||frame).focus({preventScroll:true});
      }else if(focusTarget?.isConnected && !focusTarget.disabled && focusTarget.getClientRects().length){
        focusTarget.focus({preventScroll:true});
      }else expand.focus({preventScroll:true});
    }
    function fallbackMode(active){
      fallback=active;surface.classList.toggle('terminal-expanded',active);
      if(active && surface.showPopover){
        surface.setAttribute('popover','manual');
        try{surface.showPopover()}catch{surface.removeAttribute('popover')}
      }else if(surface.hasAttribute('popover')){
        surface.hidePopover();surface.removeAttribute('popover');
      }
      fullState();
    }
    function escape(event){
      if(event.key!=='Escape'||!fallback)return;
      event.preventDefault();event.stopPropagation();fallbackMode(false);refocus();
    }
    expand.onpointerdown=()=>{focusTarget=surface.contains(document.activeElement)?document.activeElement:null};
    expand.onclick=async()=>{
      if(expand.disabled)return;
      expand.disabled=true;
      try{
        if(fallback)fallbackMode(false);
        else if(nativeFull())await document.exitFullscreen();
        else if(surface.requestFullscreen && document.fullscreenEnabled){
          try{await surface.requestFullscreen()}catch{if(mounted())fallbackMode(true)}
        }else fallbackMode(true);
      }finally{expand.disabled=false;if(mounted()){fullState();refocus()}}
    };
    function nativeChanged(){
      const was=wasNative;wasNative=nativeFull();fullState();
      if(was&&!wasNative&&mounted())refocus();
    }
    document.addEventListener('fullscreenchange',nativeChanged);
    document.addEventListener('keydown',escape,true);

    function clearFrame() {
      frameDoc?.removeEventListener('keydown',escape,true);frameDoc=null;
      clearTimeout(readiness);
      clearTimeout(expiry);
      if (frame) { frame.onload = frame.onerror = null; frame.remove(); frame = null; }
      mount = '';
      tab.hidden = true;
      end.hidden = true;
      tab.removeAttribute('href');
    }
    function showSync(state) {
      const report=state?.sync;
      sync.hidden=mini || !report;
      syncDetail.replaceChildren();
      if(sync.hidden)return;
      const conflicts=Array.isArray(report.conflicts)?report.conflicts:[];
      const count=value=>Number.isInteger(value)&&value>=0?value:0;
      syncSummary.textContent='원본 반영 상태 · 저장 '+count(report.saved)+'개 · 대기 '+count(report.pending)+'개 · 충돌 '+conflicts.length+'개';
      for(const path of conflicts)add(syncDetail,'li',String(path));
      if(state.partial)add(syncDetail,'li','이 작업 공간에는 일부 소스만 포함되어 있습니다.');
      sync.open=Boolean(conflicts.length);
    }
    function dispose() {
      disposed = true;
      document.removeEventListener('fullscreenchange',nativeChanged);
      document.removeEventListener('keydown',escape,true);
      if(nativeFull())document.exitFullscreen().catch(()=>{});
      if(fallback)fallbackMode(false);
      generation++;
      code.value = '';
      clearTimeout(retryTimer);
      clearFrame();
      showSync(null);
      surface.replaceChildren();
      element.removeEventListener('studio:dispose', dispose);
      mounts.delete(element);
    }
    mounts.set(element, dispose);
    element.addEventListener('studio:dispose', dispose, {once:true});

    function fail(text) {
      clearFrame();
      showSync(null);
      current = null;
      code.value = '';
      entry.hidden = true;
      message.textContent = text;
      refresh.disabled = false;
    }

    function usableMount(state) {
      return state.active === true && typeof state.ttyd === 'string' &&
        /^\/terminal-stream\/gb-[a-f0-9]{24}\/$/.test(state.ttyd) &&
        state.ttyd === state.ttyd.trim() && Number.isFinite(state.expiresAt) && state.expiresAt * 1000 > Date.now();
    }

    function attach(state, ticket) {
      if (!usableMount(state)) { fail('연결 주소 또는 세션 만료 시각을 확인할 수 없습니다. 상태를 다시 확인하세요.'); return; }
      current = null;
      showSync(state);
      start.disabled = true;
      entry.hidden = true;
      message.textContent = '대화형 터미널을 연결하는 중…';
      const page = add(surface, 'iframe');
      frame = page;
      mount = state.ttyd;
      page.className = 'terminal-viewport';
      page.title = name + ' 대화형 터미널';
      page.referrerPolicy = 'no-referrer';
      page.allowFullscreen = true;
      page.tabIndex = -1;
      page.inert = true;
      const valid = () => live(ticket) && frame === page;
      const reconnect = async reason=>{
        if(!valid())return;
        const next=generation+1;
        await check();
        if(live(next)&&current?.active)message.textContent=reason;
      };
      end.hidden = false;
      end.disabled = false;
      end.onclick = async () => {
        if (!valid() || end.disabled) return;
        end.disabled = true;
        try {
          await api(endpoint, {action:'close', session:state.ttyd.split('/')[2]});
          if (valid()) await check();
        } catch (error) {
          if (valid()) { message.textContent = error.message; end.disabled = false; }
        }
      };
      const expire = () => {
        if (valid()) check();
      };
      expiry = setTimeout(expire, Math.min((mini ? 15 : 240) * 60 * 1000, state.expiresAt * 1000 - Date.now()));
      page.onload = () => {
        if (!valid()) return;
        try {
          const doc = page.contentDocument;
          if (!doc || doc.contentType === 'application/json') {
            reconnect('연결이 거부되었습니다. 다시 연결하세요.');
            return;
          }
          frameDoc?.removeEventListener('keydown',escape,true);
          frameDoc=doc;doc.addEventListener('keydown',escape,true);
          const deadline = Date.now() + 12000;
          function ready() {
            if (!valid()) return;
            try {
              if (page.contentDocument !== doc) return;
              const term = doc.defaultView?.term, buffer = term?.buffer?.active;
              let output = false;
              if (buffer) for (let row = 0; row < term.rows && !output; row++) {
                output = Boolean(buffer.getLine(buffer.viewportY + row)?.translateToString(true).trim());
              }
              if (output) {
                page.inert = false;
                page.tabIndex = 0;
                const until = new Date(state.expiresAt * 1000).toLocaleTimeString('ko-KR', {hour:'2-digit',minute:'2-digit'});
                message.textContent = '연결됨 · ' + until + ' 종료';
                tab.href = state.ttyd;
                tab.hidden = false;
              } else if (Date.now() >= deadline) {
                // Some ttyd releases don't expose window.term. The input and output
                // still belong to xterm; leave the viewport usable and report uncertainty.
                if (doc.querySelector('.xterm-helper-textarea')) {
                  page.inert = false;
                  page.tabIndex = 0;
                  message.textContent = '터미널 화면이 열렸습니다. 셸 응답을 기다리고 있습니다.';
                } else reconnect('터미널 화면을 열 수 없습니다. 다시 연결하세요.');
              } else readiness = setTimeout(ready, 100);
            } catch { reconnect('터미널 화면에 접근할 수 없습니다. 다시 연결하세요.'); }
          }
          ready();
        } catch { reconnect('터미널 화면에 접근할 수 없습니다. 다시 연결하세요.'); }
      };
      page.onerror = () => reconnect('터미널 화면을 열 수 없습니다. 다시 연결하세요.');
      page.src = state.ttyd;
    }

    function mailButton() {
      clearTimeout(retryTimer);
      const seconds = Math.ceil((retryAt - Date.now()) / 1000);
      mail.disabled = sendingMail || seconds > 0 || start.disabled && !start.hidden;
      mail.textContent = seconds > 0 ? '다시 받기 (' + seconds + '초)' :
        (mailed ? '이메일로 코드 다시 받기' : '이메일로 확인 코드 받기');
      if (seconds > 0 && !mail.hidden && !entry.hidden) retryTimer = setTimeout(mailButton, 1000);
    }
    function present(state) {
      if (state?.available !== true) { fail(state?.message || '이 프로젝트의 터미널을 사용할 수 없습니다.'); return; }
      if (state.active === true && !usableMount(state)) { fail('이 프로젝트의 터미널 연결이 만료되었거나 올바르지 않습니다.'); return; }
      current = state;
      showSync(state);
      const needsCode = state.active !== true && state.requiresCode !== false;
      mail.hidden = !needsCode;
      received.hidden = !needsCode || mailed;
      received.disabled = false;
      form.hidden = needsCode && !mailed;
      label.hidden = !needsCode;
      code.disabled = !needsCode || !mailed;
      start.hidden = form.hidden;
      start.disabled = form.hidden;
      start.textContent = state.active === true ? '기존 터미널에 연결' : '터미널 열기';
      message.textContent = state.active === true ? '연결 가능한 세션' :
        (state.message || (needsCode ? (mailed ? '확인 코드 입력' : '소유자 인증 필요') : '인증됨'));
      entry.hidden = false;
      mailButton();
    }
    received.onclick=()=>{
      if(!mounted() || !current || received.hidden || received.disabled || sendingMail)return;
      mailed=true;present(current);code.focus();
    };

    mail.onclick = async () => {
      if (!mounted() || !current || mail.hidden || mail.disabled || sendingMail) return;
      const state = current, ticket = ++generation;
      sendingMail = true;
      received.disabled = mail.disabled = refresh.disabled = start.disabled = code.disabled = true;
      code.value = '';
      message.textContent = '확인 코드를 보내는 중…';
      try {
        const result = await api(endpoint, {action:'email-code'});
        if (!live(ticket)) return;
        if (!result?.sent) throw Error();
        mailed = true;
        const delay = Number.isFinite(result.retryAfter) ? Math.max(0, result.retryAfter) : 60;
        retryAt = Date.now() + delay * 1000;
        try { sessionStorage.setItem(mailKey, String(retryAt)); } catch {}
        present(state);
        message.textContent = '확인 코드를 보냈습니다.';
        code.focus();
      } catch {
        if (live(ticket)) {
          present(state);
          message.textContent = '확인 코드를 보내지 못했습니다. 잠시 후 다시 시도하세요.';
        }
      } finally {
        if (live(ticket)) { sendingMail = false; refresh.disabled = false; mailButton(); }
      }
    };

    async function check() {
      const ticket = ++generation;
      clearFrame();
      current = null;
      code.value = '';
      entry.hidden = true;
      refresh.disabled = true;
      message.textContent = '프로젝트 터미널 상태를 확인하는 중…';
      try {
        const state = await api(endpoint);
        if (live(ticket)) present(state);
      } catch (error) {
        if (live(ticket)) fail(error.message || '터미널 상태를 확인할 수 없습니다.');
      } finally {
        if (live(ticket)) refresh.disabled = false;
      }
    }
    form.onsubmit = async event => {
      event.preventDefault();
      if (!mounted() || !current || start.disabled) return;
      const state = current;
      const ticket = ++generation;
      if (state.active === true) { attach(state, ticket); return; }
      const body = {action:'open'};
      if (state.requiresCode !== false) {
        if (!mailed || !/^[0-9]{6}$/.test(code.value)) { code.reportValidity(); return; }
        body.code = code.value;
      }
      code.value = '';
      code.disabled = true;
      start.disabled = refresh.disabled = mail.disabled = true;
      message.textContent = '프로젝트 터미널을 시작하는 중…';
      try {
        const opened = await api(endpoint, body);
        if (!live(ticket)) return;
        if (opened?.available !== true || opened.active !== true) fail(opened?.message || '터미널을 시작하지 못했습니다.');
        else {
          mailed = false; retryAt = 0;
          clearTimeout(retryTimer);
          try { sessionStorage.removeItem(mailKey); } catch {}
          attach(opened, ticket);
        }
      } catch (error) {
        if (live(ticket)) {
          if (error.code === 'terminal_confirmation' && state.requiresCode === false) {
            mailed = false;
            await check();
            return;
          }
          // The gateway can set a valid grant before a project shell fails to start.
          // Re-read the authenticated state before asking for the same code again.
          if (state.requiresCode !== false && error.code !== 'terminal_confirmation') {
            const next = generation + 1;
            await check();
            if (live(next) && current?.active === false && current.requiresCode === false) {
              message.textContent = '브라우저 인증을 완료했습니다. 터미널을 다시 열어 주세요.';
            }
            return;
          }
          present(state);
          message.textContent = state.requiresCode !== false
            ? '터미널을 열지 못했습니다. 이메일 코드를 확인하거나 상태를 다시 확인하세요.'
            : (error.message || '터미널을 시작하지 못했습니다. 상태를 다시 확인하세요.');
        }
      } finally {
        if (live(ticket)) refresh.disabled = false;
      }
    };
    refresh.onclick = async () => {
      if(!frame)return check();
      if(refresh.disabled)return;
      const page=frame,ticket=generation;
      refresh.disabled=true;
      try{
        const state=await api(endpoint);
        if(!live(ticket)||frame!==page)return;
        if(state?.available===true && usableMount(state) && mount===state.ttyd){
          showSync(state);
        }else{
          ++generation;clearFrame();refresh.disabled=false;present(state);
        }
      }catch{
        if(live(ticket))message.textContent='터미널 상태를 확인하지 못했습니다. 다시 확인하세요.';
      }finally{if(live(ticket))refresh.disabled=false;}
    };
    return check();
  };
})();
