window.renderDeploymentRules = function renderDeploymentRules(area, spec, {expanded=false}={}) {
  const group = el('details',undefined,area);
  group.className='deployment-rules';
  group.open=expanded;
  el('summary','스테이징 · 운영 배포 규칙',group);
  const form = el('form',undefined,group);
  function input(label, type, options) {
    const wrap = el('label',label,form);
    const node = el(type,undefined,wrap);
    for (const [value, title] of options || []) el('option',title,node).value=value;
    return node;
  }
  const environment = input('배포 환경','select',[['staging','스테이징'],['production','운영']]);
  const availableHosts = spec.availableHosts || hostNames;
  const target = input('배포 호스트','select',Object.entries(availableHosts));
  const branch = input('대상 브랜치','input');
  branch.required=true;
  const resource = input('연결 자원','select', [['none','없음'],...(spec.framework==='web'?[]:[['postgres','환경 전용 PostgreSQL DB']])]);
  const cache = input('캐시','select',[['none','없음'],...(spec.framework==='web'?[]:[['redis','환경 전용 Redis']])]);
  const trigger = input('배포 방식','select',[['push','테스트 통과 후 자동 배포'],['manual','수동 배포 요청 PR 병합 시']]);
  const paths = input('변경 경로 필터 · 한 줄에 하나','textarea');
  paths.placeholder='src/**'; paths.rows=2;
  const references=el('section',undefined,form);references.className='credential-refs';
  el('h3','자격 증명 참조',references);
  const names=el('ul',undefined,references);
  el('p','규칙 저장은 GitHub 검토 PR을 만듭니다. 새 환경을 준비할 때 전용 자원과 배포 브랜치를 생성합니다.',form);
  const feedback = el('p','',group); feedback.setAttribute('role','status');
  const output = el('pre','',group);
  const linkBox = el('div',undefined,group);
  function showLink(value) {
    linkBox.replaceChildren();
    if (!value) return;
    const url=new URL(value);
    if(url.origin!=='https://github.com')return;
    const link=el('a','GitHub에서 PR 열기 ↗',linkBox);
    link.href=url.href;link.target='_blank';link.rel='noopener noreferrer';
  }
  let specs = spec.environments || {};
  const endpoint='/api/operations/'+encodeURIComponent(spec.name);
  function populate() {
    const name=environment.value, cfg=specs[name];
    target.querySelector('option[data-unavailable]')?.remove();
    if (cfg && !Object.hasOwn(availableHosts,cfg.target)) {
      const previous = el('option',(hostNames[cfg.target] || cfg.target)+' · 연결 미설정',target);
      previous.value = cfg.target;
      previous.dataset.unavailable = 'true';
    }
    target.value=cfg?.target || (Object.hasOwn(availableHosts,spec.target) ? spec.target : 'mac');
    branch.value=cfg?.branch || (name==='production'?'main':'staging');
    resource.value=cfg?.resource || spec.resource; cache.value=cfg?.cache || (cfg?'none':spec.cache) || 'none'; trigger.value=cfg?.trigger || 'push';
    paths.value=(cfg?.paths||[]).join('\n');
    names.replaceChildren();
    if(cfg?.phase==='prepared'){
      el('li',spec.repository+' · 읽기 전용 배포 키',names);
      if(cfg.resource==='postgres')el('li','PostgreSQL · 환경 전용 데이터베이스 계정',names);
      if(cfg.cache==='redis')el('li','Redis · 환경 전용 캐시 계정',names);
    }else el('li','환경을 준비하면 이 호스트에 전용 자격 증명을 생성합니다.',names);
    for(const node of [target,branch,resource,cache])node.disabled=Boolean(cfg);
    paths.disabled=trigger.value==='manual'; manual.hidden=!cfg || trigger.value!=='manual';
    inspect.hidden=probe.hidden=!cfg; output.textContent=''; feedback.textContent='';
    const unavailable = cfg && !Object.hasOwn(availableHosts,cfg.target);
    save.disabled = manual.disabled = inspect.disabled = probe.disabled = Boolean(unavailable);
    if (unavailable) feedback.textContent='등록된 배포 호스트의 SSH 별칭을 설정하세요.';
    showLink(cfg?.prUrl);
  }
  let busy=false;
  async function perform(action) {
    if(busy)return;
    busy=true;
    const body={environment:environment.value,target:target.value,branch:branch.value.trim(),resource:resource.value,cache:cache.value,
      trigger:trigger.value,paths:paths.value.split('\n').map(s=>s.trim()).filter(Boolean)};
    for(const control of form.elements) control.disabled=true;
    feedback.textContent='처리 중…';
    try {
      const result = await api(endpoint+'/'+action,body);
      specs=(await api(endpoint)).environments || {};
      for(const control of form.elements) control.disabled=false;
      populate();
      feedback.textContent=result.message || (result.status===undefined?'조회 완료':String(result.status));
      if(result.prUrl)showLink(result.prUrl);
      output.textContent=[result.revision,result.health,result.detail,result.text].filter(Boolean).join('\n');
    } catch(error) {
      for(const control of form.elements) control.disabled=false;
      const cfg=specs[environment.value];
      for(const node of [target,branch,resource,cache])node.disabled=Boolean(cfg);
      paths.disabled=trigger.value==='manual';
      feedback.textContent=error.message;
    } finally {busy=false;}
  }
  const save=el('button','배포 규칙 PR 만들기',form); save.type='submit';
  form.onsubmit=event=>{event.preventDefault();perform('save-environment');};
  const manual=btn(group,'수동 배포 요청 PR 만들기',()=>perform('release-environment'));
  const inspect=btn(group,'환경 상태 확인',()=>perform('environment-status'));
  const probe=btn(group,'배포 응답 확인',()=>perform('environment-probe'));
  environment.onchange=populate;
  trigger.onchange=()=>{paths.disabled=trigger.value==='manual';manual.hidden=specs[environment.value]?.trigger!=='manual';};
  populate();
};
