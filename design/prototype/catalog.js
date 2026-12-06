function catalogCard(name,kind,description,actions){
 return `<article class="catalog-card"><small>${esc(kind)}</small><h3>${esc(name)}</h3><p>${esc(description)}</p><div class="catalog-actions">${actions}</div></article>`;
}
function catalogDetails(name,fields,source){
 const d=document.createElement('dialog');
 const url=/^https?:\/\//i.test(source||'');
 d.innerHTML='<h2>'+esc(name)+'</h2><dl class="catalog-details">'+Object.entries(fields).map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')+'<dt>출처</dt><dd>'+(url?'<a target="_blank" rel="noopener" href="'+esc(source)+'">'+esc(source)+' ↗</a>':esc(source||'공방 로컬 프로필'))+'</dd></dl><button>닫기</button>';
 document.body.append(d);d.onclose=()=>d.remove();d.querySelector('button').onclick=()=>d.close();d.showModal();
}
