const personalTypes={
 '문서 작성':{name:'문서 작성가',prompt:'개발 동아리 신청서 초안을 만들어줘',duty:'질문과 경험을 정리해 문서 초안을 작성합니다.'},
 '웹 검색':{name:'리서처',prompt:'개발 동아리 모집 공고에서 확인할 항목을 찾아줘',duty:'질문을 조사하고 출처를 정리합니다.'},
 '쇼핑':{name:'쇼핑 도우미',prompt:'휴대용 키보드를 비교할 기준을 정리해줘',duty:'구매 조건을 정리하고 상품을 비교합니다.'}
};
const personalKey='dockroom-personal-chats';
const chats=JSON.parse(localStorage.getItem(personalKey)||'[]');
function saveChats(){localStorage.setItem(personalKey,JSON.stringify(chats))}
function renderRecentChats(activeId){
 const recent=[...chats].reverse().sort((a,b)=>(b.updatedAt||0)-(a.updatedAt||0));
 app.querySelector('#personal-history-list').innerHTML=recent.map(c=>`<a href="#chat/${encodeURIComponent(c.id)}" ${c.id===activeId?'aria-current="page"':''} title="${esc(c.title)}">${esc(c.title)}</a>`).join('')||'<em>아직 대화가 없습니다.</em>';
}
function personalScreen(id){
 const chat=chats.find(c=>c.id===id);
 let targetKind=chat?.kind||'자동', targetAgent=chat?.agent||'auto';
 app.innerHTML=`<div class="chat-shell"><nav class="personal-rail" aria-label="개인 작업실 대화"><button class="rail-toggle" aria-controls="personal-history-list"><svg viewBox="0 0 24 24" class="nav-icon" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg><span>최근 대화</span></button><div id="personal-history-list"></div></nav><div class="chat-body">
 <div class="chat-top"><strong>${esc(chat?.title||'새 대화')}</strong><small>미리보기</small><a href="#chat" class="chat-new">＋ 새 대화</a></div>
 <div class="chat-stage ${chat?'has-thread':'blank'}">${chat?'<div class="chat-stream" role="log"></div>':'<div class="chat-greeting"><h1>무엇을 도와드릴까요?</h1></div>'}
 <div class="compose-wrap"><form class="chat-compose"><textarea aria-label="메시지" rows="1" placeholder="무엇이든 물어보세요"></textarea><div class="compose-tools"><button type="button" class="options-switch" aria-expanded="false">＋ 옵션</button><small class="mode"></small><button class="send" disabled aria-label="메시지 보내기">↑</button></div><div class="compose-menu" hidden></div></form>
 ${chat?'':'<div class="prompt-chips"><button data-kind="문서 작성">✎　신청서 작성</button><button data-kind="웹 검색">⌕　웹 검색</button><button data-kind="쇼핑">⌑　상품 비교</button></div>'}</div></div></div></div>`;
 const shell=app.querySelector('.chat-shell'),form=shell.querySelector('.chat-compose'),field=form.querySelector('textarea'),send=form.querySelector('.send'),menu=form.querySelector('.compose-menu');
 const toggle=shell.querySelector('.rail-toggle');
 function setFolded(folded){
   shell.classList.toggle('rail-folded',folded);
   toggle.setAttribute('aria-expanded',String(!folded));
   toggle.title=folded?'최근 대화 펼치기':'최근 대화 접기';
   toggle.setAttribute('aria-label',toggle.title);
 }
 const preference=localStorage.getItem('dockroom-history-folded');
 setFolded(preference===null?matchMedia('(max-width:760px)').matches:preference==='yes');
 toggle.onclick=()=>{const folded=!shell.classList.contains('rail-folded');setFolded(folded);localStorage.setItem('dockroom-history-folded',folded?'yes':'no')};
 renderRecentChats(id);
 shell.querySelector('.chat-new').onclick=()=>{if(!chat)personalScreen()};
 function resize(){field.style.height='auto';field.style.height=Math.min(135,field.scrollHeight)+'px';send.disabled=!field.value.trim()}
 field.oninput=resize;
 field.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();if(!send.disabled)form.requestSubmit()}};
 function showMode(){form.querySelector('.mode').textContent=targetAgent==='auto'?(targetKind==='자동'?'':targetKind):(profiles.find(p=>p.id===targetAgent)?.name||'담당 에이전트')}
 function toggleMenu(open){menu.hidden=!open;form.querySelector('.options-switch').setAttribute('aria-expanded',String(open))}
 menu.innerHTML=`<label>담당 에이전트<select><option value="auto">자동 선택</option>${dialogueAgents().map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+'</option>').join('')}</select></label>`+(chat?'<button type="button" data-open="문서">문서 열기</button><button type="button" data-open="브라우저">브라우저 열기</button>':'');
 menu.querySelector('select').value=targetAgent;
 menu.querySelector('select').onchange=e=>{targetAgent=e.target.value;if(chat){chat.agent=targetAgent==='auto'?assigned(chat.kind).id:targetAgent;saveChats()}showMode();toggleMenu(false);field.focus()};
 form.querySelector('.options-switch').onclick=()=>toggleMenu(menu.hidden);
 menu.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>{toggleMenu(false);openArtifact(b.dataset.open)});
 shell.querySelectorAll('[data-kind]').forEach(b=>b.onclick=()=>{targetKind=b.dataset.kind;field.value=personalTypes[targetKind].prompt;showMode();resize();field.focus()});
 function stream(){
 if(!chat)return;
 const box=shell.querySelector('.chat-stream');
 box.innerHTML=chat.messages.map((m,i)=>`<div class="chat-turn ${m.who==='나'?'mine':'theirs'}"><p>${esc(m.text)}</p>${i===1&&chat.notes?'<button class="doc-link">▤　작업 문서 열기 ↗</button>':''}</div>`).join('');
 box.querySelector('.doc-link')?.addEventListener('click',()=>openArtifact('문서'));box.scrollTop=box.scrollHeight;
 }
 form.onsubmit=e=>{e.preventDefault();const text=field.value.trim();if(!text)return;
 if(chat){
 const wantsBrowser=/브라우저|검색|찾아|공고|쇼핑|비교/.test(text);
 if(wantsBrowser)openArtifact('브라우저');
 const reply=chat.openPane==='브라우저'?browserSummary(chat):'요청을 기록했어요. 작업 문서에서 초안을 이어서 편집할 수 있어요.';
 chat.messages.push({who:'나',text},{who:'agent',text:reply});chat.updatedAt=Date.now();saveChats();renderRecentChats(chat.id);field.value='';resize();toggleMenu(false);stream();field.focus();return}
 const kind=targetKind!=='자동'?targetKind:/신청서|문서|초안|지원서|작성/.test(text)?'문서 작성':/쇼핑|상품|가격|구매|키보드/.test(text)?'쇼핑':'웹 검색';
 const club=kind==='문서 작성'&&/동아리|신청서/.test(text);
 const notes=club?'개발 동아리 지원 신청서\n\n지원 동기\n[지원하는 이유와 배우고 싶은 점]\n\n개발 경험\n[프로젝트, 맡은 역할, 해결한 문제]\n\n함께하고 싶은 활동\n[만들고 싶은 프로젝트와 기여할 부분]':kind==='문서 작성'?text+'\n\n목적\n\n주요 내용\n\n마무리':kind==='쇼핑'?'상품 비교 메모\n\n예산 · 용도 · 필수 조건\n\n후보 A\n\n후보 B':'';
 const reply=club?'신청서에 지원 동기, 개발 경험, 함께하고 싶은 활동을 담을 수 있게 초안을 준비했어요. 먼저 직접 만든 프로젝트 하나와 그때 맡은 역할을 알려줄래요?':kind==='문서 작성'?'문서 초안을 준비했어요. 누가 읽을 문서인가요?':kind==='쇼핑'?'어떤 용도로 사용할 예정인가요? 예산과 꼭 필요한 조건을 알려주세요.':'어떤 내용을 중심으로 알아볼까요? 참고할 주소가 있다면 함께 보관할 수 있어요.';
 const c={id:'c'+Date.now(),updatedAt:Date.now(),kind,title:text.slice(0,44),agent:targetAgent==='auto'?assigned(kind).id:targetAgent,notes,address:'',openPane:(kind!=='문서 작성'||/브라우저|공고.*찾/.test(text))?'브라우저':null,pane:'문서',messages:[{who:'나',text},{who:'agent',text:reply}]};chats.push(c);saveChats();location.hash='chat/'+c.id};
 function openArtifact(pane){
 chat.pane=pane;chat.openPane=pane;saveChats();
 let drawer=shell.querySelector('.live-side');
 if(!drawer){drawer=document.createElement('div');drawer.className='live-side';shell.append(drawer)}
 shell.classList.add('split-open');
 drawer.innerHTML='<div class="row live-bar"><div class="filters"><button data-pane="브라우저">브라우저</button><button data-pane="문서">문서</button></div><button aria-label="패널 닫기">×</button></div><div id="artifact-body"></div>';
 drawer.querySelector('[aria-label="패널 닫기"]').onclick=()=>{chat.openPane=null;saveChats();drawer.remove();shell.classList.remove('split-open');field.focus()};
 function artifact(){
 const box=drawer.querySelector('#artifact-body');
 drawer.querySelectorAll('[data-pane]').forEach(b=>b.classList.toggle('selected',b.dataset.pane===chat.pane));
 if(chat.pane==='문서'){box.innerHTML='<label>작업 문서<textarea aria-label="작업 문서" placeholder="조사 내용이나 초안을 작성하세요"></textarea></label><small>이 브라우저에 자동 저장</small>';const field=box.querySelector('textarea');field.value=chat.notes;field.oninput=()=>{chat.notes=field.value;saveChats()};return}
 renderBrowser(box,chat);
 }
 drawer.querySelectorAll('[data-pane]').forEach(b=>b.onclick=()=>{chat.pane=b.dataset.pane;chat.openPane=chat.pane;saveChats();artifact()});artifact();
 }
 showMode();stream();if(chat?.openPane)openArtifact(chat.openPane);if(matchMedia('(min-width:760px)').matches)field.focus();
}
function browserPages(chat){
 return chat.kind==='쇼핑'?[
 {name:'휴대용 키보드 A',body:'무게 450g · 블루투스 연결 · 75% 배열'},
 {name:'휴대용 키보드 B',body:'무게 610g · USB-C 및 블루투스 연결 · 풀사이즈 배열'}
 ]:[
 {name:'개발 동아리 모집 안내',body:'지원 대상은 팀 프로젝트에 관심 있는 개발자입니다. 지원서에는 지원 동기, 개발 경험, 함께 만들고 싶은 프로젝트를 작성합니다.'},
 {name:'지원서 작성 가이드',body:'가장 기억에 남는 프로젝트 한 가지를 선택해 맡은 역할, 해결한 문제, 배운 점을 설명하세요.'}
 ];
}
function browserSummary(chat){
 const page=browserPages(chat)[chat.browserPage];
 return page?'지금 열려 있는 예시 페이지 「'+page.name+'」의 내용이에요. '+page.body:'오른쪽에 '+(chat.kind==='쇼핑'?'상품 비교':'모집 공고')+' 예시 페이지를 열었어요. 항목을 선택하면 그 내용을 보면서 질문할 수 있어요.';
}
function renderBrowser(box,chat){
 const pages=browserPages(chat),page=pages[chat.browserPage];
 function go(index){chat.browserPage=index;saveChats();renderBrowser(box,chat)}
 box.innerHTML=`<div class="browser-chrome"><button type="button" aria-label="목록으로" ${page?'':'disabled'}>←</button><code>demo://${chat.kind==='쇼핑'?'shop':'clubs'}/${page?Number(chat.browserPage)+1:''}</code></div><div class="browser-sheet"><small>예시 사이트</small><h2>${page?esc(page.name):chat.kind==='쇼핑'?'상품 비교':'동아리 모집'}</h2>${page?'<p>'+esc(page.body)+'</p>':pages.map((p,i)=>'<button data-page="'+i+'">'+esc(p.name)+'　→</button>').join('')}</div><details class="reference-url"><summary>참고 주소 보관</summary><form><input required type="url" aria-label="참고 주소" placeholder="https://"><button>저장</button></form><div></div></details>`;
 box.querySelector('.browser-chrome button').onclick=()=>go(null);
 box.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>go(Number(b.dataset.page)));
 const address=box.querySelector('input');address.value=chat.address||'';
 function link(){const slot=box.querySelector('details div');slot.replaceChildren();if(!/^https?:\/\//i.test(chat.address||''))return;const a=document.createElement('a');a.href=chat.address;a.target='_blank';a.rel='noopener';a.textContent='참고 주소를 새 탭에서 열기 ↗';slot.append(a)}
 box.querySelector('form').onsubmit=e=>{e.preventDefault();if(!/^https?:\/\//i.test(address.value)){address.setCustomValidity('HTTP 또는 HTTPS 주소를 입력하세요.');address.reportValidity();return}chat.address=address.value;saveChats();link()};address.oninput=()=>address.setCustomValidity('');link();
}
