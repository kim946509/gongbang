const hosts=['Mac','개발 서버','노트북'];
const samples=[
 ['Order Studio','주문 API와 결제 상태를 관리하는 서비스','Order','SERVICE',0,0],
 ['Relay','WebSocket 기반 실시간 메시지 게이트웨이','Relay','NETWORK',1,1],
 ['Field Notes','개인 노트와 문서를 모아보는 웹 앱','Field Notes','WEB APP',0,2],
 ['Index','프로젝트 검색과 색인 작업을 처리하는 워커','Index','WORKER',1,3],
 ['Palette','컴포넌트와 디자인 토큰 라이브러리','Palette','LIBRARY',2,4],
 ['Meter','호스트 메트릭 수집과 상태 모니터링','Meter','MONITOR',0,5]
].map(([name,desc,word,type,host,art],i)=>({id:'p'+i,name,desc,word,type,host,art,running:i!==4&&i!==3}));
let projects=[...samples,...JSON.parse(localStorage.getItem('dockroom-projects')||'[]')];
for(const project of projects){
  const saved=localStorage.getItem('dockroom-runtime-'+project.id);
  if(saved!==null)project.running=saved==='running';
}
const app=document.querySelector('#app'), dialog=document.querySelector('dialog'), form=document.querySelector('#create');
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const hostlink=i=>'<a href="#host/'+i+'">'+hosts[i]+' ↗</a>';
const status=on=>'<span class="pill '+(on?'':'muted')+'">'+(on?'실행 중':'중지됨')+'</span>';
const messages={}, resources={p0:['PostgreSQL','Redis'],p1:['WebSocket','Redis'],p2:['PostgreSQL'],p3:['Redis'],p4:[],p5:['PostgreSQL']};
let filter='전체',query='',tab='소스',file='index.ts';
function title(name,desc,action=''){return '<div class="title"><div><h1>'+esc(name)+'</h1><p>'+esc(desc)+'</p></div>'+action+'</div>'}
function card(p){return '<a class="card" href="#project/'+p.id+'"><div class="art" style="color:'+inks[p.art]+'"><canvas data-art="'+p.art+'"></canvas><small>'+p.type+'</small><strong>'+esc(p.word)+'</strong><span class="corner">↗</span></div><div class="info"><div class="row"><h3>'+esc(p.name)+'</h3>'+status(p.running)+'</div><p>'+esc(p.desc)+'</p><div class="meta">▣ '+hosts[p.host]+'　·　⑂ main</div></div></a>'}
const inks=['#d9edaa','#effff1','#513521','#f1f5fc','#3e3350','#e1ffe8'];
const colors=['#263423','#234f48','#ecdbb5','#36445d','#decee7','#213d39'];
function paint(){document.querySelectorAll('canvas').forEach(el=>{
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
function cards(){const list=projects.filter(p=>(filter==='전체'||(filter==='실행 중')===p.running)&&[p.name,p.desc,hosts[p.host]].join(' ').toLowerCase().includes(query.toLowerCase()));document.querySelector('#cards').innerHTML=list.map(card).join('')||'<p>조건에 맞는 프로젝트가 없습니다.</p>';paint()}
function directory(){app.innerHTML=title('프로젝트','작업할 프로젝트를 선택하거나 새 작업 공간을 만드세요.','<button class="primary" id="new">＋ 새 프로젝트</button>')+'<div class="toolbar"><div class="filters">'+['전체','실행 중','중지됨'].map(x=>'<button class="'+(x===filter?'selected':'')+'">'+x+' '+projects.filter(p=>x==='전체'||(x==='실행 중')===p.running).length+'</button>').join('')+'</div><input id="search" type="search" aria-label="프로젝트 검색" placeholder="⌕　프로젝트 또는 호스트 검색"></div><div class="grid" id="cards"></div>';document.querySelector('#new').onclick=()=>dialog.showModal();const search=document.querySelector('#search');search.value=query;search.oninput=()=>{query=search.value;cards()};document.querySelectorAll('.filters button').forEach(b=>b.onclick=()=>{filter=b.textContent.replace(/ \d+$/,'');directory()});cards();pageAgent('프로젝트')}
function hostScreen(index){if(index===undefined){app.innerHTML=title('호스트','장비를 선택해 소스, 컨테이너와 연결 자원을 확인하세요.')+'<div class="grid" style="margin-top:24px">'+hosts.map((h,i)=>'<a class="panel" href="#host/'+i+'"><h2>'+h+' ↗</h2><p><i class="dot '+(i===2?'off':'')+'"></i>'+(i===2?'오프라인':'온라인')+' · 프로젝트 '+projects.filter(p=>p.host===i).length+'개</p></a>').join('')+'</div>';pageAgent('호스트 목록');return}
 const ps=projects.filter(p=>p.host===index);app.innerHTML=title(hosts[index],index===2?'오프라인 · 마지막으로 저장된 예시 상태':index===0?'공방 서버 · 로컬 파일 접근 · CLI':'원격 작업 호스트 · SSH / SFTP')+['소스 프로젝트','컨테이너','연결 자원'].map((label,k)=>'<div class="panel"><h3>'+label+'</h3>'+ps.map(p=>'<div class="resource"><a href="#project/'+p.id+'">'+esc(p.name)+' ↗</a><span>'+(k===0?esc(p.path||'~/projects/'+p.name.toLowerCase().replaceAll(' ','-')):k===1?status(p.running):esc((resources[p.id]||[]).join(' · ')||'연결 없음'))+'</span></div>').join('')+'</div>').join('');hostTools(index)}
function projectInfo(p){
 const item=(label,value)=>'<div><dt>'+label+'</dt><dd>'+value+'</dd></div>';
 const linked=resources[p.id]||[];
 const target=sessionStorage.getItem('dest-'+p.id)||hosts[0];
 return '<h2>프로젝트 정보</h2><dl class="project-facts">'+
   item('프로젝트 유형',esc(p.type))+item('브랜치','main')+
   item('작업 호스트',hostlink(p.host))+item('배포 대상',esc(target))+
   item('소스 폴더','<code>'+esc(rootPath(p))+'</code>')+
   (p.origin&&p.desc==='Git 저장소 복제'?item('원본 저장소',esc(p.origin)):'')+
   '</dl><h3>작업 호스트의 실행 환경</h3><div class="resource"><span>프로젝트 서비스</span>'+status(p.running)+'</div>'+
   '<h3>연결 자원</h3>'+(linked.length?linked.map(r=>'<div class="resource">'+esc(r)+'</div>').join(''):'<p>연결된 자원이 없습니다.</p>');
}
const tabs=['소스','터미널','정보','Git','ERD','소스 흐름','테스트','배포','로그','모니터링'];
function project(p){
 window.closeWorkbench();
 const content={'터미널':'<div class="herdr-preview"></div>','로그':'<div class="project-logs"></div>','모니터링':'<div class="project-monitor"></div>','정보':projectInfo(p),'소스':'<div id="workbench"></div>',
 'Git':'<h3>main · 최근 커밋</h3><div class="resource">a82b6d1　서비스 상태 응답 추가</div><div class="resource">69cd402　프로젝트 초기 설정</div>',
 'ERD':(resources[p.id]||[]).includes('PostgreSQL')?'<h3>PostgreSQL · 예시 스키마</h3><pre>projects                 deployments\n────────────             ─────────────\nid (PK)     1 ─────── N  project_id (FK)\nname                     version</pre>':'<h3>연결된 관계형 데이터베이스가 없습니다.</h3>',
 '소스 흐름':'<h3>상태 조회 경로</h3><pre>GET /health　→　index.ts　→　health()\n                                ↓\n                            config.name</pre>',
 '테스트':'<h3>최근 테스트 결과</h3><pre>✓ health returns ready\n✓ config provides service name\n\n2 passed</pre>',
 '배포':'<div id="deployment-settings"></div>'};
 app.innerHTML=title(p.name,p.desc)+'<div class="toolbar"> <span>작업 호스트　'+hostlink(p.host)+'　 ·　'+(p.host===0?'로컬':'SSH / SFTP')+'　 ·　⑂ main<br><code>'+esc(rootPath(p))+'</code></span><div class="runtime-actions"><span id="runtime-state" aria-live="polite">'+status(p.running)+'</span><button id="runtime-toggle"></button></div></div><div class="tabs">'+tabs.map(t=>'<button data-tab="'+t+'" class="'+(t===tab?'activeTab':'')+'">'+t+'</button>').join('')+'</div>'+'<div class="project-views">'+tabs.map(t=>
   '<div data-view="'+t+'" class="'+(t==='소스'?'source-view':'panel')+'" '+(t===tab?'':'hidden')+'>'+content[t]+'</div>'
 ).join('')+'</div>';
 terminalPreview(p);
 const refreshTelemetry=bindTelemetry(p);
 const control=app.querySelector('#runtime-toggle');
 const info=app.querySelector('[data-view="정보"]');
 const refreshInfo=()=>{(info.querySelector('.agent-content')||info).innerHTML=projectInfo(p)};
 function updateRuntime(){
   refreshTelemetry();
   control.disabled=p.host===2;
   control.textContent=control.disabled?'호스트 오프라인':p.running?'서비스 중지':'서비스 시작';
   app.querySelector('#runtime-state').innerHTML=status(p.running);
   refreshInfo();
 }
 control.onclick=()=>{
   p.running=!p.running;
   localStorage.setItem('dockroom-runtime-'+p.id,p.running?'running':'stopped');
   updateRuntime();
 };
 updateRuntime();
 const buttons=app.querySelectorAll('[data-tab]');
 const views=app.querySelectorAll('[data-view]');
 buttons.forEach(button=>button.onclick=()=>{
   tab=button.dataset.tab;
   history.replaceState(null,'','#project/'+p.id+(tab==='터미널'?'/terminal':''));
   buttons.forEach(item=>item.classList.toggle('activeTab',item===button));
   views.forEach(view=>{view.hidden=view.dataset.view!==tab});
 });
 views.forEach(view=>{
   const screen=view.dataset.view;
   if(!surfaces.includes(screen)||screen==='소스')return;
   const body=document.createElement('div');body.className='agent-content';
   body.append(...view.childNodes);view.append(body);view.classList.add('with-agent');
   agentPane(view,screen,p.host,p);
 });
 const source=app.querySelector('#workbench');
 function openSource(){window.openWorkbench(source,p,hosts[p.host],assigned('소스'),()=>chooseAgent('소스',()=>{window.closeWorkbench();openSource()}))}
 openSource();
 deploymentSettings(p,target=>{sessionStorage.setItem('dest-'+p.id,target);refreshInfo()});
}
function route(){window.closeWorkbench();let [page,id,view]=location.hash.slice(1).split('/');let p=projects.find(x=>x.id===id);const isOverview=!page||page==='overview';const isHost=page==='hosts'||page==='host';document.querySelectorAll('[data-nav]').forEach(a=>a.classList.toggle('active',a.dataset.nav===(isOverview?'overview':page==='settings'?'settings':page==='chat'?'chat':page==='agents'?'agents':page==='tools'?'tools':isHost?'hosts':'projects')));document.querySelector('#crumb').textContent=isOverview?'개요':page==='settings'?'개인 설정':page==='chat'?'개인 작업실':page==='agents'?'에이전트':page==='tools'?'도구':isHost?'호스트':page==='project'&&p?p.name:'프로젝트';tab=view==='terminal'?'터미널':'소스';file='index.ts';if(isOverview)overview();else if(page==='settings')settingsScreen();else if(page==='chat')personalScreen(id);else if(page==='agents')agentDirectory();else if(page==='tools')toolsScreen(id && hosts[Number(id)]?Number(id):undefined);else if(isHost)hostScreen(page==='host'&&hosts[Number(id)]?Number(id):undefined);else if(page==='project'&&p)project(p);else directory();window.scrollTo(0,0)}
document.querySelector('#shortcuts').innerHTML=hosts.map((h,i)=>'<a href="#host/'+i+'"><i class="dot '+(i===2?'off':'')+'"></i>'+h+'</a>').join('');
form.elements.mode.onchange=()=>{const needed=form.elements.mode.selectedIndex!==0;document.querySelector('#location').hidden=!needed;form.elements.location.required=needed;form.elements.location.placeholder=form.elements.mode.selectedIndex===1?'~/projects/my-project':'Git 저장소 URL'};
form.onsubmit=e=>{e.preventDefault();const data=new FormData(form),name=data.get('name').trim();if(!name)return;const p={id:'p'+Date.now(),name,desc:data.get('mode'),word:name,type:'PROJECT',host:hosts.indexOf(data.get('host')),art:projects.length%6,running:false,path:data.get('mode')==='기존 폴더 열기'?data.get('location'):undefined,origin:data.get('location')};projects.push(p);localStorage.setItem('dockroom-projects',JSON.stringify(projects.slice(samples.length)));dialog.close();form.reset();form.elements.mode.onchange();location.hash='project/'+p.id};
paintAccount();loadProfiles();ensureRoles();window.addEventListener('hashchange',route);route();
