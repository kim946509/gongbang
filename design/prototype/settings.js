const aiProviders={
 OpenAI:{engine:'Codex CLI',env:'OPENAI_API_KEY'},
 Anthropic:{engine:'Claude Code',env:'ANTHROPIC_API_KEY'}
};
const accountKey='dockroom-account-settings-v1';
const account=JSON.parse(localStorage.getItem(accountKey)||'null')||{name:'소유자',connections:{},preferred:null};
if(!account.providers){
 account.providers={};
 for(const [provider,{engine}] of Object.entries(aiProviders)){
   const old=account.connections?.[engine];
   if(old)account.providers[provider]={method:old.method,ref:old.ref||''};
 }
 localStorage.setItem(accountKey,JSON.stringify(account));
}
function saveAccount(){localStorage.setItem(accountKey,JSON.stringify(account));paintAccount()}
function paintAccount(){
 document.querySelectorAll('[data-initials]').forEach(el=>el.textContent=Array.from(account.name).slice(0,2).join('').toUpperCase());
 document.querySelector('#account-name').textContent=account.name;
}
function settingsScreen(){
 app.innerHTML=title('개인 설정','표시 이름과 AI 제공자별 인증 방식을 관리하세요.')+
 '<div class="account-page"><form id="account-profile" class="panel"><h2>프로필</h2><label>표시 이름<input required maxlength="32" name="displayName"></label><button>저장</button><small role="status"></small></form><div class="section-title"><h2>AI 계정 및 API 자격 증명</h2><small>인증 위치 · 공방 서버</small></div><div class="catalog-grid" id="connections"></div></div>';
 const profile=app.querySelector('#account-profile');
 profile.elements.displayName.value=account.name;
 profile.onsubmit=e=>{e.preventDefault();const name=profile.elements.displayName.value.trim();if(!name)return;account.name=name;saveAccount();profile.querySelector('[role=status]').textContent='저장됨'};
 function refresh(){
 app.querySelector('#connections').innerHTML=Object.keys(aiProviders).map(provider=>{
 const config=account.providers[provider];
 const description=config?(config.method==='서버 환경 변수'?'API 키 참조 · '+config.ref:'계정 로그인 · '+aiProviders[provider].engine)+' · 인증 미확인':'인증 방식 미설정';
 return catalogCard(provider,'AI 제공자',description,
 '<button data-config="'+provider+'">'+(config?'수정':'인증 방식 설정')+'</button>'+(config?'<button data-clear="'+provider+'">설정 해제</button>':''));
 }).join('');
 app.querySelectorAll('[data-config]').forEach(b=>b.onclick=()=>editCredential(b.dataset.config,refresh));
 app.querySelectorAll('[data-clear]').forEach(b=>b.onclick=()=>{
 const provider=b.dataset.clear;
 if(!confirm(provider+' 인증 설정을 해제할까요?'))return;
 delete account.providers[provider];saveAccount();refresh()
 });
 }
 refresh();
}
function editCredential(provider,onSaved){
 const current=account.providers[provider],spec=aiProviders[provider];
 const d=document.createElement('dialog');
 d.innerHTML='<form><h2>'+provider+' 인증 설정</h2><label>인증 방식<select name="method"><option value="서버 CLI 로그인">계정 로그인 ('+spec.engine+')</option><option value="서버 환경 변수">API 키 (서버 환경 변수)</option></select></label><label class="env-ref">환경 변수 이름<input name="ref" pattern="[A-Z_][A-Z0-9_]*" maxlength="80"></label><p class="method-help"></p><div class="actions"><button type="button">취소</button><button class="primary">설정 저장</button></div></form>';
 const form=d.querySelector('form'),{method,ref}=form.elements;
 method.value=current?.method||'서버 CLI 로그인';ref.value=current?.ref||spec.env;
 function change(){const env=method.value==='서버 환경 변수';d.querySelector('.env-ref').hidden=!env;ref.required=env;ref.disabled=!env;d.querySelector('.method-help').textContent=env?'서버에 보관한 키의 환경 변수 이름을 저장합니다.':'공방 서버의 '+spec.engine+' 로그인 세션을 사용할 예정입니다.'}
 method.onchange=change;change();form.querySelector('button').onclick=()=>d.close();
 form.onsubmit=e=>{e.preventDefault();account.providers[provider]={method:method.value,ref:ref.disabled?'':ref.value.trim()};saveAccount();d.close();onSaved()};
 document.body.append(d);d.onclose=()=>d.remove();d.showModal();
}
