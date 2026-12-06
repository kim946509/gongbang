window.renderMonitoring = async function renderMonitoring(host, project, area, view='both', loadReport, preferences={}) {
  const showLogs=view!=='monitoring', showMetrics=view!=='logs';
  const endpoint='/api/monitor/'+encodeURIComponent(host)+'/'+encodeURIComponent(project);
  const load=loadReport || (()=>api(endpoint));
  let data={samples:[],logs:''}, timer, loading=false, disposed=false;
  const heading=el('div',undefined,area);heading.className='monitor-heading';
  el('h2',showMetrics?'서비스 모니터링':'서비스 로그',heading);
  const tools=el('div',undefined,heading);tools.className='monitor-period';
  let range,stamp,charts;
  if(showMetrics){
    range=el('select',undefined,tools);range.ariaLabel='측정 기간';
    for(const [value,title] of [[3600,'최근 1시간'],[21600,'최근 6시간'],[86400,'최근 24시간']])el('option',title,range).value=value;
    stamp=el('p','',area);charts=el('div',undefined,area);charts.className='metric-grid';
    if(preferences.range)range.value=preferences.range;
    range.onchange=()=>{preferences.range=range.value;drawCharts()};
  }
  function drawCharts(){
    const since=Date.now()/1000-Number(range.value);
    const samples=data.samples.filter(row=>row[0]>=since);
    stamp.textContent=samples.length?[hostNames[data.target],new Date(samples.at(-1)[0]*1000).toLocaleString('ko-KR'),samples.length+'회 측정'].filter(Boolean).join(' · '):'이 기간에 수집된 측정 기록이 없습니다.';
    charts.replaceChildren();
    for(const [index,title,unit] of [[1,'CPU 사용률','%'],[2,'메모리 사용량','MiB'],[3,'응답 시간','ms']]){
      const card=el('div',undefined,charts);card.className='metric-box';el('small',title,card);
      const values=samples.filter(row=>Number.isFinite(row[index]));
      if(!values.length){el('p','측정 대기',card);continue}
      el('h3',values.at(-1)[index]+' '+unit,card);
      const bars=el('div',undefined,card);bars.className='metric-bars';bars.ariaLabel=title+' 추이';
      const peak=Math.max(.001,...values.map(row=>row[index])), size=Math.ceil(values.length/60);
      for(let i=0;i<values.length;i+=size){
        const row=values.slice(i,i+size).reduce((a,b)=>a[index]>=b[index]?a:b);
        const bar=el('i',undefined,bars);bar.style.height=Math.max(2,Math.round(100*row[index]/peak))+'%';
        bar.title=new Date(row[0]*1000).toLocaleTimeString('ko-KR')+' · '+row[index]+' '+unit;
      }
      el('small',[values[0],values.at(-1)].map(row=>new Date(row[0]*1000).toLocaleTimeString('ko-KR')).join(' — '),card);
    }
  }
  let log,level,search,follow,logStamp,last;
  const logClock=new Intl.DateTimeFormat('ko-KR',{hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
  if(showLogs){
    if(showMetrics)el('h3','서비스 로그',area);
    logStamp=el('small','',area);
    const filters=el('div',undefined,area);filters.className='log-filters';
    level=el('select',undefined,filters);level.ariaLabel='로그 레벨';
    for(const option of ['전체','INFO','WARN','ERROR','DEBUG','TRACE'])el('option',option,level);
    search=el('input',undefined,filters);search.type='search';search.placeholder='메시지 검색';search.ariaLabel='로그 검색';
    const label=el('label',undefined,filters);follow=el('input',undefined,label);follow.type='checkbox';follow.checked=true;label.append(' 최신 로그 따라가기');
    log=el('div',undefined,area);log.className='log-lines';log.tabIndex=0;log.setAttribute('role','region');log.ariaLabel='서비스 로그 내용';
    if(preferences.level)level.value=preferences.level;
    search.value=preferences.search||'';follow.checked=preferences.follow!==false;
    log.onscroll=()=>{preferences.follow=follow.checked=log.scrollHeight-log.scrollTop-log.clientHeight<8};
    follow.onchange=()=>{preferences.follow=follow.checked;if(follow.checked)log.scrollTop=log.scrollHeight};
    level.onchange=search.oninput=()=>{preferences.level=level.value;preferences.search=search.value;drawLogs(true)};
  }
  function drawLogs(force=false){
    const lines=(data.logs||'').split('\n').filter(Boolean);
    const selection=window.getSelection();
    if(!force && selection && !selection.isCollapsed && log.contains(selection.anchorNode))return;
    const snapshot=[data.target,data.logs,data.message];
    if(!force && last && snapshot.every((value,index)=>value===last[index]))return;
    last=snapshot;
    const query=search.value.trim().toLocaleLowerCase(), atBottom=follow.checked;
    const previousTop=log.scrollTop;
    const anchor=Array.from(log.children).find(row=>row.offsetTop+row.offsetHeight>previousTop);
    const anchorKey=anchor?.dataset.key, delta=anchor?previousTop-anchor.offsetTop:0;
    const fragment=document.createDocumentFragment();
    let selectedAnchor, count=0;
    for(const value of lines){
      if(query&&!value.toLocaleLowerCase().includes(query))continue;
      const entry=value.match(/^(\d{4}-\d\d-\d\dT\S+)\s+(.*)$/);
      const message=entry?entry[2]:value;
      const severity=message.match(/\b(INFO|WARN(?:ING)?|ERROR|DEBUG|TRACE|FATAL)\b/i)?.[1].toUpperCase().replace('WARNING','WARN').replace('FATAL','ERROR')||'';
      if(level.value!=='전체'&&severity!==level.value)continue;
      const row=el('div',undefined,fragment);
      row.dataset.key=value;
      const timestamp=entry?.[1]||'';
      const moment=Date.parse(timestamp.replace(/(\.\d{3})\d+(?=Z$)/,'$1'));
      const time=el('time',Number.isFinite(moment)?logClock.format(moment):timestamp.slice(11,19),row);time.title=timestamp;time.dateTime=timestamp;
      el('b',severity,row).dataset.level=severity;el('span',message,row);
      if(value===anchorKey && !selectedAnchor)selectedAnchor=row;
      count++;
    }
    if(!count)el('p',data.message||'표시할 로그가 없습니다.',fragment);
    log.replaceChildren(fragment);
    logStamp.textContent=[hostNames[data.target]||hostNames[host],project,count+'줄'].join(' · ');
    log.scrollTop=atBottom?log.scrollHeight:selectedAnchor?selectedAnchor.offsetTop+delta:Math.min(previousTop,log.scrollHeight);
  }
  const feedback=el('small','',area);feedback.setAttribute('role','status');
  async function refresh(){
    if(loading||disposed)return;
    loading=true;
    try{
      data=await load();
      if(disposed||!area.isConnected)return;
      if(showMetrics)drawCharts();
      if(showLogs)drawLogs();
      feedback.textContent='';
    }catch(e){if(!disposed)feedback.textContent=e.message}
    finally{loading=false}
  }
  btn(tools,'새로고침',refresh);
  area.addEventListener('studio:dispose',()=>{disposed=true;clearInterval(timer)},{once:true});
  await refresh();
  if(!disposed && area.isConnected)timer=setInterval(()=>{
    if(!area.isConnected){clearInterval(timer);return}
    if(!document.hidden)refresh();
  },showLogs?5000:30000);
};
