const main = document.querySelector('#app');
const errorBox = document.querySelector('#err');
const sensitiveInputNotice='질문이나 참고 자료에 민감한 정보가 있어 보내지 않았습니다. 해당 값을 지우고 다시 보내세요.';
const hostNames = { mac: 'Mac', mini: '미니 PC' };
function showAccountName(name) {
  const label = document.querySelector('#account-name');
  const initials = document.querySelectorAll('[data-initials]');
  if(label)label.textContent=name;
  for(const icon of initials)icon.textContent=Array.from(name).slice(0,2).join('');
}
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {cache:'no-store'} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) {
    const error=Error(data.error || '요청에 실패했습니다.');
    error.code=data.code;throw error;
  }
  if(body!==undefined && path.endsWith('/save')){
    const projectBase=path.slice(0,-4);
    window.dispatchEvent(new CustomEvent('studio:source-saved',{detail:projectBase}));
    if('BroadcastChannel' in window){
      const channel=new BroadcastChannel('gongbang-source-saved');
      channel.postMessage(projectBase);channel.close();
    }
  }
  return data;
}
function el(tag, text, parent) {
  const node = document.createElement(tag);
  if (tag === 'select') node.className='select';
  if (text !== undefined) node.textContent = text;
  if (parent) parent.append(node);
  return node;
}
function btn(parent,text,action) {
  const button=el('button',text,parent);
  button.onclick=async()=>{button.disabled=true;errorBox.textContent='';try{await action()}catch(e){if(button.isConnected)errorBox.textContent=e.message}finally{button.disabled=false}};
  return button;
}
function link(parent,text,hash) {
  const a=el('a',text,parent);a.href='#'+hash;return a;
}
function panel(parent) { const box=el('section',undefined,parent);box.className='panel';return box }
const inks=['#d9edaa','#effff1','#513521','#f1f5fc','#3e3350','#e1ffe8'];
const colors=['#263423','#234f48','#ecdbb5','#36445d','#decee7','#213d39'];
function paintProjectArt(grid){grid.querySelectorAll('canvas[data-art]').forEach(el=>{
 const k=Number(el.dataset.art),w=600,h=330;el.width=w;el.height=h;const g=el.getContext('2d');g.fillStyle=colors[k];g.fillRect(0,0,w,h);g.strokeStyle=inks[k];g.globalAlpha=.42;g.lineWidth=1.6;
 for(let i=0;i<48;i++){g.beginPath();
 if(k===0){g.ellipse(530,270,40+i*6,24+i*4,-.62,0,Math.PI*2)}
 if(k===1){for(let x=0;x<=w;x+=5){let y=155+Math.sin(x/79+i*.052)*59+i*2.6;x?g.lineTo(x,y):g.moveTo(x,y)}}
 if(k===2){g.moveTo(i*14-150,h);g.bezierCurveTo(270,215,300,80,330+i*12,-10)}
 if(k===3){g.moveTo(i*22-200,0);g.lineTo(i*22+90,h);g.moveTo(0,i*16);g.lineTo(w,i*16-130)}
 if(k===4){g.arc(550,20,26+i*7,0,Math.PI*2);g.moveTo(0,310);g.arc(0,310,12+i*3,0,Math.PI*2)}
 if(k===5){for(let x=0;x<=w;x+=6){let y=60+i*5-55*Math.exp(-(((x-380-i*2)/53)**2));x?g.lineTo(x,y):g.moveTo(x,y)}}
 g.stroke()}
})}
function viewTitle(root, name, description){
  const title=el('div',undefined,root);title.className='title';
  const text=el('div',undefined,title);
  el('h1',name,text);el('p',description,text);
  return title;
}
function projectEntries(groups,inventory,services=[]){
  const managed=new Map(inventory.projects.map(spec=>[spec.name,spec]));
  const states=new Map(services.map(item=>[item.host+'/'+item.name,item.running]));
  return groups.flatMap(group=>{
    const names=new Set(group.projects);
    if(group.host==='mac')for(const name of managed.keys())names.add(name);
    return [...names].sort((a,b)=>a.localeCompare(b,'ko')).flatMap(name=>{
      if(group.host==='mini' && managed.get(name)?.migratedFrom==='mini')return [];
      const spec=group.host==='mac'?managed.get(name):null;
      return [{host:group.host,name,spec,running:states.get(group.host+'/'+name),
        path:spec?.workspacePath || (group.root ? group.root+'/'+name : '관리 작업 폴더 · '+name),
        href:'project/'+group.host+'/'+encodeURIComponent(name)+'/'+(spec && spec.phase!=='ready'?'manage':'files')}];
    });
  });
}
function groupedEntries(entries,groups){
  const membership=new Map();
  for(const group of groups)for(const member of group.members)membership.set(member.name,group);
  const local=new Map(entries.filter(p=>p.host==='mac').map(p=>[p.name,p]));
  const missing=groups.filter(g=>g.directory && !local.has(g.primary)).map(g=>({
    host:'mac',name:g.primary,href:'project/mac/'+encodeURIComponent(g.primary)+'/files'
  }));
  return [...entries,...missing].flatMap(p=>{
    const group=p.host==='mac' && membership.get(p.name);
    if(!group)return [p];
    if(p.name!==group.primary)return [];
    const servers=group.members.filter(m=>m.kind==='server');
    const states=servers.map(m=>local.get(m.name)?.running);
    let running=null;
    if(states.includes(true))running=true;
    else if(states.length && states.every(value=>value===false))running=false;
    return [{...p,path:group.directory||p.path,group,running,displayName:group.title,statusName:group.mode==='local'?'원본 폴더':servers.length?runtimeLabel(running):'서버 없음'}];
  });
}
function loadProjectGroups(){
  return window.ProjectGroups?ProjectGroups.inventory():Promise.resolve({groups:[],candidates:[]});
}
function runtimeLabel(running){return running===true?'실행 중':running===false?'중지됨':'상태 미확인'}
function servicePill(parent,running,statusName){
  el('span',statusName||runtimeLabel(running),parent).className='pill'+(running===true?'':' muted');
}
function fitProjectTerminal(area,header,strip,nav){
  function fit(){
      const top=area.getBoundingClientRect().top + window.scrollY;
      area.style.setProperty('--terminal-top',Math.max(0,top+16)+'px');
    }
    const size=new ResizeObserver(fit);
    for(const part of [header,strip,nav])size.observe(part);
    window.addEventListener('resize',fit);
    area.addEventListener('studio:dispose',()=>{size.disconnect();window.removeEventListener('resize',fit)},{once:true});
  fit();
}
function disposeRegion(node){
  const selector='.panel,.personal-room,.manager-room,.host-log-reader';
  const panels=node.matches(selector)?[node,...node.querySelectorAll(selector)]:node.querySelectorAll(selector);
  for(const panel of panels)panel.dispatchEvent(new Event('studio:dispose'));
}
function projectRead(state,key,load,maxAge=30000){
  const stored=state.reads.get(key);
  if(stored && Date.now()-stored.time<maxAge)return stored.value;
  const value=Promise.resolve().then(load);
  const record={time:Date.now(),value};state.reads.set(key,record);
  value.catch(()=>{if(state.reads.get(key)===record)state.reads.delete(key)});
  return value;
}
function projectFrame(root,host){
  const header=el('div',undefined,root);header.className='project-heading';
  const title=el('h1',undefined,header);
  const strip=el('div',undefined,root);strip.className='project-strip';
  const locationBox=el('div',undefined,strip);locationBox.className='project-workspace-meta';
  const hostLine=el('div',undefined,locationBox);hostLine.append('작업 호스트　');
  link(hostLine,hostNames[host],'hosts/'+host);hostLine.append('　·　'+(host==='mac'?'로컬':'SSH / SFTP'));
  const branch=el('span',undefined,hostLine),path=el('code',undefined,locationBox);
  const actions=el('div',undefined,strip);actions.className='runtime-actions';
  const tabbar=el('div',undefined,root);tabbar.className='project-tabbar';
  const nav=el('nav',undefined,tabbar);nav.className='project-tabs';nav.ariaLabel='프로젝트 보기';
  const expand=el('button',undefined,tabbar);
  expand.type='button';expand.className='project-expand';
  expand.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/></svg>';
  function fullscreenState(){
    const on=document.fullscreenElement===root || root.classList.contains('project-expanded');
    expand.title=expand.ariaLabel=on?'프로젝트 전체화면 종료':'프로젝트 전체화면';
    expand.setAttribute('aria-pressed',String(on));
  }
  function escapeExpanded(event){
    if(event.key==='Escape' && root.classList.contains('project-expanded') && !document.fullscreenElement &&
       !root.querySelector('.ide-expanded, .terminal-expanded, dialog[open], [aria-modal="true"]:not([hidden])')){
      root.classList.remove('project-expanded');fullscreenState();expand.focus();
    }
  }
  expand.onclick=async()=>{
    if(document.fullscreenElement===root)await document.exitFullscreen();
    else if(root.classList.contains('project-expanded'))root.classList.remove('project-expanded');
    else try{await root.requestFullscreen()}catch{if(root.isConnected)root.classList.add('project-expanded')}
    fullscreenState();
  };
  root.addEventListener('fullscreenchange',fullscreenState);
  root.addEventListener('keydown',escapeExpanded);
  fullscreenState();
  return {header,title,strip,branch,path,actions,nav,tabbar};
}
async function loadProjectCover(art, endpoint, cache) {
  if(!cache.has(endpoint))cache.set(endpoint,api(endpoint).catch(()=>({})));
  const {url}=await cache.get(endpoint);
  if(!url || !art.isConnected)return;
  const image=new Image();
  image.alt='';image.referrerPolicy='no-referrer';
  image.onload=()=>{if(art.isConnected)art.replaceChildren(image)};
  image.src=url;
}
async function projectList(root){
  const [groups,inventory,services,collection]=await Promise.all([api('/api/projects'),ProjectOps.inventory(),api('/api/project-services').catch(()=>[]),loadProjectGroups()]);
  const projects=groupedEntries(projectEntries(groups,inventory,services),collection.groups);
  const heading=viewTitle(root,'프로젝트','작업할 프로젝트를 선택하거나 새 작업 공간을 만드세요.');
  const commands=el('div',undefined,heading);commands.className='project-list-actions';
  const imports=el('details',undefined,commands);imports.className='project-imports';
  const trigger=el('summary','가져오기',imports);trigger.append(studioIcon('chevron-down'));
  const choices=el('div',undefined,imports);
  btn(choices,'GitHub에서 가져오기',()=>{imports.open=false;ProjectOps.wizard(root,inventory,'import')});
  btn(choices,'GitHub 소스만 가져오기',()=>{imports.open=false;return renderFolderImport(root,{mode:'github'})});
  if(window.ProjectGroups)btn(choices,'기존 폴더 그대로 열기',()=>{imports.open=false;ProjectGroups.openLocalRoot(root)});
  btn(choices,'Mac 작업 폴더',()=>{imports.open=false;return renderFolderImport(root)});
  imports.onkeydown=e=>{if(e.key==='Escape'){imports.open=false;trigger.focus()}};
  imports.onfocusout=e=>{if(!imports.contains(e.relatedTarget))imports.open=false};
  if(window.ProjectGroups)btn(commands,'저장소 묶기',()=>ProjectGroups.edit(root));
  btn(commands,'＋ 새 프로젝트',()=>ProjectOps.wizard(root,inventory,'new')).className='primary';
  const toolbar=el('div',undefined,root);toolbar.className='toolbar project-filter';
  const filters=el('div',undefined,toolbar);filters.className='filters';
  const search=el('input',undefined,toolbar);search.type='search';search.placeholder='⌕　프로젝트 또는 호스트 검색';search.ariaLabel='프로젝트 또는 호스트 검색';
  for(const group of groups)if(group.error)el('p',hostNames[group.host]+' · '+group.error,root);
  const grid=el('div',undefined,root);grid.className='grid';grid.id='cards';
  const covers=new Map();
  const observer=new IntersectionObserver(entries=>{
    for(const entry of entries)if(entry.isIntersecting){
      observer.unobserve(entry.target);
      loadProjectCover(entry.target,entry.target.dataset.cover,covers);
    }
  },{rootMargin:'150px'});
  let filter='전체';
  for(const label of ['전체','실행 중','중지됨','상태 미확인','서버 없음','원본 폴더']){
    const count=projects.filter(p=>label==='전체'||(p.statusName||runtimeLabel(p.running))===label).length;
    if(['상태 미확인','서버 없음','원본 폴더'].includes(label)&&!count)continue;
    const b=btn(filters,label+' '+count,()=>{filter=label;draw()});b.dataset.filter=label;
  }
  function draw(){
    const term=search.value.trim().toLocaleLowerCase();observer.disconnect();grid.replaceChildren();
    for(const b of filters.children){b.classList.toggle('selected',b.dataset.filter===filter);b.setAttribute('aria-pressed',String(b.dataset.filter===filter))}
    projects.forEach(({name,displayName,host,spec,running,href,group,statusName,path},i)=>{
      if((filter!=='전체'&&(statusName||runtimeLabel(running))!==filter)||
          ![name,displayName,hostNames[host],spec?.repository,hostNames[spec?.target],...(group?.members||[]).flatMap(m=>[m.name,m.repository,m.label])].join(' ').toLocaleLowerCase().includes(term))return;
      const card=link(grid,'',href);card.className='card project-card';
      const art=el('div',undefined,card);art.className='art';const pattern=i%inks.length;art.style.color=inks[pattern];art.style.backgroundColor=colors[pattern];
      const canvas=el('canvas',undefined,art);canvas.dataset.art=pattern;canvas.setAttribute('aria-hidden','true');
      el('small',group?'PROJECT':spec?.framework?.toUpperCase()||'PROJECT',art);
      const word=el('strong',displayName||name,art);if((displayName||name).length>13)word.className='long-name';
      el('span','↗',art).className='corner';
      art.dataset.cover='/api/projects/'+host+'/'+encodeURIComponent(name)+'/cover';
      observer.observe(art);
      const info=el('div',undefined,card);info.className='info';
      const row=el('div',undefined,info);row.className='row';el('h3',displayName||name,row);servicePill(row,running,statusName);
      el('p',group?.mode==='local'?group.directory:group?group.members.map(m=>m.label).join(' · '):spec?.repository||path,info);
      el('div',['▣ '+hostNames[host],group?'저장소 '+group.members.length+'개':spec?.workBranch?'⑂ '+spec.workBranch:''].filter(Boolean).join('　·　'),info).className='meta';
    });
    if(!grid.children.length)el('p',projects.length?'조건에 맞는 프로젝트가 없습니다.':'등록된 프로젝트가 없습니다.',grid);
    paintProjectArt(grid);
  }
  search.oninput=draw;draw();
}
let hostSnapshot, hostChecked=0;
function readHosts(){
  if(!hostSnapshot || Date.now()-hostChecked>30000){
    hostChecked=Date.now();
    hostSnapshot=api('/api/hosts').catch(error=>{hostSnapshot=null;throw error});
  }
  return hostSnapshot;
}
async function hostsPage(root,selected){
  const [hosts,folders,inventory,collection]=await Promise.all([readHosts(),api('/api/projects'),ProjectOps.inventory(),loadProjectGroups()]);
  const projects=groupedEntries(projectEntries(folders,inventory),collection.groups);
  if(!selected){
    viewTitle(root,'호스트','장비를 선택해 소스, 컨테이너와 연결 자원을 확인하세요.');
    const grid=el('div',undefined,root);grid.className='grid host-grid';
    for(const host of hosts){
      const card=link(grid,'','hosts/'+host.id);card.className='panel';
      el('h2',host.name+' ↗',card);
      const info=el('p',undefined,card);el('i',undefined,info).className='dot'+(host.online?'':' off');
      info.append((host.online?'온라인':'오프라인')+' · 프로젝트 '+projects.filter(p=>p.host===host.id).length+'개');
    }
    return;
  }
  const host=hosts.find(item=>item.id===selected);
  if(!host){viewTitle(root,'호스트를 찾을 수 없습니다.','등록된 장비를 선택하세요.');link(root,'호스트 목록','hosts');return}
  viewTitle(root,host.name,[host.online?'온라인':'오프라인',selected==='mac'?'공방 서버 · 로컬 파일 접근 · CLI':'원격 작업 호스트 · SSH',host.system].filter(Boolean).join(' · '));
  const box=title=>{const area=panel(root);el('h3',title,area);return area};
  const sources=box('소스 프로젝트');
  const local=projects.filter(p=>p.host===selected);
  if(!local.length)el('p',folders.find(f=>f.host===selected)?.error||'등록된 프로젝트가 없습니다.',sources);
  for(const project of local){
    const row=el('div',undefined,sources);row.className='resource';link(row,(project.displayName||project.name)+' ↗',project.href);el('code',project.path,row);
  }
  const containers=box('컨테이너');
  if(!host.containers?.length)el('p',host.error||'컨테이너가 없습니다.',containers);
  for(const c of host.containers||[]){
    const row=el('div',undefined,containers);row.className='host-container';
    const info=el('div',undefined,row);el('strong',c.Names,info);el('small',c.Image+' · '+c.Status,info);
    const log=el('div',undefined,row);log.className='project-view host-log-reader';log.hidden=true;
    const toggle=btn(row,'로그',async()=>{
      if(!log.hidden){
        log.dispatchEvent(new Event('studio:dispose'));log.hidden=true;log.replaceChildren();
        toggle.textContent='로그';toggle.setAttribute('aria-expanded','false');return;
      }
      log.hidden=false;toggle.textContent='로그 닫기';toggle.setAttribute('aria-expanded','true');
      await renderMonitoring(host.id,c.Names,log,'logs',async()=>{
        const result=await api('/api/hosts/'+host.id+'/logs/'+c.ID);
        return {logs:result.text,target:host.id};
      });
    });toggle.setAttribute('aria-expanded','false');
  }
  const resources=box('배포 프로젝트와 연결 자원');
  const deployments=inventory.projects.filter(p=>p.target===selected);
  if(!deployments.length)el('p','지정된 배포 프로젝트가 없습니다.',resources);
  for(const p of deployments){
    const row=el('div',undefined,resources);row.className='resource';
    link(row,p.name+' ↗',ProjectOps.projectHash(p.name));
    el('span',[p.resource==='postgres'?'PostgreSQL':'',p.cache==='redis'?'Redis':''].filter(Boolean).join(' · ')||(p.mode==='import'?'기존 인프라 유지':'별도 자원 없음'),row);
  }
}
async function projectPage(root,host,name,tab='files',requestedMember,selected){
  if(root.projectState?.frame && !root.contains(root.projectState.frame.header))delete root.projectState;
  const state=root.projectState || (root.projectState={version:0,reads:new Map()});
  const ticket=++state.version, requestedHash=location.hash;
  const current=()=>root.isConnected && root.projectState===state && state.version===ticket && location.hash===requestedHash;
  const collection=host==='mac'?await projectRead(state,'groups',loadProjectGroups):{groups:[]};
  if(!current())return;
  const group=collection.groups.find(g=>g.primary===name || g.members.some(m=>m.name===name));
  state.names=group?group.members.map(m=>m.name):[name];
  const physical=Boolean(group?.directory);
  const tabs={files:'소스',readme:'README',preview:'미리보기',terminal:'터미널',info:'정보',git:'Git',erd:'ERD',flow:'소스 흐름',architecture:'아키텍처',tests:'테스트',deploy:'배포',logs:'로그',monitoring:'모니터링'};
  const aliases={insights:'erd',runtime:'deploy',manage:'info',monitor:'monitoring'};
  const requested=tabs[tab]?tab:aliases[tab]||'files';
  const shared=physical && ['files','preview','terminal','info','flow','architecture'].includes(tab);
  const canonical=physical?group.primary:name;
  const routeBase='project/'+host+'/'+encodeURIComponent(canonical)+'/';
  const docQuery=tab==='readme' && requestedHash.includes('?')?requestedHash.slice(requestedHash.indexOf('?')):'';
  if(group?.mode==='local' && tab==='manage'){location.replace('#'+routeBase+requested);return}
  if(physical && !tabs[tab] && !aliases[tab]){location.replace('#'+routeBase+'files');return}
  const eligible=group?.members.filter(m=>ProjectGroups.supports(m.kind,requested))||[];
  let member=group?.members.find(m=>m.name===name);
  if(physical){
    const preferred=requestedMember || name;
    member=eligible.find(m=>m.name===preferred) || eligible.find(m=>m.kind==='server') || eligible[0];
    if(!member){location.replace('#'+routeBase+'files');return}
    if(name!==canonical || (shared && requestedMember) || (requestedMember && requestedMember!==member.name)){
      location.replace('#'+routeBase+tab+(!shared && member.name!==canonical?'/'+encodeURIComponent(member.name):'')+docQuery);return;
    }
  }
  const active=physical||!member||ProjectGroups.supports(member.kind,requested)?requested:'files';
  const project=physical?member.name:name,encoded=encodeURIComponent(project);
  const base='/api/projects/'+host+'/'+encoded+'/',operation='/api/operations/'+encoded;
  const workspace=physical?'/api/project-groups/'+encodeURIComponent(canonical)+'/workspace/':null;
  const gitBase=physical?workspace+encoded+'/':base;
  const hostless=member && member.kind!=='server';
  const spec=shared||hostless?null:await projectRead(state,'spec/'+project,()=>ProjectOps.lookup(project));
  if(!current())return;
  if(spec?.phase && spec.phase!=='ready')state.reads.delete('spec/'+project);
  if(host==='mini'&&spec?.migratedFrom==='mini'){
    location.replace('#project/mac/'+encoded+'/'+encodeURIComponent(tab)+docQuery);return;
  }
  const managed=host==='mac' && !hostless?spec:null;
  const href=id=>routeBase+id+(physical && ProjectGroups.memberTab(id) && !shared &&
    member.name!==canonical && ProjectGroups.supports(member.kind,id)?'/'+encoded:'');
  const supported=Object.keys(tabs).filter(id=>physical?group.members.some(m=>ProjectGroups.supports(m.kind,id)):
    !member || ProjectGroups.supports(member.kind,id));
  const viewsKey='views/'+host+'/'+canonical;
  const previewEndpoint='/api/project-preview/'+(physical?'group':host)+'/'+encodeURIComponent(canonical);
  let preferences={configured:false,hiddenTabs:[],previewUrl:'',revision:0}, previewMeta=null;
  if(window.ProjectViews){
    [preferences,previewMeta]=await Promise.all([
      projectRead(state,viewsKey,()=>ProjectViews.load(host,canonical)),
      projectRead(state,'preview/'+previewEndpoint,()=>host==='mini'
        ?api(base+'files').then(paths=>({kind:paths.some(p=>/\.html?$/i.test(p))?'html':'none'}))
        :api(previewEndpoint)).catch(()=>null)
    ]);
    if(!current())return;
  }
  const defaultHidden=(previewMeta?.kind==='none' && managed?.framework!=='web')?['preview']:[];
  const visible=supported.filter(id=>!window.ProjectViews || ProjectViews.visible(id,preferences,defaultHidden));
  if(visible.length && !visible.includes(active)){location.replace('#'+href(visible[0]));return}
  if(active!==requested){location.replace('#'+href(active));return}
  root.classList.add('project-detail');
  root.dataset.projectTitle=group?.title||project;
  delete root.dataset.menuMember;delete root.dataset.memberLabel;
  if(physical && ProjectGroups.memberTab(active) && member){
    root.dataset.menuMember=member.name;root.dataset.memberLabel=member.label;
  }
  const frame=state.frame || (state.frame=projectFrame(root,host));
  const {header,title,strip,branch,path,actions,nav}=frame;
  if(title.textContent!==root.dataset.projectTitle)title.textContent=root.dataset.projectTitle;
  const crumb=document.querySelector('#crumb');
  const crumbTitle=group?(physical?group.title:group.title+' / '+member.label):project;
  if(crumb && crumb.textContent!==crumbTitle)crumb.textContent=crumbTitle;
  const switcher=group && group.mode!=='local' && (!physical || ProjectGroups.memberTab(active));
  const canBind=!group && host==='mac' && window.ProjectGroups && collection.candidates.some(c=>c.name===project);
  const viewsSaved=()=>{
    state.reads.delete(viewsKey);
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  };
  const editViews=()=>ProjectViews.edit(root,host,canonical,preferences,viewsSaved,supported,defaultHidden);
  const editAddress=()=>ProjectViews.editAddress(root,host,canonical,preferences,viewsSaved);
  const dev=host==='mac' && window.ProjectDevServices && window.ProjectViews?{
    endpoint:'/api/dev-services/'+(physical?'group':'mac')+'/'+encodeURIComponent(canonical),
    services:preferences.devServices||[],configure:()=>ProjectDevServices.configure(area,{project:canonical,preferences,
      members:physical?group.members:[{name:canonical,label:project}],saved:viewsSaved})}:null;
  if(window.ProjectViews){
    if(!frame.options){
      const button=frame.options=el('button',undefined,frame.tabbar);button.type='button';
      button.className='project-tab-options';button.title='프로젝트 탭 설정';button.ariaLabel='프로젝트 탭 설정';
      button.setAttribute('aria-haspopup','dialog');
      button.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><use href="/studio-icons.svg#sliders-horizontal"></use></svg>';
    }
    frame.options.onclick=editViews;
  }
  const headerKey=JSON.stringify([group?.primary,group?.revision,switcher?active:'',shared && active==='info',managed?.repository,canBind,preferences.revision,supported,defaultHidden]);
  if(frame.headerKey!==headerKey){
    for(const child of [...header.children])if(child!==title)child.remove();
    if(switcher)ProjectGroups.switcher(header,group,member,active);
    if(physical && shared && active==='info'){
      if(group.mode==='local')btn(header,'원본 폴더 설정',()=>ProjectGroups.openLocalRoot(root,group));
      else btn(header,'프로젝트 구성',()=>ProjectGroups.edit(root,canonical));
    }
    if(!group && managed?.repository)el('p',managed.repository,header);
    if(canBind)btn(header,'저장소 묶기',()=>ProjectGroups.edit(root,project));
    frame.headerKey=headerKey;
  }else if(switcher){
    for(const entry of header.querySelectorAll('.group-repo-switch a')){
      const parts=entry.hash.slice(1).split('/');
      if(decodeURIComponent(physical?parts[4]:parts[2])===member.name)entry.setAttribute('aria-current','page');
      else entry.removeAttribute('aria-current');
    }
  }
  const folder=physical?(shared||group.mode==='local'?group.directory:group.directory+'/'+member.folder):(managed?.workspacePath || '관리 작업 폴더 · '+project);
  if(path.textContent!==folder)path.textContent=folder;
  for(const [id,label] of Object.entries(tabs)){
    let a=nav.querySelector('[data-tab="'+id+'"]');
    if(!visible.includes(id)){a?.remove();continue}
    if(!a){
      const next=Object.keys(tabs).slice(Object.keys(tabs).indexOf(id)+1).map(key=>nav.querySelector('[data-tab="'+key+'"]')).find(Boolean);
      a=link(nav,label,href(id));a.dataset.tab=id;if(next)nav.insertBefore(a,next);
    }
    const target='#'+href(id);if(a.getAttribute('href')!==target)a.setAttribute('href',target);
    a.classList.toggle('active',id===active);
    if(id===active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');
  }
  const old=state.area?.closest('.desk-columns') || state.area;
  const focusedBody=old?.contains(document.activeElement);
  if(old){disposeRegion(old);old.remove()}
  const area=state.area=panel(root);area.classList.add('project-view');area.dataset.view=active;
  selected?.();
  if(focusedBody)nav.querySelector('[aria-current=page]')?.focus({preventScroll:true});
  const toggleChat=document.querySelector('#page-actions [data-screen-toggle]');
  if(toggleChat)toggleChat.hidden=active==='terminal';
  if(!visible.length){actions.hidden=true;el('p','표시할 탭을 탭 설정에서 선택하세요.',area);return}
  if(active!=='terminal')screenAssistant(root,['preview','readme'].includes(active)?'소스':active==='architecture'?'소스 흐름':tabs[active],[host,shared?canonical:project,tab].join('/'),area)
    .catch(e=>{if(area.isConnected)errorBox.textContent=e.message});
  actions.hidden=Boolean(shared);
  if(active==='info' && dev && tab!=='manage'){
    const target=el('div',undefined,area);
    const stop=ProjectDevServices.panel(target,dev,(url,label)=>ProjectDevServices.showPreview(target,url,label));
    area.addEventListener('studio:dispose',stop,{once:true});
  }
  if(active==='readme'){
    actions.hidden=true;
    const route='#'+href('readme'), params=new URLSearchParams(docQuery.slice(1));
    const path=params.get('doc'), heading=params.get('heading')||'';
    if(path || heading){
      const controls=el('div',undefined,area);controls.className='row';
      const home=el('a','README 처음',controls);home.href=route;
      if(history.state?.readmeBack===route){
        const back=el('button','문서 뒤로',controls);back.onclick=()=>history.back();
      }
    }
    const status=el('p','문서를 불러오는 중…',area);
    try{
      const doc=path?await api(gitBase+'chapter',{path}):await api(gitBase+'readme');
      if(!current())return;
      if(!doc.path){status.textContent='이 저장소의 루트에 README가 없습니다.';return}
      status.textContent=doc.path;status.className='readme-filename';
      window.renderProjectReadme(el('article',undefined,area),doc,{route,heading});
    }catch(error){if(current())status.textContent='문서를 열 수 없습니다. '+error.message}
    return;
  }
  if(active==='preview'){
    actions.hidden=true;
    if(window.ProjectViews){
      await renderWorkspacePreview(workspace||base,area,{endpoint:host==='mini'?null:previewEndpoint,
        meta:previewMeta,url:preferences.previewUrl,edit:editAddress,dev,share:'/preview?'+new URLSearchParams({host:physical?'group':host,project:canonical})});
    }else await renderProjectPreview(workspace||base,area);
    return;
  }
  if((active==='flow' || active==='architecture') && window.renderProjectGraph){
    actions.hidden=true;
    const graphPath='/api/project-graphs/'+(group?'group':host)+'/'+encodeURIComponent(group?.primary||canonical)+'/'+active;
    const graph=await api(graphPath);
    if(!current())return;
    return renderProjectGraph(area,active,graph,plan=>api(graphPath,plan));
  }
  if(shared && active!=='flow'){
    frame.context=null;actions.replaceChildren();branch.textContent=group.mode==='local'?'　·　원본 폴더':'　·　공동 작업 폴더';
    if(active==='files'){
      await sourceWorkbench(workspace,area,{host:'group',project:canonical,directory:group.directory,label:group.title,members:group.members});
    }else if(active==='terminal'){
      fitProjectTerminal(area,header,strip,nav);
      await renderTerminal('group',canonical,area);
    }else{
      el('h2','프로젝트 정보',area);el('p',group.directory,area);
      if(group.mode==='local'){
        if(member.repository)el('p',member.repository,area);
        return;
      }
      for(const m of group.members){
        const row=el('div',undefined,area);row.className='resource';
        link(row,m.label,routeBase+'git/'+encodeURIComponent(m.name));el('code',m.folder,row);
        el('span',m.repository,row);
      }
    }
    return;
  }
  const ready=!managed||managed.phase==='ready';
  const runtime='/api/runtime/'+host+'/'+encoded;
  const unmanagedMember=physical && !hostless && !managed;
  const contextKey=JSON.stringify([gitBase,folder,managed?.phase,member?.kind,Boolean(managed)]);
  if(frame.context?.key!==contextKey){
    actions.replaceChildren();
    const context=frame.context={key:contextKey};
    const indicator=el('span','실행 상태 조회 중',actions);indicator.className='project-state';
    branch.textContent='　·　브랜치 조회 중';
    let running=null;
    const toggle=btn(actions,'서비스 상태 확인',async()=>{
      if(running!==null){
        if(managed)await api(operation+(running?'/local-stop':'/local-run'),{});
        else await api(runtime,{action:running?'stop':'deploy'});
      }
      await context.runtime(0);
      if(frame.context===context)state.area.dispatchEvent(new Event('studio:runtime'));
    });
    toggle.disabled=true;
    context.runtime=(age)=>{
      if(hostless || unmanagedMember || !ready)return null;
      const result=projectRead(state,'runtime/'+runtime,()=>api(managed?operation+'/local-status':runtime),age);
      context.runtimeRead=result;
      result.then(data=>{
        if(frame.context!==context || context.runtimeRead!==result)return;
        running=managed?data.running:data.service?.state==='running';
        indicator.textContent=(managed?'Mac 개발 서비스':'프로젝트 서비스')+' · '+(running?(data.sourceMatchesWorkspace===false?'이전 작업 폴더에서 실행 중':'실행 중'):'중지됨');
        indicator.dataset.running=String(running);toggle.textContent=running?'서비스 중지':'서비스 시작';toggle.disabled=false;
      }).catch(()=>{if(frame.context===context && context.runtimeRead===result){indicator.textContent='실행 상태 미확인';toggle.disabled=false}});
      return result;
    };
    if(hostless || unmanagedMember || !ready){
      toggle.hidden=true;indicator.textContent=member?.kind==='local'?'원본 폴더':hostless?(member.kind==='ios'?'iOS 앱 · TestFlight':'공통 명세 · 배포 없음')
        :unmanagedMember?'운영 설정 필요':ProjectOps.phases[managed.phase]||managed.phase;
    }
  }
  const context=frame.context;
  const gitStatus=group?.mode==='local' && active!=='git'?Promise.resolve({versioned:false}):
    projectRead(state,'branch/'+gitBase,()=>api(gitBase+'git'),active==='git'?0:30000);
  context.branchRead=gitStatus;
  gitStatus.then(data=>{
    if(frame.context!==context || context.branchRead!==gitStatus)return;
    if(data.versioned===false){branch.textContent=active==='git'?'　·　Git 미사용':'　·　원본 폴더';return}
    const line=data.text?.split('\n')[0]?.replace(/^## /,'').split('...')[0];
    branch.textContent='　·　'+(line?'⑂ '+line:managed?.workBranch||'브랜치 미확인');
  }).catch(()=>{if(frame.context===context && context.branchRead===gitStatus)branch.textContent='　·　'+(managed?.workBranch||'브랜치 미확인')});
  const initialState=context.runtime(active==='tests'?0:15000);
  area.addEventListener('studio:state',()=>context.runtime(0));
  if(!ready){ProjectOps.manage(area,managed,'manage');return}
  if(tab==='manage' && managed){
    ProjectOps.manage(area,managed,'manage');
    if(managed.mode==='new')renderDeploymentRules(area,managed);
    return;
  }
  if(active==='files'){await sourceWorkbench(base,area);return}
  if(active==='terminal'){
    fitProjectTerminal(area,header,strip,nav);await renderTerminal(host,project,area);return;
  }
  if(active==='info'){
    el('h2','프로젝트 정보',area);
    const facts=el('dl',undefined,area);facts.className='project-facts';
    function fact(label,value){const row=el('div',undefined,facts);el('dt',label,row);return el('dd',value,row)}
    fact('프로젝트 유형',({ios:'iOS 앱',docs:'공통 명세'})[member?.kind]||({spring:'Spring Boot',node:'Node.js',python:'Python',web:'정적 웹'})[managed?.framework]||'작업 폴더');
    const branchFact=fact('브랜치',managed?.workBranch||'조회 중');gitStatus.finally(()=>{branchFact.textContent=branch.textContent.replace(/^⑂ /,'')}).catch(()=>{});
    link(fact('작업 호스트'),hostNames[host],'hosts/'+host);fact('배포 대상',hostless?(member.kind==='ios'?'TestFlight':'배포 없음'):hostNames[managed?.target||host]);
    el('code',folder,fact('소스 폴더'));if(member?.repository||managed?.repository)fact('원본 저장소',member?.repository||managed.repository);
    if(hostless){
      if(member.workflow)fact('배포 워크플로',member.workflow);
      if(member.branch)fact('워크플로 브랜치',member.branch);
      return;
    }
    el('h3','연결 자원',area);
    const resources=[(managed?.resource==='postgres'||managed?.schemaContainer)&&'PostgreSQL',managed?.cache==='redis'&&'Redis',managed?.container].filter(Boolean);
    if(!resources.length)el('p','등록된 연결 자원이 없습니다.',area);
    for(const name of resources)el('div',name,area).className='resource';
    const more=el('div',undefined,area);more.className='project-links';
    if(managed)link(more,'프로젝트 관리',href('manage'));
    link(more,'소스 미리보기',href('preview'));
    return;
  }
  if(active==='git'){
    const initialGit=await gitStatus;
    if(!current())return;
    if(initialGit.versioned===false){
      el('h2','원본 파일 변경',area);
      el('p','이 폴더는 Git을 사용하지 않습니다. 공방에서 열 수 있는 60KB 이하 텍스트 파일을 첫 조회 때 기록한 해시와 비교합니다.',area);
      const updated=el('p',undefined,area),list=el('ul',undefined,area);
      const files=el('details',undefined,area),label=el('summary',undefined,files),paths=el('ul',undefined,files);
      function draw(result){
        updated.textContent='비교 기준 '+new Date(result.baselineAt*1000).toLocaleString('ko-KR')+' · 변경 '+result.changes.length+'개'
          +(result.partial?' · 읽을 수 있는 범위만 비교':'');
        list.replaceChildren();
        for(const change of result.changes)el('li',change.status+' · '+change.path,list);
        label.textContent='비교한 소스 파일 '+result.files.length+'개';
        paths.replaceChildren();for(const file of result.files)el('li',file,paths);
      }
      draw(initialGit);
      btn(area,'다시 비교',async()=>{
        const result=await api(gitBase+'git');
        if(!current())return;
        if(result.versioned!==false){await route();return}
        draw(result);
      });
      return;
    }
    el('h2','최근 커밋',area);const history=el('div',undefined,area);
    const statusBox=el('details',undefined,area);statusBox.open=true;el('summary','작업 트리',statusBox);
    const summary=el('pre',undefined,statusBox);const changes=el('details',undefined,area);el('summary','변경 내용',changes);
    const diff=el('pre',undefined,changes);
    async function loadGit(status){
      const [state,patch,commits]=await Promise.all([status||api(gitBase+'git'),api(gitBase+'diff'),api(gitBase+'history')]);
      summary.textContent=state.text;diff.textContent=patch.text||'추적 중인 파일의 diff가 없습니다.';
      history.replaceChildren();
      for(const c of commits){
        const row=el('div',undefined,history);row.className='project-commit';
        el('code',c.sha.slice(0,8),row);el('span',c.subject,row);el('time',c.date,row);
      }
      if(!commits.length)el('p','커밋 기록이 없습니다.',history);
    }
    if(initialGit.canCommit===false){
      el('p','연결된 작업 트리의 커밋은 로컬 Git에서 진행하세요.',area);
    }else{
      const form=el('div',undefined,area);form.className='project-commit-form';
      const message=el('input',undefined,form);message.placeholder='커밋 메시지';message.ariaLabel='커밋 메시지';
      btn(form,'모든 변경 커밋',async()=>{if(!message.value.trim()){message.focus();return}await api(gitBase+'commit',{message:message.value});message.value='';await loadGit()});
    }
    if(managed)ProjectOps.manage(area,managed,'git-actions');
    await loadGit(gitStatus);return;
  }
  if(active==='erd'||active==='flow'){
    const source=await api((group?.mode==='local'?workspace:base)+'insights'),combined=tab==='insights';
    if(!current())return;
    el('h2',active==='erd'?'데이터 구조와 관계':'소스 흐름',area);
    const controls=el('div',undefined,area);controls.className='project-links';
    const diagram=el('div',undefined,area);diagram.className='project-diagram';
    const showSource=()=>renderInsights(diagram,source,{mode:combined?null:active});
    showSource();
    if(active==='erd' && (managed?.resource==='postgres'||managed?.schemaContainer)){
      let version=0;
      const restore=btn(controls,'소스 분석 보기',()=>{version++;showSource();restore.hidden=true});
      restore.hidden=true;
      btn(controls,'배포 DB 스키마 읽기',async()=>{
        const request=++version,schema=await api(operation+'/schema',{});
        if(!diagram.isConnected||request!==version)return;
        renderInsights(diagram,schema,{liveSchema:true,mode:'erd'});restore.hidden=false;
      });
    }
    return;
  }
  if(active==='logs'||active==='monitoring'){
    if(hostless || unmanagedMember){
      el('h2',tabs[active],area);
      const subject=active==='logs'?'로그를':'측정값을';
      if(member.kind==='ios'){
        el('p','이 iOS 앱의 기기 '+subject+' 수집하는 서비스가 연결되어 있지 않습니다.',area);
        link(area,'iOS 빌드 기록 보기',href('deploy'));
      }else if(member.kind==='docs'){
        el('p','이 명세 저장소에는 '+subject+' 수집할 실행 서비스가 없습니다.',area);
      }else{
        el('p','이 서버 저장소에 배포 서비스를 연결하면 '+subject+' 확인할 수 있습니다.',area);
      }
      return;
    }
    if(group){
      const endpoint='/api/project-groups/'+encodeURIComponent(group.primary)+'/monitor/'+encoded+'/'+active;
      const preferences=state.monitorPreferences || (state.monitorPreferences=new Map());
      if(!preferences.has(endpoint))preferences.set(endpoint,{});
      await renderMonitoring(host,project,area,active,()=>api(endpoint),preferences.get(endpoint));
    }else await renderMonitoring(host,project,area,tab==='monitor'?'both':active);
    return;
  }
  if(unmanagedMember && ['deploy','tests'].includes(active)){
    el('p','이 저장소의 운영 설정을 연결하면 테스트, 배포와 서비스 상태를 확인할 수 있습니다.',area);return;
  }
  if(active==='tests'&&managed){
    el('h2','최근 테스트 결과',area);
    const status=el('p','조회 중…',area);status.setAttribute('role','status');
    const output=el('pre','',area);
    function draw(test){
      status.textContent=test?[(test.passed?'통과':'실패'),new Date(test.finished*1000).toLocaleString('ko-KR')].join(' · '):'실행한 테스트가 없습니다.';
      output.textContent=test?.output||'';output.hidden=!output.textContent;
    }
    const run=btn(area,'Mac에서 테스트',async()=>{
      status.textContent='테스트 실행 중…';
      try{draw(await api(operation+'/local-test',{}))}catch(e){status.textContent='테스트 실패';output.hidden=false;output.textContent=e.message}
    });
    run.className='primary';run.disabled=true;
    try{draw((await initialState).test)}finally{run.disabled=false}
    return;
  }
  if(active==='deploy' && hostless){await ProjectGroups.deployment(area,group,member);return}
  if(active==='tests'){await renderRuntime(host,project,area,'tests');return}
  if(managed){
    el('h2','배포',area);
    if(managed.mode==='new')renderDeploymentRules(area,managed,{expanded:true});
    ProjectOps.manage(area,managed,tab==='runtime'?'runtime':'deploy-actions');return;
  }
  el('h2','자동 배포 규칙',area);
  const control=el('div',undefined,area);const endpoint='/api/automation/'+host+'/'+encoded;
  function policy(data){
    control.replaceChildren();el('p',data.enabled?'공방에서 커밋하고 테스트를 통과하면 배포합니다.':'수동 배포로 설정되어 있습니다.',control);
    btn(control,data.enabled?'자동 배포 끄기':'테스트 통과 시 자동 배포 켜기',async()=>policy(await api(endpoint,{enabled:!data.enabled})));
    for(const [revision,status,detail] of data.jobs)el('p',revision+' · '+status+' '+detail,control);
  }
  policy(await api(endpoint));await renderRuntime(host,project,el('div',undefined,area),tab==='runtime'?'both':'deploy');
}
function appendReplyLinks(parent,text){
  window.renderReplyMarkdown(parent,text);
}
async function chatPage(root,id){
  await renderPersonalRoom(root,id);
}
async function overviewPage(root) {
  const [hosts,groups,inventory,services,collection]=await Promise.all([readHosts(),api('/api/projects'),ProjectOps.inventory(),api('/api/project-services').catch(()=>[]),loadProjectGroups()]);
  const heading=viewTitle(root,'워크스페이스','프로젝트의 작업 위치와 연결된 장비를 확인하세요.');
  btn(heading,'＋ 새 프로젝트',()=>ProjectOps.wizard(root,inventory)).className='primary';
  const section=text=>{const header=el('div',undefined,root);header.className='section-title';el('h2',text,header);return header};
  section('서버 연결');
  const network=el('div',undefined,root);network.className='network';
  for(const host of hosts){
    const local=host.id==='mac';
    if(network.children.length)el('div','SSH',network).className='wire';
    const node=link(network,'','hosts/'+host.id);node.className='node';
    el('span',local?'▣':'▤',node).className='node-icon';el('small',local?'공방 서버':'원격 작업 호스트',node);el('h2',host.name,node);
    el('p',(host.online?'온라인':'오프라인')+' · '+(local?'웹 UI · 로컬 작업':'원격 파일 · 컨테이너'),node);
  }
  link(section('프로젝트 작업 위치'),'전체 프로젝트 ↗','projects');
  const list=el('div',undefined,root);list.className='work-table';
  const legend=el('div',undefined,list);legend.className='work-row legend';
  for(const label of ['프로젝트 / 소스 경로','작업 호스트','런타임'])el('span',label,legend);
  const projects=groupedEntries(projectEntries(groups,inventory,services),collection.groups);
  for(const p of projects){
    const row=el('div',undefined,list);row.className='work-row';
    const project=link(row,'',p.href);el('b',p.displayName||p.name,project);el('small',p.group?.mode==='local'?p.path:p.group?p.group.members.map(m=>m.label).join(' · '):p.path,project);
    link(row,hostNames[p.host]+' ↗','hosts/'+p.host);servicePill(row,p.running,p.statusName);const enter=link(row,'↗',p.href);enter.className='enter';enter.ariaLabel=p.name+' 열기';
  }
  if(!projects.length)el('p','등록된 프로젝트가 없습니다.',list);
  for(const group of groups)if(group.error)el('p',hostNames[group.host]+' · '+group.error,root);
}
const menuTitles={manager:'공방 본부',overview:'개요',hosts:'호스트',project:'프로젝트',projects:'프로젝트',chat:'개인 작업실',tools:'도구',agents:'에이전트',settings:'개인 설정'};
const recentMenusKey='gongbang.recentMenus.v1';
let recentMenus=[];
try{
  const saved=JSON.parse(localStorage.getItem(recentMenusKey)||'[]');
  if(Array.isArray(saved))recentMenus=saved.filter(item=>typeof item?.path==='string' &&
    Object.hasOwn(menuTitles,item.path.split('/')[0]) && typeof item.label==='string').slice(0,7)
    .map(item=>item.path==='manager'?{...item,label:menuTitles.manager}:item);
}catch{}
function drawRecentMenus(current){
  const container=document.querySelector('#recent-menu-links');
  const existing=new Map([...container.children].map(a=>[a.getAttribute('href'),a]));
  container.parentElement.hidden=!recentMenus.length;
  for(const [index,item] of recentMenus.entries()){
    const hash='#'+item.path;
    const entry=existing.get(hash) || link(container,item.label,item.path);
    existing.delete(hash);
    if(entry.textContent!==item.label)entry.textContent=item.label;
    if(entry.title!==item.label)entry.title=item.label;
    if(current===item.path)entry.setAttribute('aria-current','page');else entry.removeAttribute('aria-current');
    const before=container.children[index];
    if(entry!==before){
      const focused=entry===document.activeElement;
      container.insertBefore(entry,before);
      if(focused)entry.focus({preventScroll:true});
    }
  }
  for(const stale of existing.values())stale.remove();
}
function recordMenu(root,page,host,name,tab,member){
  if(!Object.hasOwn(menuTitles,page))return;
  let path=page,label=menuTitles[page];
  if(page==='project'){
    if(!root.dataset.projectTitle)return;
    const active=root.querySelector('.project-tabs [aria-current=page]');
    if(!active)return;
    label=[root.dataset.projectTitle,active.textContent,root.dataset.memberLabel].filter(Boolean).join(' · ');
    path=[page,host,name,tab||'files',root.dataset.menuMember||member].filter(Boolean).map(encodeURIComponent).join('/');
  }else if(page==='hosts' && host){
    if(!Object.hasOwn(hostNames,host))return;
    path+='/'+encodeURIComponent(host);label=hostNames[host];
  }
  if(recentMenus[0]?.path!==path || recentMenus[0].label!==label){
    recentMenus=[{path,label},...recentMenus.filter(item=>item.path!==path)].slice(0,7);
    try{localStorage.setItem(recentMenusKey,JSON.stringify(recentMenus))}catch{}
  }
  drawRecentMenus(path);
}
let activeView,routeVersion=0;
async function route(event){
  if(event?.newURL && new URL(event.newURL).hash!==location.hash)return;
  const [routeName,host,name,tab,member]=location.hash.slice(1).split('?')[0].split('/').map(decodeURIComponent);
  const page=routeName || 'overview';
  const ticket=++routeVersion,entryHash=location.hash;
  const reuse=page==='project' && activeView?.page==='project' && activeView.host===host &&
    (activeView.name===name || activeView.root.projectState?.names?.includes(name));
  const root=reuse?activeView.root:el('div');
  const title=menuTitles[page]||'프로젝트';
  if(!reuse){
    disposeRegion(main);root.className='studio-view';
    document.querySelector('#page-actions').replaceChildren();main.replaceChildren(root);
    document.querySelector('#crumb').textContent=page==='project'?name:title;
  }else if(!event && root.projectState){
    root.projectState.reads.clear();
    if(root.projectState.frame)root.projectState.frame.context=null;
  }
  if(activeView?.page!==page){
    document.body.dataset.page=page;
    document.querySelector('.crumb-parent').textContent='Workspace';
    for(const nav of document.querySelectorAll('#studio-nav [data-nav]')){
      const active=nav.dataset.nav===(page==='project'?'projects':page);
      nav.classList.toggle('active',active);
      if(active)nav.setAttribute('aria-current','page');else nav.removeAttribute('aria-current');
    }
  }
  activeView={page,host,name,root};errorBox.textContent='';
  const current=()=>ticket===routeVersion && location.hash===entryHash && root.isConnected;
  if(page!=='project')recordMenu(root,page,host,name,tab,member);
  try{
    if(page==='project'){await projectPage(root,host,name,tab,member,()=>recordMenu(root,page,host,name,tab,member));return}
    if(page==='chat'){await chatPage(root,host);return}
    if(page==='manager'){await renderManagerRoom(root,host,name);return}
    const catalog=['tools','agents','settings'].includes(page);
    const center=el('div',undefined,root);
    if(catalog){
      await renderCatalog(page,center);
      if(page==='tools'||page==='agents')await renderDiscovery(page,el('div',undefined,center));
      if(page==='tools')await renderToolAssistant(el('div',undefined,center));
    }
    else if(page==='overview')await overviewPage(center);
    else if(page==='hosts')await hostsPage(center,host);
    else await projectList(center);
    const heading=center.querySelector(':scope > .title, :scope > .live-catalog > .title');
    if(heading)root.insertBefore(heading,center);
    const screen=page==='hosts'?(host?'호스트':'호스트 목록'):title;
    if(page!=='settings'&&root.isConnected)await screenAssistant(root,screen,[page,host].filter(Boolean).join('/'),center);
  }catch(e){if(current())errorBox.textContent=e.message}
}
const drawer=document.querySelector('#nav-drawer');
const sidebar=document.querySelector('#studio-nav');
const navOpen=document.querySelector('#nav-open');
const desktopNav=matchMedia('(min-width:761px)');
let navCollapsed=false;
try{navCollapsed=localStorage.getItem('studio-nav-collapsed')==='true'}catch{}
function syncNav(){
  document.body.classList.toggle('nav-collapsed',desktopNav.matches && navCollapsed);
  navOpen.setAttribute('aria-expanded',String(desktopNav.matches?!navCollapsed:drawer.open));
  navOpen.setAttribute('aria-controls',desktopNav.matches?'studio-nav':'nav-drawer');
  navOpen.title=navOpen.ariaLabel=desktopNav.matches?(navCollapsed?'사이드바 펼치기':'사이드바 접기'):'메뉴 열기';
}
navOpen.onclick=()=>{
  if(desktopNav.matches){
    navCollapsed=!navCollapsed;
    try{localStorage.setItem('studio-nav-collapsed',String(navCollapsed))}catch{}
  }else{
    drawer.append(sidebar);drawer.showModal();document.querySelector('#nav-close').focus();
  }
  syncNav();
};
drawer.onclose=()=>{document.body.prepend(sidebar);syncNav();navOpen.focus()};
document.querySelector('#nav-close').onclick=()=>drawer.close();
drawer.onclick=e=>{if(e.target===drawer||e.target.closest('a'))drawer.close()};
desktopNav.addEventListener('change',e=>{if(e.matches&&drawer.open)drawer.close();syncNav()});
syncNav();
window.addEventListener('hashchange',route);route();
if(location.hash!=='#settings')api('/api/catalog/settings').then(account=>showAccountName(account.name)).catch(()=>{});

async function screenAssistant(root, screen, scope, center) {
  const shell=el('div');shell.className='desk-columns';
  center.before(shell);shell.append(center);
  const right=panel(shell);right.className+=' assistant-chat screen-chat';right.ariaLabel=screen+' 담당 대화';
  let sizeFrame;
  function fitChat(){
    cancelAnimationFrame(sizeFrame);
    sizeFrame=requestAnimationFrame(()=>{
      if(!right.isConnected || right.hidden || shell.classList.contains('source-ide-layout') || right.parentElement!==shell)return;
      const top=right.getBoundingClientRect().top;
      right.style.setProperty('--chat-space',Math.max(0,window.innerHeight-Math.max(top,70)-12)+'px');
    });
  }
  const observer=new ResizeObserver(fitChat);observer.observe(root);
  window.addEventListener('scroll',fitChat,{passive:true});window.addEventListener('resize',fitChat);
  right.addEventListener('studio:dispose',()=>{
    observer.disconnect();cancelAnimationFrame(sizeFrame);
    window.removeEventListener('scroll',fitChat);window.removeEventListener('resize',fitChat);
  },{once:true});
  fitChat();
  const base={screen,scope};
  const request=body=>api('/api/assistant',{...base,...body});
  const stores=screenAssistant.stores || (screenAssistant.stores=new Map());
  const key=JSON.stringify([screen,scope]);
  const storageKey='screen-chat-v2:'+key;
  if(!stores.has(key)){
    let saved;
    try{saved=JSON.parse(sessionStorage.getItem(storageKey))}catch{}
    stores.set(key,{drafts:saved?.drafts||{},outbox:saved?.outbox||{},proofs:saved?.proofs||{},rejections:new Map(),sending:new Set()});
  }
  const store=stores.get(key);
  function persist(){
    const {drafts,outbox,proofs}=store;
    try{sessionStorage.setItem(storageKey,JSON.stringify({drafts,outbox,proofs}))}catch{}
  }
  const head=el('div',undefined,right);head.className='screen-chat-head';
  const identity=el('div',undefined,head);
  const heading=el('h2','화면 담당',identity);
  const byline=el('small',screen,identity);
  const actions=document.querySelector('#page-actions');
  if(actions && root.isConnected){
    const toggle=actions.querySelector('[data-screen-toggle]') || roomButton(actions,'담당 대화','message-square');
    toggle.dataset.screenToggle='';toggle.hidden=false;
    const close=roomButton(head,'담당 대화 닫기','x',true);
    const media=matchMedia('(max-width: 940px)');
    const sheet=el('dialog',undefined,shell);
    sheet.className='screen-chat-sheet';sheet.setAttribute('aria-label',screen+' 담당 대화');
    right.id='active-screen-chat';
    toggle.setAttribute('aria-controls',right.id);
    let desktopOpen=toggle.dataset.desktopOpen!=='false';
    function layout(){
      if(!media.matches && sheet.open)sheet.close();
      if(!sheet.open && right.parentElement!==shell)shell.append(right);
      const visible=media.matches?sheet.open:desktopOpen;
      right.hidden=!visible;
      close.hidden=!media.matches;
      shell.classList.toggle('chat-collapsed',!visible || media.matches);
      toggle.setAttribute('aria-expanded',String(visible));
      right.dispatchEvent(new Event('screen:visibility'));
    }
    toggle.onclick=()=>{
      if(media.matches){
        sheet.append(right);right.hidden=false;sheet.showModal();close.focus();
      }else {desktopOpen=!desktopOpen;toggle.dataset.desktopOpen=String(desktopOpen)}
      layout();
    };
    close.onclick=()=>sheet.close();
    sheet.onclose=()=>{layout();if(right.isConnected)toggle.focus()};
    media.addEventListener('change',layout);
    right.addEventListener('studio:dispose',()=>media.removeEventListener('change',layout),{once:true});
    layout();
  }

  const toolbar=el('div',undefined,right);toolbar.className='screen-chat-tools';
  const history=el('details',undefined,toolbar);
  const summary=el('summary','이전 대화',history);
  const list=el('div',undefined,history);list.className='screen-chat-history';
  const create=el('button','새 대화',toolbar);create.type='button';
  const browserButton=window.roomBrowserLauncher?el('button','대화 브라우저',toolbar):null;
  const browserSlot=el('div',undefined,right);browserSlot.className='room-browser-slot';
  const operator=browserButton && roomBrowserLauncher(browserSlot,browserButton,'screen');
  if(browserButton){
    browserButton.type='button';
    browserButton.onclick=async()=>{
      if(!ready||busy)return;
      if(operator.expanded()){operator.hide(true);return}
      if(!active){await selectSession({action:'new'});if(!active||!alive())return;}
      operator.show(active);
    };
    right.addEventListener('screen:visibility',()=>{
      if(right.hidden)operator.hide();
    });
    right.addEventListener('studio:dispose',()=>operator?.dispose(),{once:true});
  }

  const thread=el('div',undefined,right);thread.className='screen-chat-thread';
  thread.setAttribute('role','log');thread.ariaLabel='대화 기록';thread.setAttribute('aria-live','polite');
  const status=el('p','화면 담당을 불러오는 중…',right);status.className='screen-chat-status';status.setAttribute('role','status');
  const form=el('form',undefined,right);form.className='screen-chat-compose';
  const input=el('textarea',undefined,form);input.rows=2;input.maxLength=10000;input.ariaLabel='에이전트 메시지';input.placeholder=screen==='소스'?'현재 파일에 대해 질문하세요':'이 화면에 대해 질문하세요';
  const foot=el('div',undefined,form);foot.className='screen-chat-footer';
  const send=el('button','보내기',foot);send.type='submit';send.className='primary';
  let agent,sessions=[],active=null,busy=true,ready=false,composing=false,disposed=false;
  const extras=window.ChatComposer?.mount(input,foot,{scope:'screen/'+scope,change:controls});
  let snapshot=null,painted='',tip='',timer=0,version=0,reading=null;
  const alive=()=>!disposed && root.isConnected && right.isConnected;
  const visible=()=>alive() && !right.hidden && !document.hidden;
  const bufferKey=id=>id||'';
  const outgoing=()=>Object.values(store.outbox).find(a=>a.session===active);
  function controls(){
    const blocked=!ready || busy || !agent || !!agent.chatProblem;
    input.disabled=blocked;
    send.disabled=blocked || !!outgoing() || !!snapshot?.pending || extras?.uploading || (!input.value.trim()&&!extras?.hasFiles);
    create.disabled=busy || !ready || !agent;
    if(browserButton)browserButton.disabled=busy||!ready||(!active&&!!outgoing());
    for(const button of list.querySelectorAll('button'))button.disabled=busy;
    form.setAttribute('aria-busy',String(!!outgoing()||!!snapshot?.pending));
  }
  function paintHistory(){
    const current=sessions.find(s=>s.id===active);
    byline.textContent=[screen+' 담당',agent?.engine,current?.title || '새 대화'].filter(Boolean).join(' · ');
    list.replaceChildren();
    if(!sessions.length)el('p','아직 저장된 대화가 없습니다.',list);
    for(const session of sessions){
      const button=el('button',session.title || '새 대화',list);button.type='button';
      if(session.id===active)button.setAttribute('aria-current','true');
      button.onclick=()=>{
        history.open=false;
        if(active!==session.id)selectSession({action:'open',session:session.id});
      };
    }
  }
  function setActive(id,inherit=false){
    if(id!==active)operator?.select(id);
    extras?.room(id,inherit);
    active=id||null;input.value=store.drafts[bufferKey(active)]||'';sizeInput();
  }
  function bind(attempt,id){
    if(!id || attempt.session===id)return;
    const previous=bufferKey(attempt.session);
    if(previous in store.drafts && !(id in store.drafts)){
      store.drafts[id]=store.drafts[previous];delete store.drafts[previous];
      if(alive() && active===id && !input.value){input.value=store.drafts[id];sizeInput()}
    }
    attempt.session=id;
  }
  function empty(){
    thread.replaceChildren();
    const message=el('p','아직 주고받은 메시지가 없습니다.',thread);message.className='screen-chat-empty';
  }
  function bubble(role,text,name,scroll=true,meta,confirmed=true){
    thread.querySelector('.screen-chat-empty')?.remove();
    const row=el('article',undefined,thread);row.className='screen-chat-turn '+(role==='user'?'from-user':'from-agent');
    el('small',role==='user'?'나':name || agent.name,row);
    const message=el('div',undefined,row);message.className='screen-chat-bubble';
    if(role==='user'){message.textContent=text;window.ChatComposer?.badges(row,meta,'screen',confirmed?active:null)}
    else appendReplyLinks(message,text);
    if(scroll)thread.scrollTop=thread.scrollHeight;return row;
  }
  function paint(){
    if(!alive())return;
    const attempt=outgoing(),pending=snapshot?.pending,failed=snapshot?.failure;
    const uncertain=attempt && !store.sending.has(attempt.requestId) && !attempt.accepted;
    const problem=!attempt?failed:uncertain?(failed?.requestId===attempt.requestId?failed:attempt):null;
    const messages=snapshot?.messages||[],answers=snapshot?.answers||[];
    const signature=JSON.stringify([active,messages,answers,pending,failed,attempt?.requestId,uncertain,attempt?.error]);
    if(painted!==signature){
      const follow=!painted || thread.scrollHeight-thread.scrollTop-thread.clientHeight<42;
      const top=thread.scrollTop;
      painted=signature;empty();
      const proofs=new Map(answers.map(a=>[a.index,store.proofs[a.requestId]]));
      for(const [i,[role,text,meta]] of messages.entries()){
        const row=bubble(role,text,undefined,false,meta||snapshot?.messageExtras?.find(m=>m.index===i));
        if(role==='assistant' && proofs.get(i))proposal(row,text,proofs.get(i));
      }
      if(attempt && ![pending?.requestId,failed?.requestId].includes(attempt.requestId) &&
        !answers.some(a=>a.requestId===attempt.requestId))bubble('user',attempt.text,undefined,false,attempt.meta,false);
      if(problem){
        const note=el('div',undefined,thread);
        el('p',problem.error || '서버 접수 여부를 확인한 뒤 다시 보낼 수 있습니다.',note).setAttribute('role','status');
        const retry=el('button','다시 보내기',note);retry.type='button';
        retry.onclick=()=>submit(store.outbox[problem.requestId] || {session:active,requestId:problem.requestId,text:problem.text},failed?.requestId===problem.requestId);
      }else if(pending || attempt){
        const waiting=el('div',undefined,thread);waiting.className='room-typing';
        const dots=el('span',undefined,waiting);dots.className='typing-dots';dots.setAttribute('role','status');dots.ariaLabel='답변 작성 중';
        for(let i=0;i<3;i++)el('i',undefined,dots).setAttribute('aria-hidden','true');
      }
      thread.scrollTop=follow?thread.scrollHeight:top;
    }
    status.textContent=store.rejections.get(active) || tip || agent?.chatProblem || '';controls();
  }
  function stopRead(){clearTimeout(timer);version++;reading=null}
  function later(){
    clearTimeout(timer);
    if(ready && visible() && !busy && (snapshot?.pending || outgoing()?.accepted || tip))timer=setTimeout(refresh,1200);
  }
  async function refresh(){
    if(reading)return reading;
    const stamp=version,requested=active;
    const work=(async()=>{
      try{
        const data=await request({action:'snapshot',session:requested});
        if(!alive() || stamp!==version || requested!==active)return;
        const acknowledged=[data.pending,data.failure,...(data.answers||[])].filter(Boolean);
        for(const item of acknowledged){
          const a=store.outbox[item.requestId];if(!a)continue;
          bind(a,data.session);
          if(item!==data.failure || !store.sending.has(item.requestId))delete store.outbox[item.requestId];
        }
        if(!active && data.session)setActive(data.session,!!acknowledged.length);
        const lastUser=data.messages.findLastIndex(row=>row[0]==='user');
        extras?.hydrate(data.messages[lastUser]?.[2]||data.messageExtras?.find(m=>m.index===lastUser));
        if(active&&active===data.session)operator?.check(active);
        const previous=snapshot;
        snapshot=data;tip='';persist();paint();
        if(data.answers?.length && data.answers.at(-1).requestId!==previous?.answers?.at(-1)?.requestId){
          if(screen==='도구')center.querySelector('.catalog-candidates')?.dispatchEvent(new Event('studio:candidates-changed'));
          if(screen==='에이전트')center.querySelector('.agent-list')?.dispatchEvent(new Event('studio:agents-changed'));
        }
      }catch(error){if(alive() && stamp===version){tip=error.message;paint();}}
    })();
    reading=work;
    try{await work}finally{if(reading===work){reading=null;later()}}
  }
  async function selectSession(action){
    if(busy || !alive())return;
    operator?.hide();
    const stamp=++version;clearTimeout(timer);reading=null;busy=true;history.open=false;controls();
    try{
      const data=await request(action);
      if(!alive() || stamp!==version)return;
      if(!active && action.action==='new' && !outgoing() && data.active && store.drafts['']){
        store.drafts[data.active]=store.drafts[''];delete store.drafts[''];persist();
      }
      sessions=data.sessions||[];setActive(data.active,!active&&action.action==='new');snapshot=null;painted='';tip='';
      paintHistory();paint();await refresh();
    }catch(error){if(alive() && stamp===version){tip=error.message;paint()}}
    finally{if(alive() && stamp===version){busy=false;controls();later()}}
  }
  create.onclick=()=>selectSession({action:'new'});
  function sizeInput(){
    input.style.height='auto';
    input.style.height=Math.min(input.scrollHeight,180)+'px';
  }
  input.oninput=()=>{store.drafts[bufferKey(active)]=input.value;persist();sizeInput();controls();};
  input.addEventListener('compositionstart',()=>{composing=true;});
  input.addEventListener('compositionend',()=>{composing=false;});
  input.onkeydown=event=>{
    if(event.key==='Enter'&&!event.shiftKey&&!composing&&!event.isComposing&&event.keyCode!==229){
      event.preventDefault();if(!send.disabled)form.requestSubmit();
    }
  };
  function proposal(row,text,proof){
    const block=text.match(/```[^\n]*\n([\s\S]*?)\n```/);
    if(!block || !proof?.path)return;
    const apply=el('button',(proof.path || '현재 파일')+' 편집기에 적용',row);apply.type='button';
    apply.onclick=async()=>{
      const source=center.querySelector('textarea[aria-label="소스 편집"]');
      if(!source || center.querySelector('input[placeholder="파일 경로"]')?.value!==proof.path){
        status.textContent='답변을 받은 파일을 다시 여세요.';return;
      }
      const original=source.value;
      const checksum=await fileHash(original);
      if(!alive() || !row.isConnected)return;
      if(center.querySelector('input[placeholder="파일 경로"]')?.value!==proof.path ||
        source!==center.querySelector('textarea[aria-label="소스 편집"]') || source.value!==original || checksum!==proof.hash){
        status.textContent='질문을 보낸 뒤 파일이 변경되었습니다. 현재 내용을 기준으로 다시 요청하세요.';return;
      }
      source.value=block[1];source.dispatchEvent(new Event('input'));
      center.querySelector('.cm-content')?.focus();apply.disabled=true;status.textContent='편집기에 적용됨';
    };
  }
  async function fileHash(value){
    const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(value));
    return Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');
  }
  async function submit(attempt,retry=false,proof){
    const token=attempt.requestId,previous=attempt.session;
    if(store.sending.has(token))return;
    store.rejections.delete(attempt.session);
    store.outbox[token]=attempt;store.sending.add(token);delete attempt.error;
    if(retry)attempt.retry=true;
    persist();paint();
    try{
      if(proof?.path){store.proofs[token]={path:proof.path,hash:await fileHash(proof.text)};persist();}
      const receipt=await request({action:'submit',session:attempt.session,text:attempt.text,context:attempt.context,
        requestId:token,retry:!!attempt.retry,...window.ChatComposer?.fields(attempt.meta)});
      bind(attempt,receipt.session);
      attempt.accepted=true;delete attempt.context;
      store.onReceipt?.(previous,attempt);
    }catch(error){
      if(error.code==='sensitive_input'){
        delete store.outbox[token];delete store.proofs[token];
        store.rejections.set(attempt.session,sensitiveInputNotice);
      }else{attempt.error=error.message;attempt.accepted=false;}
    }
    finally{
      store.sending.delete(token);persist();store.onChange?.();
    }
  }
  form.onsubmit=event=>{
    event.preventDefault();
    const question=input.value;
    if(send.disabled)return;
    const source=center.querySelector('textarea[aria-label="소스 편집"]');
    const proof=source?{path:center.querySelector('input[placeholder="파일 경로"]')?.value,text:source.value}:null;
    const context=(proof?[proof.path,proof.text].filter(Boolean).join('\n'):center.innerText).slice(0,35000);
    const attempt={session:active,text:question,context,requestId:crypto.randomUUID(),meta:extras?.take()};
    store.drafts[bufferKey(active)]='';input.value='';sizeInput();
    submit(attempt,false,proof);
  };
  function onReceipt(previous,attempt){
    if(!alive())return;
    const old=sessions.find(s=>s.id===attempt.session);
    sessions=[{id:attempt.session,title:old?.title && old.title!=='새 대화'?old.title:attempt.text.trim().replace(/\s+/g,' ').slice(0,45)},
      ...sessions.filter(s=>s.id!==attempt.session)];
    if(active===previous && !active)setActive(attempt.session,true);
    paintHistory();
  }
  function onChange(){
    if(!alive() || busy)return;
    paint();
    if(visible())refresh();
  }
  function onVisibility(){
    clearTimeout(timer);
    if(ready && visible() && !busy)refresh();
  }
  store.onReceipt=onReceipt;store.onChange=onChange;
  document.addEventListener('visibilitychange',onVisibility);
  right.addEventListener('screen:visibility',onVisibility);
  right.addEventListener('studio:dispose',()=>{
    disposed=true;stopRead();document.removeEventListener('visibilitychange',onVisibility);
    extras?.dispose();
    right.removeEventListener('screen:visibility',onVisibility);
    if(store.onChange===onChange){delete store.onChange;delete store.onReceipt}
  },{once:true});
  async function initialize(){
    busy=true;ready=false;status.textContent='화면 담당을 불러오는 중…';controls();
    try{
      const agents=()=>api('/api/catalog/agents');
      const [configs,data]=await Promise.all([root.projectState?projectRead(root.projectState,'agents',agents):agents(),request({action:'sessions'})]);
      if(!alive())return;
      agent=configs.agents.find(candidate=>candidate.id===configs.bindings[screen]);
      if(!agent){status.textContent='이 화면에 연결된 시스템 에이전트를 찾을 수 없습니다.';return;}
      heading.textContent=agent.name;
      const listed=data.sessions||[];
      sessions=[...listed,...sessions.filter(s=>!listed.some(item=>item.id===s.id))];
      setActive(data.active||active);
      paintHistory();ready=true;paint();await refresh();
    }catch(error){
      if(alive()){status.textContent=error.message;btn(status,'다시 불러오기',initialize);}
    }finally{if(alive()){busy=false;controls();later();}}
  }
  await initialize();
}
