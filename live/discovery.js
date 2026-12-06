// Saved candidates live in the catalog. A GitHub search runs only on explicit submission.
window.renderDiscovery = async function renderDiscovery(section, root) {
  const box=el('section',undefined,root);
  box.className='panel catalog-candidates';
  const head=el('div',undefined,box);
  head.className='candidate-head';
  const title=el('h3','검토 후보',head);
  const search=el('details',undefined,box);
  el('summary',section==='tools'?'MCP 서버 후보 찾기':'작업 에이전트 후보 찾기',search);
  const path='/api/discovery/'+section;
  const query=el('input',undefined,search);
  query.type='search';query.ariaLabel='공개 GitHub 검색어';query.placeholder='공개 GitHub 저장소 검색어';
  const results=el('div'),saved=el('div',undefined,box);
  results.className=saved.className='catalog-grid';
  const status=el('p','',box);
  status.setAttribute('role','status');
  function row(parent,item) {
    const card=el('article',undefined,parent);
    card.className='catalog-card';
    el('small',section==='agents'?'작업 에이전트 · 후보':item.repository?'도구 · 후보':'도구 · 출처 미확인',card);
    const heading=el('h3',undefined,card);
    if(item.repository){
      if(item.name && item.name!==item.repository.split('/').at(-1))el('span',item.name+' · ',heading);
      const link=el('a',item.repository+' ↗',heading);
      link.href='https://github.com/'+item.repository;link.rel='noopener noreferrer';link.target='_blank';
    }else heading.textContent=item.name;
    if(item.description)el('p',item.description,card);
    return card;
  }
  async function action(item,kind,extra={}) {
    await api(path,{action:kind,...(item.repository?{repository:item.repository,description:item.description}:{id:item.id}),...extra});
    if(kind==='register'){await route();return}
    await showSaved();
  }
  let version=0;
  async function showSaved() {
    const current=++version;
    const items=await api(path);
    if(current!==version||!box.isConnected)return;
    title.textContent='검토 후보 · '+items.length;
    saved.replaceChildren();
    if(!items.length)el('p','보관한 후보가 없습니다.',saved);
    for(const item of items) {
      const card=row(saved,item);
      const duty=section==='agents'?el('textarea',undefined,el('label','작업 역할',card)):null;
      if(duty){duty.maxLength=6000;duty.value=item.description||item.name;}
      const controls=el('div',undefined,card);controls.className='catalog-actions';
      if(item.repository){
        btn(controls,section==='agents'?'작업 에이전트로 추가':'카탈로그에 추가',()=>action(item,'register',duty?{duty:duty.value}:{}));
      }else{
        const source=el('input',undefined,el('label','공개 GitHub 저장소',controls));
        source.placeholder='소유자/저장소';source.maxLength=140;
        btn(controls,'출처 연결',()=>action(item,'resolve',{repository:source.value.trim()}));
      }
      btn(controls,'제외',()=>action(item,'dismiss'));
    }
  }
  btn(search,'GitHub에서 찾기',async()=>{
    const items=await api(path,{action:'search',query:query.value});
    results.replaceChildren();
    if(!items.length)el('p','검색 결과가 없습니다.',results);
    for(const item of items)btn(row(results,item),'후보에 보관',()=>action(item,'save'));
  });
  search.append(results);
  async function refresh(){
    status.textContent='';
    try{await showSaved()}
    catch(error){status.textContent=error.message;btn(status,'다시 조회',refresh)}
  }
  box.addEventListener('studio:candidates-changed',refresh);
  await refresh();
};
