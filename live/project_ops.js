// Managed projects have a Mac checkout and an independently selected deployment host.
window.ProjectOps = (() => {
  const path = '/api/operations';
  const phases = {queued:'대기 중', running:'준비 중', failed:'준비 실패', ready:'준비 완료'};
  const frameworks = {spring:'Spring Boot', node:'Node.js', python:'Python', web:'정적 웹'};
  const resourceNames = {none:'없음', postgres:'PostgreSQL'};
  const endpoint = name => path + '/' + encodeURIComponent(name);
  const projectHash = (name, tab='files') => 'project/mac/' + encodeURIComponent(name) + '/' + tab;

  function field(parent, label, tag, name) {
    const wrap = el('label', label, parent);
    const input = el(tag, undefined, wrap);
    input.name = name;
    input.setAttribute('aria-label', label);
    return input;
  }
  function options(input, items, preferred) {
    input.replaceChildren(...items.map(item => new Option(item.label, item.id)));
    if (items.some(item => item.id === preferred)) input.value = preferred;
  }
  function githubLink(parent, label, address) {
    if (!address) return;
    let url;
    try { url = new URL(address); } catch { return; }
    if (url.origin !== 'https://github.com' || url.username || url.password) return;
    const a = el('a', label, parent);
    a.href = url.href;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
  }
  function facts(parent, entries) {
    const dl = el('dl', undefined, parent);
    dl.className = 'ops-facts';
    for (const [key, value] of entries) {
      const row = el('div', undefined, dl);
      el('dt', key, row);
      el('dd', value || '—', row);
    }
  }

  function workspacePicker(parent,directory) {
    const box=el('div',undefined,parent);
    const choose=el('button','Mac에서 공통 폴더 선택',box);choose.type='button';
    const stop=el('button','상태 확인 중지',box);stop.type='button';stop.hidden=true;
    const status=el('p','',box);status.setAttribute('role','status');
    el('small','새 폴더라면 Mac 선택 창에서 입력한 이름으로 만든 후 선택하세요.',box);
    let ticket=0,timer;
    function clear(){
      ++ticket;clearTimeout(timer);choose.disabled=false;stop.hidden=true;status.textContent='';
    }
    async function request(id,folder,poll){
      if(id!==ticket || !box.isConnected)return;
      try{
        const answer=await api('/api/project-groups/'+(poll?'folder-choice-status':'folder-choice'),{directory:folder});
        if(id!==ticket || !box.isConnected)return;
        status.textContent=answer.message || ({pending:'Mac에서 해당 폴더를 선택하세요.',approved:'공통 폴더를 선택했습니다.',
          cancelled:'폴더 선택을 취소했습니다.',idle:'다시 폴더를 선택하세요.',error:'Mac 앱을 확인하고 다시 선택하세요.'})[answer.status];
        if(answer.status==='pending'){timer=setTimeout(()=>request(id,folder,true),1200);return}
      }catch(e){if(id!==ticket || !box.isConnected)return;status.textContent=e.message}
      choose.disabled=false;stop.hidden=true;
    }
    choose.onclick=()=>{
      if(!directory.reportValidity())return;
      clear();choose.disabled=true;stop.hidden=false;
      status.textContent='Mac 폴더 선택 창을 여는 중…';request(ticket,directory.value.trim(),false);
    };
    stop.onclick=()=>{clear();status.textContent='상태 확인을 중지했습니다. Mac 선택 창에서도 취소할 수 있습니다.'};
    return {clear,show(visible){box.hidden=!visible;if(!visible)clear()}};
  }
  function workspaceMembers(parent, directory, defaultMode) {
    const scan=el('button','기존 하위 Git 저장소 찾기',parent);scan.type='button';
    const status=el('small','',parent);status.setAttribute('role','status');
    const list=el('div',undefined,parent);list.className='workspace-member-rows';
    const add=el('button','저장소 추가',parent);add.type='button';
    const modes=[{id:'new',label:'새 비공개 GitHub 저장소 만들기'},{id:'import',label:'기존 GitHub 저장소 가져오기'},
      {id:'existing',label:'기존 하위 Git 폴더 연결'}];
    const kinds=[{id:'server',label:'서버'},{id:'ios',label:'iOS'},{id:'docs',label:'문서'}];
    const rows=[];
    let multiple=false, found=[], version=0;
    function append() {
      const row=el('fieldset',undefined,list);
      const legend=el('legend','',row);
      const mode=field(row,'저장소 시작 방식','select','memberMode');options(mode,modes,defaultMode);
      const folder=field(row,'하위 폴더 이름','input','memberFolder');folder.required=true;folder.maxLength=255;
      const known=field(row,'연결할 하위 저장소','select','memberExisting');
      known.required=true;
      const repo=field(row,'원본 GitHub 저장소','input','memberRepository');repo.placeholder='owner/repository';
      const kind=field(row,'저장소 역할','select','memberKind');options(kind,kinds,'server');
      const label=field(row,'표시 이름 (선택)','input','memberLabel');label.maxLength=80;
      const workflow=field(row,'iOS 워크플로 파일 (선택)','input','memberWorkflow');
      const branch=field(row,'워크플로 브랜치 (선택)','input','memberBranch');
      workflow.placeholder='testflight.yml';branch.placeholder='main';
      kind.onchange=()=>{workflow.parentElement.hidden=branch.parentElement.hidden=workflow.disabled=branch.disabled=kind.value!=='ios'};
      kind.onchange();
      const remove=el('button','저장소 제외',row);remove.type='button';
      const item={row,legend,mode,folder,repo,kind,label,workflow,branch,remove};
      function showMode(){
        const local=mode.value==='existing';
        const choose=local && found.length>0;
        known.parentElement.hidden=known.disabled=!choose;
        folder.parentElement.hidden=folder.disabled=choose;
        known.replaceChildren(new Option('하위 저장소 선택',''),...found.map(f=>new Option(f.folder+' · '+f.repository,f.folder)));
        known.value=folder.value;
        repo.required=!local;repo.readOnly=local;
        repo.placeholder=local?'하위 Git 폴더의 origin에서 확인':'owner/repository';
        if(local)repo.value=found.find(f=>f.folder===folder.value)?.repository||'';
      }
      known.onchange=()=>{folder.value=known.value;showMode()};
      mode.onchange=showMode;folder.oninput=()=>{if(mode.value==='existing')showMode()};
      item.sync=showMode;remove.onclick=()=>{rows.splice(rows.indexOf(item),1);row.remove();paint()};
      rows.push(item);showMode();return item;
    }
    function paint(){
      if(!rows.length)append();
      if(multiple && rows.length<2)append();
      rows.forEach((r,i)=>{
        r.row.hidden=r.row.disabled=!multiple && i>0;
        r.legend.textContent=i===0?'대표 저장소':'저장소 '+(i+1);
        r.remove.hidden=!multiple || i===0 || rows.length<=2;
      });
      add.hidden=!multiple;
    }
    scan.onclick=async()=>{
      const ticket=++version;
      scan.disabled=true;status.textContent='검색 중…';
      try{
        const result=await api('/api/project-groups/discover-root',{directory:directory.value.trim()});
        if(!parent.isConnected || version!==ticket)return;
        found=result.folders;status.textContent='연결할 수 있는 하위 저장소 '+found.length+'개';
        rows.forEach(r=>r.sync());
      }catch(e){if(version===ticket)status.textContent=e.message}
      finally{if(version===ticket)scan.disabled=false}
    };
    add.onclick=()=>{const item=append();paint();item.folder.focus()};
    return {
      layout(value){multiple=value==='multi';paint()},
      clear(){++version;found=[];scan.disabled=false;status.textContent='';rows.forEach(r=>r.sync())},
      values(){return rows.filter(r=>!r.row.disabled).map(r=>({mode:r.mode.value,folder:r.folder.value.trim(),
        repository:r.repo.value.trim(),kind:r.kind.value,label:r.label.value.trim(),workflow:r.kind.value==='ios'?r.workflow.value.trim():'',
        branch:r.kind.value==='ios'?r.branch.value.trim():''}))},
      describe(item){return [modes.find(v=>v.id===item.mode).label,item.repository,kinds.find(v=>v.id===item.kind).label,
        item.workflow,item.branch].filter(Boolean).join(' · ')}
    };
  }

  function wizard(parent, inventory, mode = 'new') {
    const dialog = el('dialog', undefined, parent);
    dialog.className = 'ops-dialog';
    dialog.setAttribute('aria-label', '프로젝트 준비');
    const form = el('form', undefined, dialog);
    const heading = el('h2', undefined, form);
    const position = el('p', undefined, form);
    position.className = 'ops-position';
    const identity = el('fieldset', undefined, form);
    const layout=field(identity,'저장소 구성','select','layout');
    options(layout,[{id:'single',label:'단일 저장소'},{id:'multi',label:'여러 저장소'}],'single');
    const locationMode=field(identity,'작업 위치','select','locationMode');
    options(locationMode,[{id:'managed',label:'공방 기본 위치 · 개발 및 배포 설정'},{id:'folder',label:'Mac 공통 작업 폴더 · 소스 작업'},
      {id:'local',label:'기존 Mac 폴더 자체를 그대로 열기'}],'managed');
    const directory=field(identity,'Mac 공통 작업 폴더','input','directory');
    directory.placeholder='프로젝트 폴더의 절대 경로';
    const picker=workspacePicker(identity,directory);
    const folderHelp=el('small','',identity);
    const custom=()=>locationMode.value==='folder';
    const source = field(identity, '시작 방식', 'select', 'mode');
    options(source, [{id:'new',label:'새 저장소 만들기'}, {id:'import',label:'기존 GitHub 저장소 가져오기'}], mode);
    const name = field(identity, '프로젝트 이름', 'input', 'name');
    name.required = true;
    name.maxLength = 40;
    name.pattern = '[a-z]([a-z0-9\\-]{0,38}[a-z0-9])?';
    name.title = '영문 소문자로 시작하고 소문자, 숫자, 하이픈을 사용하세요. 마지막 글자는 영문 또는 숫자입니다.';
    name.placeholder = 'my-project';
    const display=field(identity,'프로젝트 표시 이름 (선택)','input','displayName');display.maxLength=100;
    const preview=field(identity,'미리보기 URL (선택)','input','previewUrl');
    preview.type='url';preview.pattern='https?://.+';preview.maxLength=2048;
    preview.placeholder='https://app.example.com';preview.autocomplete='off';
    const creationId=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
    const repo = field(identity, 'GitHub 저장소', 'input', 'repository');
    repo.placeholder = 'owner/repository';
    repo.pattern = '[A-Za-z0-9][A-Za-z0-9\\-]{0,38}/[A-Za-z0-9][A-Za-z0-9_.\\-]{0,99}';
    const repoHelp = el('small', undefined, identity);
    function changeMode() {
      repo.required = source.value === 'import';
      repoHelp.textContent = repo.required ? '가져올 저장소의 소유자와 이름을 입력하세요.' :
        '비우면 내 GitHub 계정에 프로젝트 이름으로 저장소를 만듭니다.';
    }
    source.onchange = changeMode;
    changeMode();

    const config = el('fieldset', undefined, form);
    const framework = field(config, '프레임워크', 'select', 'framework');
    options(framework, inventory.frameworks, 'spring');
    const role = field(config, '개발 에이전트 역할', 'select', 'role');
    options(role,[{id:'',label:'프레임워크에 따라 자동 선택'},{id:'frontend',label:'프런트엔드'},
      {id:'backend',label:'백엔드'},{id:'fullstack',label:'풀스택'}],'');
    const target = field(config, '배포 호스트', 'select', 'target');
    options(target, inventory.hosts, inventory.hosts.some(host => host.id === 'mini') ? 'mini' : 'mac');
    const resource = field(config, '연결 자원', 'select', 'resource');
    const resourceNote = el('small','',config);
    const cache = field(config, '환경 전용 캐시', 'select', 'cache');
    const localResource = field(config, 'Mac 개발용 DB', 'select', 'localResource');
    options(localResource,[{id:'none',label:'없음'},{id:'postgres',label:'PostgreSQL'}],'none');
    const container = field(config, '기존 서비스 컨테이너 이름 (선택)', 'input', 'container');
    const schemaContainer = field(config, '스키마를 조회할 기존 PostgreSQL 컨테이너 (선택)', 'input', 'schemaContainer');
    schemaContainer.maxLength = 128;
    const serviceUrl = field(config, '배포 호스트의 서비스 주소 (선택)', 'input', 'serviceUrl');
    serviceUrl.type = 'url';
    serviceUrl.placeholder = 'http://127.0.0.1:8080';
    function updateResources() {
      const chosen = inventory.hosts.find(h => h.id === target.value);
      const list = Array.isArray(chosen?.resources) ? chosen.resources : [];
      const available = [{id:'none',label:'없음'}, ...list.filter(r => r.id === 'postgres' && framework.value !== 'web')];
      options(resource, available, resource.value || 'none');
      resource.parentElement.hidden = source.value === 'import';
      if (resource.parentElement.hidden) resource.value = 'none';
      options(cache,[{id:'none',label:'없음'},...list.filter(r=>r.id==='redis')],cache.value || 'none');
      cache.disabled = cache.parentElement.hidden = source.value !== 'new' || framework.value === 'web';
      if (cache.disabled) cache.value = 'none';
      resourceNote.hidden = !chosen?.error;
      resourceNote.textContent = chosen?.error || '';
      for (const input of [container,schemaContainer,serviceUrl])
        input.disabled = input.parentElement.hidden = source.value !== 'import';
      localResource.disabled = localResource.parentElement.hidden = source.value !== 'import' || framework.value === 'web';
      if(localResource.disabled)localResource.value='none';
    }
    target.onchange = framework.onchange = updateResources;
    source.onchange = () => { changeMode(); updateResources(); };
    updateResources();
    const branch = field(config, '자동 배포 브랜치', 'input', 'branch');
    branch.required = true;
    branch.value = 'dev';
    branch.maxLength = 100;
    const brief = field(config, '에이전트 작업 지시 (선택)', 'textarea', 'brief');
    brief.maxLength = 4000;
    brief.rows = 3;

    const memberBox=el('fieldset',undefined,form);
    const members=workspaceMembers(memberBox,directory,mode);
    const devBox=el('fieldset',undefined,form);
    el('legend','Mac 개발 서비스 (선택)',devBox);
    const dev=window.ProjectDevServices?.fields(devBox,[],()=>custom()
      ?members.values().filter(m=>m.folder).map(m=>({name:m.folder,label:m.label||m.folder}))
      :[{name:name.value.trim(),label:name.value.trim()||'프로젝트'}]);
    memberBox.addEventListener('input',()=>dev?.sync());
    memberBox.addEventListener('change',()=>dev?.sync());
    memberBox.addEventListener('click',()=>queueMicrotask(()=>dev?.sync()));
    let allowedRoots;
    function chooseLocation(){
      const multi=layout.value==='multi';
      if(multi)locationMode.value='folder';
      locationMode.disabled=multi;
      const useRoot=custom(), direct=locationMode.value==='local';
      source.disabled=repo.disabled=source.parentElement.hidden=repo.parentElement.hidden=repoHelp.hidden=useRoot || direct;
      name.disabled=name.parentElement.hidden=direct;
      preview.disabled=preview.parentElement.hidden=direct;
      display.disabled=display.parentElement.hidden=!useRoot;
      directory.required=useRoot;directory.disabled=directory.parentElement.hidden=folderHelp.hidden=!useRoot;
      picker.show(useRoot);
      members.layout(layout.value);
      if(useRoot){
        folderHelp.textContent='저장소마다 이 폴더 바로 아래에 작업할 하위 폴더를 지정합니다.';
        if(!allowedRoots)allowedRoots=api('/api/local-folders').catch(()=>{allowedRoots=null;return {roots:[]}});
        allowedRoots.then(result=>{
          if(dialog.isConnected && custom() && result?.roots?.length)
            folderHelp.textContent='개발 경로 '+result.roots.join(' 또는 ')+' 아래의 기존 폴더 또는 새 폴더를 입력하세요. 각 저장소는 그 안의 하위 폴더에 연결됩니다.';
        });
      }
    }
    layout.onchange=locationMode.onchange=()=>{chooseLocation();draw()};
    directory.oninput=()=>{members.clear();picker.clear()};
    chooseLocation();

    const review = el('div', undefined, form);
    const note = el('p', undefined, form);
    note.setAttribute('role','status');
    const actions = el('div', undefined, form);
    actions.className = 'actions';
    const cancel = el('button', '취소', actions);
    cancel.type = 'button';
    cancel.onclick = () => dialog.close();
    const back = el('button', '이전', actions);
    back.type = 'button';
    const next = el('button', '다음', actions);
    next.type = 'submit';
    next.className = 'primary';
    const titles = ['프로젝트 연결', '개발 및 배포 환경', '프로젝트 설정 확인'];
    let step = 0;
    let busy = false;
    function draw() {
      identity.hidden = identity.disabled = step !== 0;
      config.hidden = config.disabled = step !== 1 || custom();
      memberBox.hidden = memberBox.disabled = step !== 1 || !custom();
      devBox.hidden=devBox.disabled=step!==1||!dev;dev?.sync();
      review.hidden = step !== 2;
      heading.textContent = step===1 && custom()?'작업 폴더에 연결할 저장소':titles[step];
      position.textContent = (step + 1) + ' / 3';
      back.hidden = step === 0;
      note.textContent = '';
      next.textContent = locationMode.value==='local'?'기존 폴더 선택':step < 2 ? '다음' : custom() || source.value === 'new' ? '프로젝트 만들기' : '프로젝트 가져오기';
      if (step === 2) {
        review.replaceChildren();
        if(dev?.values().length)facts(review,dev.values().map(s=>['개발 서비스 · '+s.name,
          [s.member,s.command||'자동 실행',s.port+' → Mac '+(s.hostPort||'자동'),s.url].filter(Boolean).join(' · ')]));
        if(custom()){
          facts(review,[['프로젝트',display.value.trim()||name.value],['작업 폴더',directory.value.trim()],
            ...(preview.value?[['미리보기 URL',preview.value.trim()]]:[]),
            ...members.values().map((m,i)=>[(i===0?'대표 저장소 · ':'저장소 · ')+m.folder,members.describe(m)])]);
          el('p','공통 폴더에서 소스와 터미널을 열고 저장소별로 Git 기록을 관리합니다. 새 저장소는 GitHub에 비공개로 생성합니다.',review);
          return;
        }
        facts(review, [
          ['프로젝트', name.value], ['GitHub 저장소', repo.value || '내 계정 / ' + name.value],
          ...(preview.value?[['미리보기 URL',preview.value.trim()]]:[]),
          ['개발 위치', 'Mac'], ['프레임워크', framework.selectedOptions[0].text],
          ['개발 역할',role.selectedOptions[0].text],
          ['배포 호스트', target.selectedOptions[0].text], ['브랜치', branch.value],
          ['연결 자원', source.value === 'import' ? '기존 인프라 유지' : resource.selectedOptions[0].text],
          ...(!cache.disabled ? [['환경 전용 캐시',cache.selectedOptions[0].text]] : []),
          ...(source.value === 'import' ? [['Mac 개발용 DB',resourceNames[localResource.value]],
            ['서비스 컨테이너',container.value || '미지정'], ['PostgreSQL 컨테이너',schemaContainer.value || '미지정'],
            ['기존 서비스 주소',serviceUrl.value || '미지정']] : []),
          ['작업 지시', brief.value || '없음']
        ]);
        el('p', source.value === 'new' ?
          '공방 운영 서비스가 비공개 GitHub 저장소와 Mac 작업 폴더를 만들고, 배포 워크플로와 첫 풀 리퀘스트를 준비합니다.' :
          '기존 저장소를 Mac에 가져와 작업 브랜치를 준비합니다. 기존 배포 설정을 사용합니다.', review);
      }
    }
    back.onclick = () => { step--; draw(); };
    form.onsubmit = async event => {
      event.preventDefault();
      if (busy || !form.reportValidity()) return;
      if(locationMode.value==='local'){
        try{await ProjectGroups.openLocalRoot(dialog)}catch(error){note.textContent=error.message}
        return;
      }
      if (step < 2) {
        step++;
        draw();
        (step === 1 ? (custom()?memberBox.querySelector('select'):framework) : next).focus();
        return;
      }
      const spec = {mode:source.value, name:name.value.trim(), repository:repo.value.trim(),creationId,previewUrl:preview.value.trim(),
        framework:framework.value, role:role.value, target:target.value, resource:resource.value, cache:cache.value,
        branch:branch.value.trim(), brief:brief.value.trim()};
      if(dev?.values().length)spec.devServices=dev.values();
      if(spec.mode==='import'){
        spec.localResource=localResource.value;
        spec.container=container.value.trim();
        spec.schemaContainer=schemaContainer.value.trim();
        spec.serviceUrl=serviceUrl.value.trim();
      }
      busy = back.disabled = next.disabled = cancel.disabled = true;
      note.textContent = '프로젝트 준비를 요청하는 중…';
      try {
        if(custom()){
          const result=await api('/api/project-groups/prepare/workspace',{name:spec.name,title:display.value.trim()||spec.name,layout:layout.value,
            directory:directory.value.trim(),members:members.values(),previewUrl:spec.previewUrl,...(spec.devServices?{devServices:spec.devServices}:{})});
          if(!dialog.isConnected)return;
          dialog.close();location.hash=projectHash(result.group.primary,'files');
        }else{
          await api(path, spec);
          if(!dialog.isConnected)return;
          dialog.close();location.hash=projectHash(spec.name,'manage');
        }
      } catch (error) {
        note.textContent = error.message;
      } finally { busy = back.disabled = next.disabled = cancel.disabled = false; }
    };
    dialog.oncancel = e => { if (busy) e.preventDefault(); };
    dialog.onclose = () => {picker.clear();dialog.remove()};
    draw();
    dialog.showModal();
  }

  function manage(element, initial, tab) {
    const view = el('div', undefined, element);
    view.className = 'ops-management';
    const endpointPath = endpoint(initial.name);
    let project = initial;
    let timer;
    let busy = false;
    let draft = '',extras;
    let feedback = '';
    let actionResult = '';
    let local = null;
    let remote = null;
    const mounted = () => element.contains(view) && view.isConnected;
    function action(parent, label, key, body = () => ({})) {
      const b = el('button', label, parent);
      b.type = 'button';
      b.onclick = () => request(key, body());
      if (project.canDevelop === false && ['agent','push','pr'].includes(key)) b.disabled = true;
      return b;
    }
    async function request(action, body = {}) {
      if (!mounted() || busy) return;
      clearTimeout(timer);
      busy = true;
      view.setAttribute('aria-busy', 'true');
      for (const button of view.querySelectorAll('button')) button.disabled = true;
      const briefInput=view.querySelector('textarea[name=brief]');if(briefInput)briefInput.disabled=true;
      const message = view.querySelector('[role=status]');
      if (action) message.textContent = '요청을 처리하는 중…';
      try {
        const result = action ? await api(endpointPath + '/' + action, body) : null;
        if(action==='agent')extras?.take();
        project = await api(endpointPath);
        if (Array.isArray(result?.runs)) remote = result;
        if (typeof result?.running === 'boolean') local = result;
        if (result?.local) local = result.local;
        if (action) {
          const notices = {'local-test':'Mac 테스트 통과', 'local-run':'Mac 실행 시작', 'local-stop':'Mac 실행 중지됨',
            'push':'작업 브랜치를 푸시했습니다.', 'pr':'풀 리퀘스트를 확인했습니다.'};
          const probe = {'probe':'배포 응답', 'local-probe':'Mac 실행 응답'}[action];
          feedback = probe ? probe + ' · HTTP ' + result.status : result?.message || notices[action] || '처리 결과를 갱신했습니다.';
          actionResult = [result?.text, result?.output, result?.summary].find(v => typeof v === 'string') || '';
          if (probe) actionResult = actionResult.slice(0,32768);
          if (Array.isArray(result?.changed)) actionResult += '\n' + result.changed.join('\n');
        }
      } catch (error) {
        feedback = error.message;
        actionResult = '';
      } finally {
        busy = false;
        if (mounted()) draw();
      }
    }
    function draw() {
      view.removeAttribute('aria-busy');
      extras?.dispose();
      view.replaceChildren();
      const pending = ['queued','running'].includes(project.phase);
      const ready = project.phase === 'ready';
      const concise=tab==='git-actions'||tab==='deploy-actions';
      const status = el('p', phases[project.phase] || project.phase, view);
      status.hidden=concise;
      status.className = 'ops-phase';
      if (pending && project.current) status.append(' · ' + project.current);
      if (project.error) el('p', project.error, view).setAttribute('role','alert');
      if(!concise)facts(view, [['저장소',project.repository], ['작업 호스트','Mac'],
        ['현재 브랜치',project.workspaceBranch || project.workBranch], ['공방 작업 브랜치',project.workBranch], ['배포 브랜치',project.branch], ['배포 대상',hostNames[project.target]],
        ['프레임워크',frameworks[project.framework] || project.framework],
        ['연결 자원',project.mode==='import' && project.resource==='none'?'기존 인프라 유지':resourceNames[project.resource]],
        ...(project.mode==='new' ? [['환경 전용 캐시',project.cache==='redis'?'Redis':'없음']] : []),
        ['담당 에이전트',project.agent],
        ...(project.mode==='import' ? [['Mac 개발용 DB',resourceNames[project.localResource || 'none']]] : []),
        ...(project.container ? [['서비스 컨테이너',project.container]] : []),
        ...(project.schemaContainer ? [['PostgreSQL 컨테이너',project.schemaContainer]] : []),
        ...(project.serviceUrl ? [['배포 호스트 서비스 주소',project.serviceUrl]] : [])]);
      if(tab==='deploy-actions'){
        el('h3','기본 배포 환경',view);
        facts(view,[['배포 호스트',hostNames[project.target]],['배포 브랜치',project.branch],['저장소',project.repository]]);
      }
      const links = el('div', undefined, view);
      links.className = 'ops-links';
      if (project.repository) githubLink(links, 'GitHub 저장소 ↗', 'https://github.com/' + project.repository);
      githubLink(links, 'GitHub Actions ↗', project.actionsUrl);
      githubLink(links, '풀 리퀘스트 ↗', project.prUrl);
      if (project.steps?.length && tab === 'manage') {
        el('h3','공방 운영 서비스의 준비 기록',view);
        const list = el('ol',undefined,view);
        for (const step of project.steps) el('li', step, list);
      }
      const buttons = el('div',undefined,view);
      buttons.className = 'ops-actions';
      action(buttons,'상태 새로고침',ready ? 'status' : '');
      if (project.phase === 'failed') action(buttons, '준비 재시도', 'retry');
      if (ready) {
        if (tab !== 'runtime' && tab !== 'deploy-actions') {
          if(project.canDevelop===false)el('p',project.workspaceError || ('현재 브랜치 '+(project.workspaceBranch||'HEAD')+' · 푸시와 PR은 '+project.workBranch+' 브랜치에서 사용할 수 있습니다.'),view);
          action(buttons, '작업 브랜치 푸시', 'push');
          action(buttons, '풀 리퀘스트 열기', 'pr');
        }
        if (tab !== 'git' && !concise) {
          action(buttons, 'Mac에서 테스트', 'local-test');
          action(buttons, 'Mac에서 실행', 'local-run');
          action(buttons, 'Mac 실행 응답 확인', 'local-probe');
          action(buttons, 'Mac 실행 중지', 'local-stop');
          if (project.mode === 'new') action(buttons, '배포 응답 확인', 'probe');
        }
        if(tab==='deploy-actions' && project.mode==='new')action(buttons,'배포 응답 확인','probe');
        if (tab === 'manage') {
          const composer=el('div',undefined,view);
          const label=el('label','에이전트 작업 지시',composer);
          const instruction=el('textarea',undefined,composer);instruction.name='brief';
          instruction.id='developer-brief-'+project.name;label.htmlFor=instruction.id;instruction.ariaLabel='에이전트 작업 지시';
          instruction.rows = 3;
          instruction.maxLength = 4000;
          instruction.value = draft;
          const bar=el('div',undefined,composer);bar.className='developer-compose-tools';
          const run=action(bar,'프로젝트 개발 에이전트 시작','agent',()=>({
            brief:draft.trim(),...window.ChatComposer?.fields(extras?.snapshot())
          }));
          const update=()=>{run.disabled=busy||project.canDevelop===false||!!extras?.uploading||!draft.trim()};
          instruction.oninput=()=>{draft=instruction.value;update()};
          extras=window.ChatComposer?.mount(instruction,bar,{scope:'developer',room:project.name,change:update});update();
        }
      }
      const live = el('p', feedback, view);
      live.setAttribute('role','status');
      if (actionResult) el('pre', actionResult, view);
      if (local) {
        el('h3','Mac 테스트 환경',view);
        facts(view,[['상태',local.running?'실행 중':'중지됨'],['Mac 로컬 주소',local.url]]);
      }
      if (remote?.delivery) {
        el('h3','배포 상태',view);
        facts(view, [['리비전',remote.delivery.revision],['배포 상태',remote.delivery.status],
          ['서비스 상태',remote.delivery.health],
          ...(remote.delivery.url ? [[(hostNames[project.target] || '')+' 호스트 주소',remote.delivery.url]] : []),
          ...(remote.delivery.detail ? [['배포 기록',remote.delivery.detail]] : [])]);
      }
      if (remote?.pr) {
        el('h3','풀 리퀘스트 검사',view);
        facts(view,[['상태',remote.pr.state],['병합 상태',remote.pr.mergeStateStatus]]);
        const checks=el('ul',undefined,view);
        for(const check of remote.pr.statusCheckRollup || [])el('li',[check.name || check.context,check.conclusion || check.status || check.state].filter(Boolean).join(' · '),checks);
      }
      if (remote?.runs?.length) {
        el('h3','최근 GitHub Actions 실행',view);
        const list = el('ul',undefined,view);
        for (const run of remote.runs) {
          const li = el('li', [run.displayTitle,run.headSha?.slice(0,8),run.conclusion || run.status].filter(Boolean).join(' · '), list);
          githubLink(li, '실행 기록 ↗', run.url);
        }
      }
      if (pending) timer = setTimeout(() => request(''), 2500);
    }
    element.addEventListener('studio:dispose',()=>{clearTimeout(timer);extras?.dispose()},{once:true});
    draw();
  }
  return {workspacePicker,inventory:() => api(path), get:name=>api(endpoint(name)), lookup:name=>api(endpoint(name)+'/lookup'), wizard, manage, projectHash, phases};
})();
