function rootPath(p) {
  return p.path || '~/projects/'+p.name.toLowerCase().replaceAll(' ','-');
}
function overview() {
  const node = (icon,label,name,caption,href) => `<a class="node" href="${href}"><span class="node-icon">${icon}</span><small>${label}</small><h2>${name}</h2><p>${caption}</p></a>`;
  const rows = projects.map(p=>`<div class="work-row"><a href="#project/${p.id}"><b>${esc(p.name)}</b><small>${esc(rootPath(p))}</small></a>${hostlink(p.host)}${status(p.running)}<a class="enter" aria-label="${esc(p.name)} 열기" href="#project/${p.id}">↗</a></div>`).join('');
  app.innerHTML=title('워크스페이스','프로젝트의 작업 위치와 연결된 장비를 확인하세요.','<button class="primary" id="new">＋ 새 프로젝트</button>')+
    '<div class="section-title"><h2>서버 연결</h2><em>시안 구성</em></div><div class="network">'+
    node('▣','공방 서버','Mac','웹 UI 제공 · 로컬 작업 가능','#host/0')+
    '<div class="wire"><span>SSH / SFTP</span></div>'+
    node('▤','원격 작업 호스트','개발 서버','원격 파일 · CLI · 컨테이너','#host/1')+
    '</div><div class="section-title"><h2>프로젝트 작업 위치</h2><a href="#projects">전체 프로젝트 ↗</a></div><div class="work-table"><div class="work-row legend"><span>프로젝트 / 소스 경로</span><span>작업 호스트</span><span>런타임</span></div>'+rows+'</div>';
  document.querySelector('#new').onclick=()=>dialog.showModal();
  pageAgent('개요');
}
