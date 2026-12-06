const surfaces=['도구','호스트','ERD','Git','테스트','배포','소스 흐름','소스','개요','프로젝트','호스트 목록','정보','에이전트','로그','모니터링'];
const duties=['도구를 발굴하고 호스트별 설치를 관리합니다.','연결 상태와 설치된 도구를 설명합니다.','테이블 관계와 외래 키의 근거를 설명합니다.','커밋과 변경 내용을 검토합니다.','테스트 결과를 설명합니다.','배포 대상과 실행 환경을 설명합니다.','요청이 소스를 통과하는 경로를 설명합니다.','프로젝트 소스의 수정을 돕습니다.','워크스페이스의 장비와 서비스를 살펴봅니다.','프로젝트별 작업 위치와 실행 상태를 정리합니다.','연결된 장비와 오프라인 장비를 확인합니다.','현재 프로젝트의 소스와 연결 자원을 설명합니다.','기능별 담당 에이전트와 역할을 안내합니다.','로그의 오류와 경고를 살펴봅니다.','서비스 상태와 측정 기록을 확인합니다.'];
const oldProfiles=JSON.parse(localStorage.getItem('dockroom-profiles')||'null')||surfaces.map((screen,i)=>({id:'default'+i,screen,name:screen==='소스'?'Codex':screen+' 에이전트',engine:screen==='소스'?'Codex CLI':'Hermes',duty:duties[i],active:true,write:screen==='도구'}));
let profiles;
const profileKey='dockroom-central-profiles';
function loadProfiles(){
 const saved=localStorage.getItem(profileKey);
 if(saved){profiles=JSON.parse(saved);return}
 const legacy=JSON.parse(localStorage.getItem('dockroom-host-profiles')||'null')||oldProfiles;
 profiles=[];
 for(const {host,...record} of legacy){
   const base=oldProfiles.find(p=>record.id===host+'-'+p.id);
   const unchanged=base&&['name','engine','duty','write'].every(k=>record[k]===base[k]);
   if(unchanged)record.id=base.id;
   if(!profiles.some(p=>p.id===record.id))profiles.push(record);
 }
 localStorage.setItem(profileKey,JSON.stringify(profiles));
}
const bindingKey=screen=>'dockroom-central-binding-'+screen;
function assigned(screen){
 const id=localStorage.getItem(bindingKey(screen));
 return profiles.find(p=>p.id===id)||profiles.find(p=>p.screen===screen&&p.active)||profiles.find(p=>p.screen===screen);
}
function dialogueAgents(){return profiles.filter(p=>p.type!=='worker')}
function ensureRoles(){
 const workers=[
   ['schema','스키마 분석가','모델 정의를 읽고 테이블 관계와 근거 파일을 반환합니다.'],
   ['scout','도구 조사원','요청 조건에 맞는 MCP·스킬·플러그인 후보와 출처를 정리합니다.'],
   ['editor','초안 작성자','요청한 문항과 사용자 경험을 바탕으로 문서 초안을 작성합니다.']
 ];
 for(const [key,name,duty] of workers){
   const id='worker-'+key;
   if(!JSON.parse(localStorage.getItem('dockroom-removed-workers')||'[]').includes(id)&&!profiles.some(p=>p.id===id))profiles.push({id,name,duty,type:'worker',engine:'Hermes',write:false});
 }
 for(const [screen,spec] of Object.entries(personalTypes)){
   if(!profiles.some(p=>p.screen===screen))profiles.push({id:'personal-'+screen,screen,name:spec.name,duty:spec.duty,active:true,engine:'Hermes',write:false});
 }
 profiles.forEach(p=>{if(p.screen==='에이전트'&&p.name==='에이전트 에이전트')p.name='에이전트 관리자'});
 surfaces.forEach((screen,i)=>{
   if(!profiles.some(p=>p.screen===screen))profiles.push({id:'role-'+i,screen,name:screen+' 에이전트',duty:duties[i],active:true,engine:'Hermes',write:screen==='도구'});
 });
 localStorage.setItem(profileKey,JSON.stringify(profiles));
}
function chooseAgent(screen,onchange){
 const dialog=document.createElement('dialog');
 dialog.innerHTML='<form><h2>'+esc(screen)+' 담당 설정</h2><label>담당 에이전트<select name="agent">'+dialogueAgents().map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+' · '+esc(p.engine)+'</option>').join('')+'</select></label><div class="actions"><button type="button">취소</button><button class="primary">저장</button></div></form>';
 document.body.append(dialog);dialog.querySelector('select').value=assigned(screen).id;
 dialog.onclose=()=>dialog.remove();dialog.querySelector('button').onclick=()=>dialog.close();
 dialog.querySelector('form').onsubmit=e=>{e.preventDefault();localStorage.setItem(bindingKey(screen),dialog.querySelector('select').value);dialog.close();onchange()};dialog.showModal();
}
function pageAgent(screen){agentPane(wrapAgentContent(),screen)}
let registryType='dialogue';
function agentDirectory(){
 app.innerHTML=title('에이전트','모든 에이전트는 공방 서버에서 실행됩니다.','<button id="add-agent" class="primary">＋ 에이전트 추가</button>')+
 '<div class="filters registry-filters">'+[['dialogue','시스템 에이전트'],['worker','작업 에이전트']].map(([key,label])=>'<button data-type="'+key+'" aria-pressed="'+(key===registryType)+'" class="'+(key===registryType?'selected':'')+'">'+label+'</button>').join('')+'</div><p>'+(registryType==='worker'?'스키마 분석, 자료 조사, 초안 작성처럼 개별 작업을 맡아 결과물을 반환합니다.':'공방의 각 기능을 담당하며, 해당 화면에서 질문과 요청을 받습니다.')+'</p><div class="catalog-grid agent-list">'+profiles.filter(p=>(p.type||'dialogue')===registryType).map(p=>catalogCard(p.name,p.engine,p.duty,`<button data-agent-info="${esc(p.id)}">상세</button><button data-profile="${esc(p.id)}">설정</button>${p.screen?'':'<button data-remove-agent="'+esc(p.id)+'">삭제</button>'}`)).join('')+'</div><div id="agent-candidates"></div>';
 app.querySelectorAll('[data-agent-info]').forEach(b=>b.onclick=()=>{const p=profiles.find(x=>x.id===b.dataset.agentInfo);catalogDetails(p.name,{'유형':p.type==='worker'?'작업 에이전트':'시스템 에이전트','역할':p.duty,'실행기':p.engine,'도구 관리 권한':p.write?'조회 및 변경':'조회'},p.source)});
 app.querySelectorAll('[data-remove-agent]').forEach(b=>b.onclick=()=>{
   const id=b.dataset.removeAgent;
   if(!confirm('이 에이전트를 목록에서 삭제할까요?'))return;
   profiles=profiles.filter(p=>p.id!==id);
   if(id.startsWith('worker-'))localStorage.setItem('dockroom-removed-workers',JSON.stringify([...JSON.parse(localStorage.getItem('dockroom-removed-workers')||'[]'),id]));
   localStorage.setItem(profileKey,JSON.stringify(profiles));agentDirectory();
 });
 renderAgentCandidate();
 app.querySelectorAll('[data-type]').forEach(b=>b.onclick=()=>{registryType=b.dataset.type;agentDirectory()});
 app.querySelector('#add-agent').onclick=()=>profileForm();
 app.querySelectorAll('[data-profile]').forEach(b=>b.onclick=()=>profileForm(profiles.find(p=>p.id===b.dataset.profile)));
 pageAgent('에이전트');
}
function profileForm(previous){
 const p=previous||{name:'',engine:account.preferred||'Hermes',duty:'',write:false};
 const d=document.createElement('dialog');
 d.innerHTML=`<form><h2>공방 · 에이전트 설정</h2><label>유형<select name="type" ${previous?'disabled':''}><option value="dialogue">시스템 에이전트</option><option value="worker">작업 에이전트</option></select></label><label>실행기<select name="engine">${['Hermes','Claude Code','OpenCode','Codex CLI'].map(v=>'<option '+(v===p.engine?'selected':'')+'>'+v+'</option>').join('')}</select></label><label>인증 설정<select name="credential"></select></label><label class="runner-profile">Hermes 프로필 (선택)<input name="runnerProfile" placeholder="기본 프로필" value="${esc(p.runnerProfile||'')}"></label><label>이름<input name="name" required value="${esc(p.name)}"></label><label>출처 URL (선택)<input type="url" name="source" value="${esc(p.source||'')}"></label><label>역할 지침<textarea name="duty" required>${esc(p.duty)}</textarea></label><label>도구 관리 권한<select name="permission"><option value="read">조회</option><option value="write" ${p.write?'selected':''}>조회 및 설치·제거</option></select></label><div class="actions"><button type="button">취소</button><button class="primary">저장</button></div></form>`;
 const {engine,credential,runnerProfile}=d.querySelector('form').elements;
 function updateCredentials(){
   const selected=engine.value;
   credential.replaceChildren(new Option('실행기 자체 설정',''));
   const legacy=account.connections?.[selected];
   if(legacy&&!['Codex CLI','Claude Code'].includes(selected))credential.add(new Option('기존 서버 설정 · '+(legacy.ref||legacy.method),'legacy'));
   for(const [provider,auth] of Object.entries(account.providers)){
     const native=aiProviders[provider].engine===selected;
     if(native||(['Hermes','OpenCode'].includes(selected)&&auth.method==='서버 환경 변수'))credential.add(new Option(provider+' · '+auth.method,provider));
   }
   const prior=p.credential??(legacy?(selected==='Codex CLI'?'OpenAI':selected==='Claude Code'?'Anthropic':'legacy'):'');
   if([...credential.options].some(o=>o.value===prior))credential.value=prior;
   runnerProfile.closest('label').hidden=selected!=='Hermes';
 }
 engine.onchange=updateCredentials;updateCredentials();
 d.querySelector('[name=type]').value=previous?(p.type||'dialogue'):registryType;
 document.body.append(d);d.onclose=()=>d.remove();d.querySelector('button').onclick=()=>d.close();
 d.querySelector('form').onsubmit=e=>{e.preventDefault();const f=new FormData(e.target);
 const record={id:previous?.id||'agent'+Date.now(),type:previous?(p.type||'dialogue'):f.get('type'),name:f.get('name'),source:f.get('source'),duty:f.get('duty'),engine:f.get('engine'),credential:f.get('credential'),runnerProfile:f.get('engine')==='Hermes'?f.get('runnerProfile').trim():'',write:f.get('permission')==='write'};
 registryType=record.type;
 if(previous)Object.assign(previous,record);else profiles.push(record);
 localStorage.setItem(profileKey,JSON.stringify(profiles));d.close();agentDirectory()};d.showModal();
}
const reviewer={id:'candidate-code-reviewer',name:'Code Reviewer',duty:'프로젝트 규칙과 코드 변경을 검토하고 중요한 문제를 보고합니다.',source:'https://github.com/anthropics/claude-plugins-official/blob/main/plugins/feature-dev/agents/code-reviewer.md',type:'worker',engine:'Claude Code',write:false};
function renderAgentCandidate(){
 const el=app.querySelector('#agent-candidates');if(!el)return;
 el.replaceChildren();
 if(localStorage.getItem('dockroom-reviewer-candidate')!=='yes'||profiles.some(p=>p.id===reviewer.id))return;
 el.innerHTML='<h3>검토 후보</h3><div class="catalog-grid">'+catalogCard(reviewer.name,'작업 에이전트 · 후보',reviewer.duty,'<button data-info>상세</button><button data-add>＋ 추가</button><button data-dismiss>제외</button>')+'</div>';
 el.querySelector('[data-info]').onclick=()=>catalogDetails(reviewer.name,{'역할':reviewer.duty,'실행기':reviewer.engine},reviewer.source);
 el.querySelector('[data-add]').onclick=()=>{profiles.push({...reviewer});localStorage.setItem(profileKey,JSON.stringify(profiles));localStorage.removeItem('dockroom-reviewer-candidate');registryType='worker';agentDirectory()};
 el.querySelector('[data-dismiss]').onclick=()=>{localStorage.removeItem('dockroom-reviewer-candidate');renderAgentCandidate()};
}
const discoveries=[
 {id:'playwright-mcp',name:'Playwright MCP',reason:'브라우저 조작과 UI 테스트',url:'https://github.com/microsoft/playwright-mcp'},
 {id:'context7',name:'Context7',reason:'개발 라이브러리 문서 조회',url:'https://github.com/upstash/context7'}
];
let candidates=JSON.parse(localStorage.getItem('dockroom-candidates')||'[]');
function candidatesBox(host){
 const box=document.createElement('div');box.className='panel';
 function draw(){
 box.innerHTML='<h3>검토 후보 · '+candidates.length+'</h3>'+ (candidates.length?candidates.map(id=>{const c=discoveries.find(x=>x.id===id);return catalogCard(c.name,'MCP 서버 · 후보',c.reason,`<button data-cinfo="${id}">상세</button><button data-promote="${id}">＋ 추가</button><button data-dismiss="${id}">제외</button>`)}).join(''):'<p>도구 에이전트에서 발견한 후보를 보관하세요.</p>');
 box.querySelectorAll('[data-cinfo]').forEach(b=>b.onclick=()=>{const c=discoveries.find(x=>x.id===b.dataset.cinfo);catalogDetails(c.name,{'용도':c.reason},c.url)});
 box.querySelectorAll('[data-dismiss]').forEach(b=>b.onclick=()=>{candidates=candidates.filter(x=>x!==b.dataset.dismiss);localStorage.setItem('dockroom-candidates',JSON.stringify(candidates));draw()});
 box.querySelectorAll('[data-promote]').forEach(b=>b.onclick=()=>{const c=discoveries.find(x=>x.id===b.dataset.promote);if(!inventory.some(t=>t.id===c.id))inventory.push({id:c.id,name:c.name,kind:'MCP 서버',source:c.url,description:c.reason,custom:true,on:[]});persistTools();candidates=candidates.filter(x=>x!==c.id);localStorage.setItem('dockroom-candidates',JSON.stringify(candidates));toolsScreen(host)});
 }draw();box.redraw=draw;return box;
}
function agentPane(parent,screen,host,project,refresh,shortlist){
 const agent=assigned(screen,host),panel=document.createElement('div');panel.className='agent-side';parent.append(panel);
 const context=[project?.name,hosts[host],screen].filter(Boolean).join(' / ');
 const key=['agent-thread',agent.id,screen,host,project?.id||''].join(':');
 let history=JSON.parse(sessionStorage.getItem(key)||'[]');
 panel.innerHTML=`<div class="row"><b class="agent-heading"><i aria-hidden="true">✦</i>${esc(agent.name)}</b><button class="change-agent" type="button" aria-label="담당 에이전트 설정">설정</button></div><small>${esc(context)} · 예시 대화</small><p>${esc(agent.duty)}</p><div class="thread"></div><div class="quick"></div><form><textarea required aria-label="${esc(screen)} 질문" placeholder="요청 입력"></textarea><button>보내기 ↗</button></form>`;
 panel.querySelector('.change-agent').onclick=()=>chooseAgent(screen,()=>{panel.remove();agentPane(parent,screen,host,project,refresh,shortlist)});
 const thread=panel.querySelector('.thread'),quick=panel.querySelector('.quick');
 function messages(){thread.innerHTML=history.map(m=>'<div><small>'+esc(m.who)+'</small><p>'+esc(m.text)+'</p></div>').join('');thread.scrollTop=thread.scrollHeight}
 function add(who,text){history.push({who,text});sessionStorage.setItem(key,JSON.stringify(history));messages()}
 function button(el,label,fn){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=fn;el.append(b)}
 const actions=document.createElement('div');actions.className='agent-options';thread.after(actions);
 function ask(input){
   add('나',input);actions.replaceChildren();
   if(screen==='에이전트'&&/찾|후보|추천/.test(input)){
     if(profiles.some(p=>p.id===reviewer.id)){add(agent.name,'예시 후보 Code Reviewer는 이미 등록되어 있습니다.');return}
     localStorage.setItem('dockroom-reviewer-candidate','yes');renderAgentCandidate();add(agent.name,'예시 후보 Code Reviewer를 검토 목록에 담았습니다. 상세에서 원본 정의를 확인하세요.');return;
   }
   if(screen==='도구'){
     if(/후보|찾아|추천/.test(input)){
       add(agent.name,'예시 검색 결과입니다. 출처를 확인한 뒤 후보로 보관하세요.');
       discoveries.forEach(c=>{const a=document.createElement('a');a.href=c.url;a.target='_blank';a.rel='noopener';a.textContent=c.name+' ↗';actions.append(a);button(actions,'후보에 추가',()=>{if(!candidates.includes(c.id)&&!inventory.some(t=>t.id===c.id)){candidates.push(c.id);localStorage.setItem('dockroom-candidates',JSON.stringify(candidates));shortlist.redraw()}add(agent.name,c.name+' · '+(inventory.some(t=>t.id===c.id)?'이미 등록된 도구':'후보함에 보관됨'))})});return;
     }
     const verbs=['설치','제거','비활성화','활성화'];
     const normalized=input.replace('삭제','제거').replace('비활성화','끄기');
     const operations=verbs.filter(v=>normalized.includes(v==='비활성화'?'끄기':v));
     const op=operations[0];
     const targets=hosts.map((name,i)=>input.toLowerCase().includes(name.toLowerCase())?i:-1).filter(i=>i>=0);
     const target=targets[0]??host;
     if(host!==undefined&&target!==host){add(agent.name,'대상 호스트를 '+hosts[target]+'로 변경한 후 요청하세요.');return}
     const matches=inventory.filter(t=>input.toLowerCase().includes(t.name.toLowerCase()));
     if(operations.length!==1||matches.length!==1||targets.length>1){add(agent.name,'도구 이름 하나와 설치, 활성화, 비활성화 또는 제거를 입력하세요.');return}
     const t=matches[0];
     if(target===undefined&&agent.write){add(agent.name,'작업할 호스트를 선택하세요.');hosts.forEach((name,i)=>{if(i!==2&&toolOperations(t,i).includes(op))button(actions,name,()=>ask(name+' '+t.name+' '+op))});return}
     if(!agent.write||target===2){add(agent.name,!agent.write?'담당 에이전트에 설치·제거 권한이 없습니다.':'대상 호스트가 오프라인입니다.');return}
     if(!toolOperations(t,target).includes(op)){add(agent.name,'현재 설치 상태에서는 이 작업을 적용할 수 없습니다.');return}
     add(agent.name,hosts[target]+' · '+t.name+' · '+op+' 예정');
     button(actions,'시안에 적용',()=>{actions.replaceChildren();if(!inventory.includes(t)||!applyTool(t,target,op)){add(agent.name,'상태가 변경되었습니다. 다시 요청하세요.');return}refresh();add(agent.name,hosts[target]+'에서 '+t.name+' '+op+' 완료')});return
   }
   const replies={로그:()=>app.querySelector('.log-lines').innerText,모니터링:()=>app.querySelector('.project-monitor').innerText,개요:()=>hosts.length+'개 호스트에서 프로젝트 '+projects.length+'개를 관리합니다. 현재 실행 중인 서비스는 '+projects.filter(p=>p.running).length+'개입니다.',프로젝트:()=>'실행 중인 프로젝트는 '+(projects.filter(p=>p.running).map(p=>p.name).join(', ')||'없음')+'입니다.','호스트 목록':()=>'온라인 장비는 '+hosts.slice(0,2).join(', ')+', 오프라인 장비는 '+hosts[2]+'입니다.',정보:()=>project.name+'의 작업 위치는 '+hosts[host]+'의 '+rootPath(project)+'입니다. 연결 자원은 '+((resources[project.id]||[]).join(', ')||'없음')+'입니다.',에이전트:()=>surfaces.map(s=>s+' · '+assigned(s).name).join(' / '),호스트:()=>hosts[host]+'에 설치된 도구는 '+(inventory.filter(t=>t.on.includes(host)).map(t=>t.name).join(', ')||'없음')+'입니다.',ERD:()=>(resources[project.id]||[]).includes('PostgreSQL')?'예시 스키마에서 deployments.project_id가 projects.id를 참조합니다. 프로젝트 하나에 여러 배포가 연결됩니다.':'이 프로젝트에 연결된 관계형 DB가 없습니다.',Git:()=>'예시 main 브랜치의 최근 변경은 서비스 상태 응답 추가입니다.',테스트:()=>'예시 결과에서 상태 응답과 서비스 이름 검사 2개가 통과했습니다.',배포:()=>'작업 호스트는 '+hosts[host]+', 선택한 배포 대상은 '+(sessionStorage.getItem('dest-'+project.id)||hosts[0])+'입니다.','소스 흐름':()=>'GET /health 요청이 index.ts의 health()에서 config.name을 읽습니다.'};
   add(agent.name,replies[screen]());
 }
 button(quick,screen==='도구'?'새 도구 후보 찾기':({ERD:'이 관계의 근거는?',정보:'이 프로젝트의 자원은?',Git:'최근 커밋 요약',배포:'배포 위치 확인',테스트:'테스트 결과 요약','소스 흐름':'요청 경로 설명',개요:'워크스페이스 현황',프로젝트:'실행 중인 프로젝트는?',에이전트:'새 에이전트 후보 찾기','호스트 목록':'온라인 장비 확인'})[screen]||'현재 상태 설명',()=>ask(quick.firstChild.textContent));
 if(screen==='도구'&&inventory.some(t=>t.id==='review'))button(quick,'코드 리뷰 스킬 관리',()=>ask('코드 리뷰 '+toolOperations(inventory.find(t=>t.id==='review'),host)[0]));
 panel.querySelector('form').onsubmit=e=>{e.preventDefault();const field=e.target.querySelector('textarea');if(field.value.trim())ask(field.value.trim());field.value=''};messages();
}
