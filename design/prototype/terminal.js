function terminalPreview(project){
 const root=app.querySelector('.herdr-preview');
 const groups=[
   {name:'개발',panes:[
     {name:'Codex',task:'API 구현',state:'작업 중',lines:[['prompt','› 상태 응답에 서비스 이름을 포함해줘.'],['muted','• 프로젝트 구조를 확인했습니다.'],['path','  src/index.ts'],['path','  src/config.ts'],['plain','• config.name을 응답에 연결하고 있습니다.']]},
     {name:'zsh',task:'테스트',state:'완료',lines:[['prompt','$ npm test'],['muted','  health.test.ts'],['pass','  ✓ returns ready'],['pass','  ✓ includes service name'],['plain','  2 tests passed']]}]},
   {name:'리뷰',panes:[{name:'Claude Code',task:'변경 검토',state:'입력 대기',lines:[['prompt','› 현재 변경 내용을 검토해줘.'],['path','  src/index.ts  +2 −1'],['plain','• 서비스 이름이 설정값을 사용합니다.'],['plain','• 상태 응답 테스트가 통과했습니다.']]}]}
 ];
 let active=0,focused=0,zoom=false;
 function draw(){
   const group=groups[active];
   root.innerHTML=`<div class="herdr-head"><div><strong>${esc(project.name)}</strong></div><span>${esc(hosts[project.host])} · 세션 미리보기</span></div><div class="herdr-strip"><div>${groups.map((g,i)=>`<button data-group="${i}" aria-pressed="${active===i}">${g.name} <small>${g.panes.length}</small></button>`).join('')}</div>${group.panes.length>1?`<button data-zoom aria-pressed="${zoom}">${zoom?'분할 보기':'선택 패널 확대'}</button>`:''}</div><div class="herdr-panes">${group.panes.map((pane,i)=>zoom&&i!==focused?'':`<div class="terminal-pane" data-focused="${i===focused}"><button class="pane-title" data-focus="${i}" aria-pressed="${i===focused}"><b>${pane.name} <span>/ ${pane.task}</span></b><small>${pane.state}</small></button><div class="pane-output"><div class="muted">${esc(rootPath(project))}　⑂ main</div>${pane.lines.map(([color,line])=>`<div class="${color}">${esc(line)}</div>`).join('')}<div class="terminal-caret" aria-hidden="true"></div></div></div>`).join('')}</div><div class="herdr-foot"><span>선택한 패널　${group.panes[focused].name}</span><span>${group.name} · ${group.panes.length} panes</span></div>`;
   root.querySelectorAll('[data-group]').forEach(b=>b.onclick=()=>{active=Number(b.dataset.group);focused=0;zoom=false;draw()});
   root.querySelectorAll('[data-focus]').forEach(b=>b.onclick=()=>{focused=Number(b.dataset.focus);draw();root.querySelector('[data-focus="'+focused+'"]').focus()});
   const toggle=root.querySelector('[data-zoom]');if(toggle)toggle.onclick=()=>{zoom=!zoom;draw();root.querySelector('[data-zoom]').focus()};
 }
 draw();
}
