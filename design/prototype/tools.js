const toolKinds=['스킬','플러그인','MCP 서버'];
const initialTools=[
  {id:'review',name:'코드 리뷰',kind:'스킬',source:'로컬 스킬',on:[0,1]},
  {id:'release',name:'배포 노트 작성',kind:'스킬',source:'팀 스킬 저장소',on:[1]},
  {id:'browser',name:'브라우저 미리보기',kind:'플러그인',source:'워크스페이스 카탈로그',on:[2]},
  {id:'db',name:'DB 탐색기',kind:'MCP 서버',source:'워크스페이스 카탈로그',on:[]}
];
const toolKey='dockroom-tool-inventory-v1';
let inventory=JSON.parse(localStorage.getItem(toolKey)||'null')||initialTools;
let kind='전체',term='';
function persistTools(){localStorage.setItem(toolKey,JSON.stringify(inventory))}
function toolOperations(tool,host){
 if(!tool.on.includes(host))return ['설치'];
 return [tool.disabled?.includes(host)?'활성화':'비활성화','제거'];
}
function applyTool(tool,host,operation){
 if(!hosts[host]||host===2||!toolOperations(tool,host).includes(operation))return false;
 tool.disabled=(tool.disabled||[]).filter(h=>h!==host);
 if(operation==='설치')tool.on.push(host);
 if(operation==='제거')tool.on=tool.on.filter(h=>h!==host);
 if(operation==='비활성화')tool.disabled.push(host);
 persistTools();return true;
}
// Sample manifest for the built-in DB explorer. External servers require discovery.
const dbSkillExample={
 tools:['list_tables','describe_table'],
 skills:['/db-explorer:explain-schema','/db-explorer:review-relations']
};
function mcpManifest(tool){
 return tool.id==='db'&&tool.kind==='MCP 서버'?dbSkillExample:null;
}
function toolDetailFields(tool){
 const fields={'종류':tool.kind,'설치 호스트':tool.on.map(i=>hosts[i]).join(', ')||'없음'};
 if(tool.kind==='MCP 서버'){
   const manifest=mcpManifest(tool);
   fields['Skills over MCP']=manifest?'지원 · 예시 서버 정의':'지원 여부 미확인';
   if(manifest){
     fields['제공 도구']=manifest.tools.join(' · ');
     fields['제공 스킬 (Claude Code 호출 예시)']=manifest.skills.join(' · ');
   }
 }
 return fields;
}
function toolRow(tool,host){
 const installed=tool.on.includes(host), offline=host===2;
 const places=tool.on.map(i=>hosts[i]).join(' · ')||'없음';
 const actions=host===undefined
   ? '<button data-install="'+esc(tool.id)+'">설치</button>'
   : toolOperations(tool,host).map(op=>'<button data-toggle="'+esc(tool.id)+'" data-op="'+op+'" '+(offline?'disabled':'')+'>'+op+'</button>').join('');
 const state=host===undefined?'설치 위치 · '+places:hosts[host]+' · '+(installed?(tool.disabled?.includes(host)?'비활성':'활성'):'미설치');
 const manifest=mcpManifest(tool);
 const kindLabel=manifest?tool.kind+' · 제공 스킬 '+manifest.skills.length+'개 (예시)':tool.kind;
 return catalogCard(tool.name,kindLabel,tool.description||tool.source,`<span class="catalog-state">${esc(state)}</span><button data-tool-info="${esc(tool.id)}">상세</button>${actions}${!tool.on.length?'<button data-forget="'+esc(tool.id)+'">목록 삭제</button>':''}`);
}
function installDialog(tool,refresh){
 const dialog=document.createElement('dialog');
 dialog.innerHTML='<form><h2>'+esc(tool.name)+' 설치</h2><fieldset><legend>설치할 호스트</legend>'+hosts.map((name,i)=>{
   const reason=tool.on.includes(i)?'설치됨':i===2?'오프라인':'';
   return '<label><input type="radio" required name="target" value="'+i+'" '+(reason?'disabled':'')+'> '+esc(name)+(reason?' · '+reason:'')+'</label>';
 }).join('')+'</fieldset><div class="actions"><button type="button">취소</button><button class="primary" disabled>설치</button></div></form>';
 const form=dialog.querySelector('form');
 form.onchange=()=>form.querySelector('.primary').disabled=!form.querySelector(':checked');
 form.onsubmit=e=>{e.preventDefault();const selected=form.querySelector(':checked');if(selected&&applyTool(tool,Number(selected.value),'설치')){dialog.close();refresh()}};
 form.querySelector('[type=button]').onclick=()=>dialog.close();document.body.append(dialog);dialog.onclose=()=>dialog.remove();dialog.showModal();
}
function bindToolActions(container,host,refresh){
 container.querySelectorAll('[data-install]').forEach(b=>b.onclick=()=>installDialog(inventory.find(t=>t.id===b.dataset.install),refresh));
 container.querySelectorAll('[data-tool-info]').forEach(b=>b.onclick=()=>{const t=inventory.find(x=>x.id===b.dataset.toolInfo);catalogDetails(t.name,toolDetailFields(t),t.source)});
 container.querySelectorAll('[data-toggle]').forEach(button=>button.onclick=()=>{
   if(host===2)return;
   const tool=inventory.find(t=>t.id===button.dataset.toggle);
   applyTool(tool,host,button.dataset.op);refresh();
 });
 container.querySelectorAll('[data-forget]').forEach(button=>button.onclick=()=>{
   inventory=inventory.filter(t=>t.id!==button.dataset.forget||t.on.length);
   persistTools();refresh();
 });
}
function hostTools(host){
 const box=document.createElement('div');
 box.className='panel';app.prepend(box);app.querySelector('.title').after(box);
 function refresh(){
   const installed=inventory.filter(t=>toolKinds.includes(t.kind)&&t.on.includes(host));
   box.innerHTML=`<div class="row"><h3>설치된 도구 · ${installed.length}</h3><a class="btn" href="#tools/${host}">도구 목록 ↗</a></div>`+
     (installed.map(t=>toolRow(t,host)).join('')||'<p>이 호스트에 설치된 도구가 없습니다.</p>');
   bindToolActions(box,host,refresh);
 }
 refresh();
 const split=wrapAgentContent();agentPane(split,"호스트",host);
}
function toolsScreen(host){
 app.innerHTML=title('AI 도구','호스트별 MCP 서버, 스킬, 플러그인의 설치와 활성 상태를 관리하세요.','<button class="primary" id="register-tool">＋ 도구 등록</button>')+
   `<div class="toolbar"><label class="tool-host">설치 위치 <select id="tool-host"><option value="">전체 호스트</option>${hosts.map((h,i)=>'<option value="'+i+'" '+(host===i?'selected':'')+'>'+h+(i===2?' · 오프라인':'')+'</option>').join('')}</select></label><input type="search" id="tool-search" aria-label="도구 검색" placeholder="이름 또는 출처 검색"></div><div class="filters tool-kinds"></div><div class="panel"><h3 id="tool-count"></h3><div class="catalog-grid" id="tool-results"></div></div>`;
 const list=app.querySelector('#tool-results'), filters=app.querySelector('.tool-kinds');
 function refresh(){
   const shown=inventory.filter(t=>toolKinds.includes(t.kind)&&(host===undefined||t.on.includes(host))).filter(t=>(kind==='전체'||t.kind===kind)&&[t.name,t.source].join(' ').toLowerCase().includes(term.toLowerCase()));
   app.querySelector('#tool-count').textContent=(hosts[host]||'전체 호스트')+' · 도구 '+shown.length+'개';
   list.innerHTML=shown.map(t=>toolRow(t,host)).join('')||'<p>조건에 맞는 도구가 없습니다.</p>';
   bindToolActions(list,host,refresh);
   filters.innerHTML=['전체',...toolKinds].map(k=>'<button class="'+(k===kind?'selected':'')+'">'+k+'</button>').join('');
   filters.querySelectorAll('button').forEach(b=>b.onclick=()=>{kind=b.textContent;refresh()});
 }
 const search=app.querySelector('#tool-search');search.value=term;search.oninput=()=>{term=search.value;refresh()};
 app.querySelector('#tool-host').onchange=e=>location.hash=e.target.value===''?'tools':'tools/'+e.target.value;
 app.querySelector('#register-tool').onclick=()=>{
   const dialog=document.createElement('dialog');
   dialog.innerHTML=`<form><h2>도구 등록</h2><label>이름<input name="toolName" required maxlength="80"></label><label>종류<select name="kind">${toolKinds.map(k=>'<option>'+k+'</option>').join('')}</select></label><label>출처<input name="source" required placeholder="저장소 URL, 패키지명 또는 로컬 경로"></label><p>등록한 뒤 설치할 호스트를 선택할 수 있습니다.</p><div class="actions"><button type="button">취소</button><button class="primary">등록</button></div></form>`;
   document.body.append(dialog);dialog.onclose=()=>dialog.remove();
   dialog.querySelector('[type="button"]').onclick=()=>dialog.close();
   dialog.querySelector('form').onsubmit=e=>{
     e.preventDefault();const f=new FormData(e.target);
     const name=f.get('toolName').trim(),source=f.get('source').trim();
     if(!name||!source)return;
     inventory.push({id:'custom-'+Date.now(),name,source,kind:f.get('kind'),on:[],custom:true});
     persistTools();kind='전체';term='';search.value='';dialog.close();if(host===undefined)refresh();else location.hash='tools';
   };
   dialog.showModal();
 };
 refresh();
 const split=wrapAgentContent(), shortlist=candidatesBox(host);
 split.firstChild.append(shortlist);
 agentPane(split,'도구',host,null,refresh,shortlist);
}
function wrapAgentContent(){
 const split=document.createElement('div'),left=document.createElement('div');
 split.className='with-agent';left.className='agent-content';
 const heading=app.querySelector('.title');
 while(heading.nextSibling)left.append(heading.nextSibling);
 split.append(left);app.append(split);return split;
}
