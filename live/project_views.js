(() => {
  'use strict';
  const labels = Object.freeze({
    files:'소스', readme:'README', terminal:'터미널', info:'정보', git:'Git', erd:'ERD', flow:'소스 흐름', architecture:'아키텍처',
    tests:'테스트', deploy:'배포', logs:'로그', monitoring:'모니터링', preview:'미리보기'
  });
  const path = (host, project) => '/api/project-views/' + encodeURIComponent(host) + '/' + encodeURIComponent(project);
  const load = (host, project) => api(path(host, project));
  const visible = (tab, state, defaultHidden = []) => state?.configured
    ? !state.hiddenTabs.includes(tab)
    : (tab === 'preview' && Boolean(state?.previewUrl || state?.devServices?.some(s=>s.url))) || !defaultHidden.includes(tab);
  const element = (name, text) => {
    const node = document.createElement(name);
    if (text !== undefined) node.textContent = text;
    return node;
  };

  function edit(parent, host, project, state, onSaved, eligibleTabs = Object.keys(labels), defaultHidden = [], addressOnly = false) {
    const dialog = element('dialog');
    dialog.className = 'project-view-settings';
    const heading = addressOnly ? '미리보기 주소 설정' : '프로젝트 탭 설정';
    dialog.setAttribute('aria-label', project + ' ' + heading);
    const form = element('form'), title = element('h2', heading);
    const fieldset = element('fieldset');
    fieldset.append(element('legend', '표시할 탭'));
    const options = element('div');
    options.className = 'project-view-options';
    fieldset.append(options);
    const checks = new Map();
    for (const tab of Object.keys(labels).filter(id => eligibleTabs.includes(id))) {
      const label = element('label'), input = element('input');
      input.type = 'checkbox';
      input.value = tab;
      label.append(input, document.createTextNode(labels[tab]));
      options.append(label);
      checks.set(tab, input);
    }
    const addressLabel = element('label', '미리보기 주소'), address = element('input');
    address.type = 'url';
    address.placeholder = 'https://';
    address.maxLength = 2048;
    address.autocomplete = 'off';
    addressLabel.className = 'project-view-address';
    addressLabel.append(address);
    const help = element('small', '이 브라우저에서 열 수 있는 개발 서버 주소를 입력하세요. 비워 두면 공방이 소스에서 미리보기를 만듭니다.');
    const status = element('p');
    status.setAttribute('role', 'status');
    const footer = element('div');
    footer.className = 'project-view-actions';
    const button = (text, type = 'button') => {
      const node = element('button', text);
      node.type = type;
      footer.append(node);
      return node;
    };
    const reset = button('기본값 복원'), refresh = button('최신 설정 불러오기');
    const cancel = button('취소'), save = button('저장', 'submit');
    save.classList.add('primary');
    refresh.hidden = true;
    reset.hidden = addressOnly;
    form.append(title, ...(addressOnly ? [addressLabel,help] : [fieldset]), status, footer);
    dialog.append(form);
    parent.append(dialog);
    const populate = draft => {
      for (const [tab, input] of checks) input.checked = visible(tab, draft, defaultHidden);
      address.value = draft?.previewUrl || '';
      address.setCustomValidity('');
    };
    let busy = false, resetAll = false, useDefaults = false;
    function setBusy(value) {
      busy = value;
      for (const node of [fieldset,address,reset,cancel,save,refresh]) node.disabled = value;
      form.setAttribute('aria-busy', String(value));
    }
    populate(state);
    reset.onclick = () => {
      resetAll = true;
      useDefaults = true;
      populate({previewUrl:state.previewUrl,devServices:state.devServices});
      status.textContent = '기본 설정을 적용하려면 저장하세요.';
    };
    function close() {
      dialog.close();
      dialog.remove();
    }
    cancel.onclick = close;
    dialog.addEventListener('cancel', e => { if (busy) e.preventDefault(); });
    dialog.addEventListener('close', () => dialog.remove(), {once:true});
    form.addEventListener('input', () => { resetAll = false; });
    address.oninput = () => address.setCustomValidity('');
    refresh.onclick = async () => {
      if (busy) return;
      setBusy(true);
      try {
        const latest = await load(host, project);
        if (!dialog.isConnected) return;
        state = latest;
        populate(state);
        resetAll = false;
        useDefaults = false;
        refresh.hidden = true;
        status.textContent = '최신 설정을 불러왔습니다.';
      } catch (error) {
        status.textContent = error.message || '설정을 불러올 수 없습니다.';
      } finally { setBusy(false); }
    };
    form.onsubmit = async event => {
      event.preventDefault();
      if (busy) return;
      const url = address.value.trim();
      if (addressOnly && url) {
        try {
          const parsed = new URL(url);
          if (!/^https?:\/\//i.test(url) || !['https:', 'http:'].includes(parsed.protocol) ||
              parsed.username || parsed.password || parsed.origin === location.origin ||
              /[\s\\]/u.test(url)) throw Error();
        } catch {
          address.setCustomValidity('공방과 다른 출처의 HTTP(S) 주소를 계정 정보 없이 입력하세요.');
          address.reportValidity();
          return;
        }
      }
      const hiddenTabs = Object.keys(labels).filter(tab => checks.has(tab) ?
        !checks.get(tab).checked : !visible(tab, useDefaults ? null : state, defaultHidden));
      setBusy(true);
      status.textContent = '저장 중…';
      let saved;
      try {
        const body = {revision:state.revision};
        if (addressOnly) body.previewUrl = url;
        else if (resetAll) body.resetTabs = true;
        else body.hiddenTabs = hiddenTabs;
        saved = await api(path(host, project), body);
      } catch (error) {
        status.textContent = error.message || '저장하지 못했습니다.';
        refresh.hidden = false;
        return;
      } finally { setBusy(false); }
      if (!dialog.isConnected) return;
      close();
      if (onSaved) await onSaved(saved);
    };
    dialog.showModal();
    return dialog;
  }
  window.ProjectViews = Object.freeze({load, visible, edit, editAddress:(parent,host,project,state,onSaved)=>
    edit(parent,host,project,state,onSaved,[],[],true)});
})();
