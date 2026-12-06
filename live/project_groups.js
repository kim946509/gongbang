window.ProjectGroups = (() => {
  const base='/api/project-groups';
  const kinds={server:'서버',ios:'iOS',docs:'문서'};
  const common=['files','terminal','info','git','flow'];
  const serverTabs=['erd','tests','deploy'];
  const memberTab=tab=>['readme','git','deploy','logs','monitoring'].includes(tab);
  const path=name=>base+'/'+encodeURIComponent(name);
  const inventory=()=>api(base);
  function supports(kind,tab){
    if(tab==='readme' || tab==='preview' || tab==='architecture')return true;
    if(kind==='local')return ['files','terminal','info','git','erd','flow'].includes(tab);
    return common.includes(tab) || (['server','ios','docs'].includes(kind) && ['logs','monitoring'].includes(tab))
      || (kind==='ios' && tab==='deploy') || (kind==='server' && serverTabs.includes(tab));
  }
  function button(parent,text,action){
    const node=el('button',text,parent);node.type='button';node.onclick=action;return node;
  }
  function field(parent,label,tag){
    const wrap=el('label',undefined,parent);el('span',label,wrap);
    const node=el(tag,undefined,wrap);node.ariaLabel=label;return node;
  }
  function option(select,value,title){select.add(new Option(title,value));}
  function freshMember(candidate){
    return {name:candidate.name,repository:candidate.repository,folder:candidate.folder || '',label:candidate.name,kind:'server',workflow:'',branch:''};
  }
  function draftOf(group){
    return {primary:group.primary,title:group.title,directory:group.directory || '',revision:group.revision,members:group.members.map(m=>({...m}))};
  }

  function openLocalRoot(parent,existing){
    const dialog=el('dialog',undefined,parent);dialog.className='ops-dialog project-group-dialog';
    const form=el('form',undefined,dialog);
    const heading=el('h2',existing?'원본 폴더 설정':'기존 폴더 그대로 열기',form);
    dialog.setAttribute('aria-label',heading.textContent);
    const directory=field(form,'Mac 원본 폴더 경로','input');
    directory.required=true;directory.value=existing?.directory||'';directory.placeholder='프로젝트 폴더의 절대 경로';
    const title=field(form,'프로젝트 이름','input');title.required=true;title.maxLength=100;title.value=existing?.title||'';
    const key=field(form,'프로젝트 주소 이름','input');key.required=true;key.maxLength=64;key.value=existing?.primary||'';key.readOnly=Boolean(existing);
    const preview=existing?null:field(form,'미리보기 URL (선택)','input');
    if(preview){
      preview.type='url';preview.pattern='https?://.+';preview.name='previewUrl';preview.maxLength=2048;
      preview.placeholder='https://app.example.com';preview.autocomplete='off';
    }
    const services=!existing&&window.ProjectDevServices?.fields(form,[],()=>[{name:key.value.trim(),label:key.value.trim()||'원본 폴더'}]);
    key.addEventListener('input',()=>services&&services.sync());
    directory.onchange=()=>{
      const name=directory.value.trim().split('/').filter(Boolean).pop()||'';
      if(!title.value)title.value=name;
      if(!key.value)key.value=name;
      if(services)services.sync();
    };
    const picker=window.ProjectOps?.workspacePicker?.(form,directory);
    directory.addEventListener('input',()=>picker?.clear());
    const status=el('p','',form);status.setAttribute('role','status');
    const actions=el('div',undefined,form);actions.className='actions';
    button(actions,'취소',()=>dialog.close());
    const submit=el('button',existing?'저장':'프로젝트 열기',actions);submit.type='submit';submit.className='primary';
    form.onsubmit=async event=>{
      event.preventDefault();if(submit.disabled)return;submit.disabled=true;status.textContent='폴더를 연결하는 중…';
      const name=key.value.trim();
      try{
        await api(path(name)+'/local',{revision:existing?.revision||0,title:title.value.trim(),directory:directory.value.trim(),
          ...(preview?{previewUrl:preview.value.trim()}:{}),...(services&&services.values().length?{devServices:services.values()}:{})});
        dialog.close();const target='#project/mac/'+encodeURIComponent(name)+'/files';
        if(location.hash===target)window.dispatchEvent(new HashChangeEvent('hashchange'));else location.hash=target;
      }catch(e){status.textContent=e.message;}
      finally{submit.disabled=false;}
    };
    dialog.onclose=()=>{picker?.clear();dialog.remove()};dialog.showModal();
  }

  async function edit(parent,initial=''){
    let registry=await inventory();
    if(!parent.isConnected)return;
    const dialog=el('dialog',undefined,parent);
    dialog.className='ops-dialog project-group-dialog';dialog.setAttribute('aria-label','프로젝트 그룹 관리');
    const form=el('form',undefined,dialog);
    const heading=el('h2','프로젝트 그룹 관리',form);
    const picker=field(form,'편집할 그룹','select');
    const editor=el('div',undefined,form);editor.className='group-definition';
    const title=field(editor,'그룹 이름','input');title.maxLength=100;title.required=true;
    const directory=field(editor,'공통 작업 폴더 (선택)','input');
    directory.placeholder='공통 작업 폴더의 절대 경로';
    const discover=button(editor,'하위 Git 저장소 찾기',scanDirectory);
    const primary=field(editor,'대표 작업 폴더','select');primary.required=true;
    const rows=el('div',undefined,editor);rows.className='group-member-rows';
    const addBox=el('div',undefined,editor);addBox.className='group-member-add';
    const extra=field(addBox,'추가할 저장소','select');
    const add=button(addBox,'그룹에 추가',()=>{
      const candidate=candidates().find(c=>c.name===extra.value);
      if(!candidate || !draft.primary || draft.members.some(m=>m.name===candidate.name))return;
      draft.members.push(freshMember(candidate));changed=true;drawMembers();choices();status.textContent='';
    });
    const importRepo=button(addBox,'저장소 가져오기',async()=>{
      if(busy || importRepo.disabled)return;
      importRepo.disabled=true;
      try{
        await renderFolderImport(dialog,{mode:'github',onCreated:async created=>{
          try{
            const latest=await inventory();
            if(!dialog.isConnected)return;
            registry=latest;choices(created.name);
            status.textContent=created.name+' 저장소를 가져왔습니다.';
          }catch(error){if(dialog.isConnected)status.textContent='저장소를 가져왔으나 목록을 갱신하지 못했습니다. '+error.message;}
        }});
      }catch(error){if(dialog.isConnected)status.textContent=error.message;}
      finally{importRepo.disabled=false;}
    });
    const status=el('p','',form);status.setAttribute('role','status');
    const actions=el('div',undefined,form);actions.className='group-form-actions';
    const dissolve=button(actions,'그룹 해제',()=>{
      if(!busy && draft.revision && confirm('그룹 연결을 해제하고 각 저장소를 독립 프로젝트로 표시할까요?'))
        submit({revision:draft.revision,members:[]});
    });
    const reload=button(actions,'다시 불러오기',async()=>{
      if(changed && !confirm('작성 중인 내용을 최신 그룹 설정으로 바꿀까요?'))return;
      reload.disabled=true;
      try{registry=await inventory();start(registry.groups.find(g=>g.primary===draft.primary));}
      catch(error){status.textContent=error.message;}
      finally{reload.disabled=false;}
    });
    button(actions,'취소',()=>dialog.close());
    const save=el('button','저장',actions);save.type='submit';save.className='primary';
    let editing='',draft,busy=false,changed=false,folders=[],scanId=0;
    const isFree=name=>!registry.groups.some(g=>g.primary!==editing && g.members.some(m=>m.name===name));
    const label=c=>c.name+(c.repository?' · '+c.repository:'');
    function candidates(){
      if(!directory.value.trim())return registry.candidates;
      const result=new Map(draft.members.map(m=>[m.name,m]));
      for(const {folder,repository} of folders){
        if(draft.members.some(m=>m.folder===folder && m.repository===repository))continue;
        const stem=folder.normalize('NFC').replace(/[^\p{L}\p{N}_.-]+/gu,'-').replace(/^\.+/,'').slice(0,60) || 'project';
        let name=stem,sequence=1;
        while(result.has(name) || !isFree(name) || registry.candidates.some(c=>c.name===name &&
              c.repository.toLowerCase()!==repository.toLowerCase()))name=stem+'-'+(++sequence);
        result.set(name,{name,folder,repository});
      }
      return [...result.values()];
    }
    async function scanDirectory(){
      const entered=directory.value.trim();
      if(!entered || busy)return;
      const id=++scanId;
      discover.disabled=true;status.textContent='하위 Git 저장소를 찾는 중…';
      try{
        const result=await api(base+'/discover-root',{directory:entered});
        if(!dialog.isConnected || id!==scanId)return;
        directory.value=draft.directory=result.directory;folders=result.folders;
        for(const m of draft.members){
          if(m.folder)continue;
          const matches=folders.filter(f=>f.repository.toLowerCase()===m.repository.toLowerCase());
          const selected=matches.find(f=>f.folder===m.name) || (matches.length===1 && matches[0]);
          if(selected)m.folder=selected.folder;
        }
        drawMembers();choices();status.textContent='하위 Git 저장소 '+folders.length+'개';
      }catch(error){if(dialog.isConnected && id===scanId)status.textContent=error.message;}
      finally{if(id===scanId)discover.disabled=false;}
    }
    function choices(preferred=''){
      const names=new Set(draft.members.map(m=>m.name));
      const repos=new Set(draft.members.map(m=>m.repository?.toLowerCase()));
      const available=candidates().filter(c=>isFree(c.name));
      importRepo.hidden=Boolean(directory.value.trim());
      primary.replaceChildren();extra.replaceChildren();
      option(primary,'','대표 작업 폴더 선택');
      option(extra,'','추가할 작업 폴더 선택');
      for(const c of available){
        option(primary,c.name,label(c));
        if(!names.has(c.name) && !repos.has(c.repository?.toLowerCase()))option(extra,c.name,label(c));
      }
      if(draft.primary && !Array.from(primary.options).some(o=>o.value===draft.primary)){
        const selected=draft.members.find(m=>m.name===draft.primary);
        if(selected)option(primary,selected.name,label(selected));
      }
      primary.value=draft.primary;primary.disabled=Boolean(editing);
      if(preferred && Array.from(extra.options).some(o=>o.value===preferred))extra.value=preferred;
      extra.disabled=!draft.primary || extra.options.length<2;
      add.disabled=extra.disabled || !extra.value;
    }
    extra.onchange=()=>{add.disabled=extra.disabled || !extra.value;};
    function drawMembers(){
      rows.replaceChildren();
      for(const m of draft.members){
        const row=el('fieldset',undefined,rows);row.className='group-member-row';
        el('legend',m.name+(m.name===draft.primary?' · 대표':''),row);
        el('small',m.repository || '저장소 연결 미확인',row);
        const config=el('div',undefined,row);config.className='group-member-fields';
        if(directory.value.trim()){
          const bound=field(config,'실제 하위 폴더','input');
          bound.value=m.folder || '';bound.required=true;
          const hints=el('datalist',undefined,config);hints.id='group-folder-'+crypto.randomUUID();
          for(const found of folders.filter(f=>f.repository.toLowerCase()===m.repository.toLowerCase())){
            const hint=el('option',undefined,hints);hint.value=found.folder;
          }
          bound.setAttribute('list',hints.id);
          bound.oninput=()=>{m.folder=bound.value;changed=true;};
        }
        const name=field(config,'표시 이름','input');name.value=m.label;name.required=true;name.maxLength=80;
        name.oninput=()=>{m.label=name.value;changed=true;};
        const kind=field(config,'저장소 역할','select');
        for(const [value,text] of Object.entries(kinds))option(kind,value,text);
        kind.value=m.kind;
        const ios=el('div',undefined,row);ios.className='group-member-fields';
        const workflow=field(ios,'GitHub 워크플로 파일 (선택)','input');
        workflow.placeholder='testflight.yml';workflow.value=m.workflow || '';
        const branch=field(ios,'실행 기록 브랜치 (선택)','input');
        branch.placeholder='main';branch.value=m.branch || '';
        function showKind(){
          ios.hidden=m.kind!=='ios';workflow.disabled=branch.disabled=ios.hidden;
        }
        kind.onchange=()=>{m.kind=kind.value;changed=true;showKind();};
        workflow.oninput=()=>{m.workflow=workflow.value;changed=true;};
        branch.oninput=()=>{m.branch=branch.value;changed=true;};showKind();
        if(m.name!==draft.primary)button(row,'그룹에서 제외',()=>{
          draft.members=draft.members.filter(other=>other!==m);
          changed=true;drawMembers();choices();
        });
      }
    }
    function start(group,seed){
      editing=group?.primary || '';
      draft=group?draftOf(group):{primary:seed?.name || '',title:seed?.name || '',directory:'',revision:0,members:seed?[freshMember(seed)]:[]};
      ++scanId;folders=[];directory.value=draft.directory;discover.disabled=!draft.directory;
      changed=false;picker.replaceChildren();
      option(picker,'','새 그룹 만들기');
      for(const item of registry.groups.filter(g=>g.mode!=='local'))option(picker,item.primary,item.title+' · '+item.primary);
      picker.value=editing;title.value=draft.title;dissolve.hidden=!group;reload.hidden=true;
      heading.textContent=group?'프로젝트 그룹 편집':'프로젝트 그룹 만들기';
      choices();drawMembers();status.textContent='';
    }
    picker.onchange=()=>{
      if(changed && !confirm('작성 중인 그룹 설정을 닫고 선택한 그룹을 열까요?')){picker.value=editing;return;}
      start(registry.groups.find(g=>g.primary===picker.value));
    };
    primary.onchange=()=>{
      const selected=candidates().find(c=>c.name===primary.value);
      const old=draft.primary;
      if(!selected){primary.value=old;return;}
      const existing=draft.members.find(m=>m.name===selected.name);
      const keep=draft.members.filter(m=>existing?m!==existing:m.name!==old);
      draft.primary=selected.name;draft.members=[existing || freshMember(selected),...keep];
      if(!title.value.trim() || title.value===old)title.value=draft.title=selected.name;
      changed=true;drawMembers();choices();
    };
    title.oninput=()=>{draft.title=title.value;changed=true;};
    directory.oninput=()=>{
      ++scanId;folders=[];draft.directory=directory.value.trim();changed=true;
      discover.disabled=!draft.directory;status.textContent='';
      drawMembers();choices();
    };
    async function submit(body){
      if(busy)return;
      busy=true;
      const enabled=Array.from(form.elements).filter(control=>!control.disabled);
      for(const control of enabled)control.disabled=true;
      status.textContent='저장 중…';
      try{
        await api(path(draft.primary),body);
        if(dialog.isConnected){
          const old=registry.groups.find(g=>g.primary===editing);
          const address=location.hash.split('/');
          const current=address[0]==='#project' && address[1]==='mac' ? decodeURIComponent(address[4] || address[2] || '') : '';
          const detached=old?.members.some(m=>m.name===current &&
            !body.members.some(updated=>updated.name===m.name));
          dialog.close();
          if(detached)location.hash='projects';
          else await route();
        }
      }catch(error){if(dialog.isConnected){status.textContent=error.message;reload.hidden=false;}}
      finally{busy=false;for(const control of enabled)control.disabled=false;}
    }
    form.onsubmit=event=>{
      event.preventDefault();
      if(busy || !form.reportValidity())return;
      if(draft.members.length<(draft.directory?1:2)){status.textContent='함께 묶을 저장소를 하나 이상 추가하세요.';return;}
      const members=draft.members.map(m=>({name:m.name,label:m.label.trim(),kind:m.kind,repository:m.repository,
        folder:draft.directory ? (m.folder || '').trim() : '',
        workflow:m.kind==='ios'?m.workflow?.trim() || '':'',branch:m.kind==='ios'?m.branch?.trim() || '':''}));
      submit({title:title.value.trim(),directory:draft.directory,revision:draft.revision,members});
    };
    dialog.oncancel=event=>{if(busy)event.preventDefault();};
    dialog.onclose=()=>dialog.remove();
    const group=registry.groups.find(g=>g.primary===initial || g.members.some(m=>m.name===initial));
    const seed=registry.candidates.find(c=>c.name===initial);
    if(group?.mode==='local'){dialog.remove();openLocalRoot(parent,group);return;}
    start(group,group?null:seed);dialog.showModal();
    return dialog;
  }

  function switcher(header,group,member,tab){
    if(group.directory && !memberTab(tab))return;
    const nav=el('nav',undefined,header);nav.className='group-repo-switch';nav.ariaLabel='프로젝트 그룹 저장소';
    const name=typeof member==='string'?member:member?.name || group.primary;
    for(const m of group.members){
      if(group.directory && !supports(m.kind,tab))continue;
      const target=supports(m.kind,tab)?tab:'files';
      const href=group.directory ? 'project/mac/'+encodeURIComponent(group.primary)+'/'+target+'/'+encodeURIComponent(m.name)
        : 'project/mac/'+encodeURIComponent(m.name)+'/'+target;
      const a=link(nav,m.label || m.name,href);
      a.title=[kinds[m.kind],m.repository || m.name].join(' · ');
      if(m.name===name)a.setAttribute('aria-current','page');
    }
    btn(nav,'그룹 편집',()=>edit(header,group.primary));
  }

  function github(parent,text,raw,repo){
    let url;
    try{url=new URL(raw);}catch{return;}
    const [owner,name,section]=url.pathname.slice(1).split('/');
    if(!repo || url.origin!=='https://github.com' || url.username || url.password || section!=='actions' ||
        (owner+'/'+name).toLowerCase()!==repo.toLowerCase())return;
    const link=el('a',text,parent);
    link.href=url.href;link.target='_blank';link.rel='noopener noreferrer';
    return link;
  }
  const states={completed:'완료',success:'성공',failure:'실패',cancelled:'취소',in_progress:'진행 중',queued:'대기 중',
    waiting:'대기 중',requested:'요청됨',skipped:'건너뜀',neutral:'중립',timed_out:'시간 초과',action_required:'조치 필요'};
  async function deployment(area,group,member){
    if(member.kind!=='ios')return;
    const view=el('div',undefined,area);view.className='group-workflow';
    const head=el('div',undefined,view);head.className='group-run-heading';
    el('h3',/testflight/i.test(member.workflow || '')?'TestFlight 워크플로':'iOS 워크플로 실행 기록',head);
    const status=el('p','',view);status.setAttribute('role','status');
    const content=el('div',undefined,view);
    const refresh=button(head,'실행 기록 새로고침',load);
    async function load(){
      if(refresh.disabled)return;
      refresh.disabled=true;status.textContent='GitHub Actions 실행 기록을 조회하는 중…';
      try{
        const data=await api(path(group.primary)+'/runs/'+encodeURIComponent(member.name));
        if(!view.isConnected)return;
        content.replaceChildren();
        const repo=data.repository || member.repository;
        const details=el('p',[repo,data.workflow,data.branch].filter(Boolean).join(' · '),content);
        if(data.workflowUrl){details.append(' ');github(details,'GitHub Actions에서 열기 ↗',data.workflowUrl,repo);}
        const runs=data.runs || [];
        status.textContent=runs.length?'GitHub Actions 실행 기록 '+runs.length+'건':'조회 조건에 맞는 GitHub Actions 실행 기록이 없습니다.';
        if(!runs.length)return;
        const list=el('ol',undefined,content);list.className='group-run-list';
        for(const run of runs){
          const item=el('li',undefined,list);
          const date=new Date(run.createdAt || '');
          const result=run.conclusion || run.status;
          const n=run.number ?? run.runNumber;
          const attempt=run.attempt ?? run.runAttempt;
          const title=[n?'#'+n:'',run.displayTitle || run.workflowName || '워크플로 실행'].filter(Boolean).join(' · ');
          if(!github(item,title,run.url,repo))el('strong',title,item);
          el('small',[states[result] || result,attempt?'시도 '+attempt:'',run.headBranch,
            run.headSha?.slice(0,8),Number.isFinite(date.valueOf())?date.toLocaleString('ko-KR'):''].filter(Boolean).join(' · '),item);
        }
      }catch(error){if(view.isConnected)status.textContent=(content.childElementCount?'기록 갱신 실패 · ':'')+error.message;}
      finally{refresh.disabled=false;}
    }
    await load();
  }
  return {inventory,edit,openLocalRoot,supports,memberTab,switcher,deployment};
})();
