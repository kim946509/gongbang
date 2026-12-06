window.renderFolderImport=async function renderFolderImport(root,options={}){
  const {roots}=await api('/api/local-folders');
  const dialog=el('dialog',undefined,root);
  dialog.className='ops-dialog'; dialog.ariaLabel=options.mode==='github'?'GitHub 저장소 가져오기':'Mac 작업 폴더';
  const form=el('form',undefined,dialog);
  el('h2',dialog.ariaLabel,form);
  const mode=el('select',undefined,el('label','시작 방식',form));
  el('option','기존 폴더 복사',mode).value='copy';el('option','빈 프로젝트',mode).value='blank';
  el('option','GitHub 저장소 복제',mode).value='github';
  if(options.mode)mode.value=options.mode;
  if(options.onCreated && mode.value==='github')mode.disabled=true;
  const name=el('input',undefined,el('label','공방 프로젝트 이름',form));name.required=true;name.maxLength=40;
  const pathLabel=el('label','가져올 폴더',form);
  const path=el('input',undefined,pathLabel); path.required=true;path.placeholder=roots[0]?roots[0]+'/my-project':'절대 경로';
  const repoLabel=el('label','GitHub 저장소',form);
  const repo=el('input',undefined,repoLabel);repo.placeholder='소유자/저장소';
  repo.onchange=()=>{if(!name.value)name.value=repo.value.split('/').at(-1).toLowerCase()};
  const branchLabel=el('label','시작 브랜치',form);
  const branch=el('input',undefined,branchLabel);branch.placeholder='저장소 기본 브랜치';
  const help=el('p','가져올 수 있는 개발 경로 · '+(roots.join(', ')||'없음'),form);
  const info=el('p','Git 폴더는 현재 커밋을 복사합니다. 일반 폴더는 16 MiB 이하의 소스 파일을 복사하며 숨김 파일·링크·키 파일은 제외합니다. 이후 편집은 공방 작업 사본에 저장됩니다.',form);
  const dev=!options.onCreated && window.ProjectDevServices?.fields(form,[],()=>[{name:name.value.trim(),label:name.value.trim()||'Mac 작업 폴더'}]);
  name.addEventListener('input',()=>dev&&dev.sync());
  const status=el('p','',form); status.setAttribute('role','status');
  mode.onchange=()=>{
    pathLabel.hidden=help.hidden=info.hidden=path.disabled=mode.value!=='copy';
    repoLabel.hidden=branchLabel.hidden=repo.disabled=branch.disabled=mode.value!=='github';
    repo.required=mode.value==='github';
  };
  mode.onchange();
  const cancel=el('button','취소',form);cancel.type='button';cancel.onclick=()=>dialog.close();
  const save=el('button',options.mode==='github'?'저장소 가져오기':'작업 폴더 만들기',form);save.type='submit';save.className='primary';
  form.onsubmit=async e=>{e.preventDefault();if(save.disabled)return;save.disabled=cancel.disabled=true;
    try{const p=await api('/api/local-folders',{mode:mode.value,name:name.value.trim(),directory:path.value.trim(),repository:repo.value.trim(),branch:branch.value.trim(),...(dev&&dev.values().length?{devServices:dev.values()}:{})}); dialog.close();if(options.onCreated){await options.onCreated(p);return}location.hash='project/mac/'+encodeURIComponent(p.name)+'/files';}
    catch(err){status.textContent=err.message;}finally{save.disabled=cancel.disabled=false;}
  };
  dialog.oncancel=e=>{if(save.disabled)e.preventDefault();};
  dialog.onclose=()=>dialog.remove();dialog.showModal();
};
