function deploymentSettings(p,onTarget){
 const root=app.querySelector('#deployment-settings');
 const key='dockroom-deploy-policy-'+p.id;
 const settings=JSON.parse(localStorage.getItem(key)||'{}');
 root.innerHTML='<h3>자동 배포 규칙</h3><p>예시 설정 · 브랜치에 변경이 반영되고 테스트를 통과하면 지정한 환경에 배포합니다.</p><label>환경<select name="environment"><option value="preview">미리보기</option><option value="production">운영</option></select></label><form><label>배포 방식<select name="mode"><option>수동</option><option>테스트 통과 후 자동 배포</option></select></label><label>저장소 브랜치<input name="branch" required></label><label>감시 경로 패턴<input name="paths" required></label><label>배포 호스트<select name="target">'+hosts.map((h,i)=>'<option '+(i===2?'disabled':'')+'>'+h+'</option>').join('')+'</select></label><h3>자격 증명 참조</h3><p>이 시안에서는 예시 연결 이름만 선택할 수 있습니다.</p><div class="credential-refs"></div><div class="actions"><button>규칙 저장</button></div><small role="status"></small></form>';
 const environment=root.querySelector('[name=environment]'),form=root.querySelector('form');
 function render(){
 const env=environment.value,config=settings[env]||{};
 form.elements.mode.value=config.mode||'수동';
 form.elements.branch.value=config.branch||(env==='production'?'main':'develop');
 form.elements.paths.value=config.paths||'**';
 form.elements.target.value=config.target||(env==='production'?sessionStorage.getItem('dest-'+p.id):null)||hosts[0];
 const refs=['저장소 읽기','배포 실행',...(resources[p.id]||[]).filter(r=>['Redis','PostgreSQL'].includes(r))];
 form.querySelector('.credential-refs').innerHTML=refs.map((r,i)=>'<label>'+esc(r)+'<select name="ref'+i+'"><option value="">연결 안 함</option><option value="sample">'+esc(p.name+' / '+env+' / '+r)+'</option></select></label>').join('');
 refs.forEach((_,i)=>form.elements['ref'+i].value=config.refs?.[i]||'');
 form.querySelector('[role=status]').textContent='';
 }
 environment.onchange=render;form.onsubmit=e=>{e.preventDefault();const env=environment.value,f=form.elements;
 settings[env]={mode:f.mode.value,branch:f.branch.value.trim(),paths:f.paths.value.trim(),target:f.target.value,refs:Array.from(form.querySelectorAll('.credential-refs select'),s=>s.value)};
 localStorage.setItem(key,JSON.stringify(settings));if(env==='production')onTarget(f.target.value);
 form.querySelector('[role=status]').textContent='이 브라우저에 예시 규칙을 저장했습니다.'};render();
}
