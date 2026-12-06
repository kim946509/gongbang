const logSamples=[
 ['INFO','서비스 시작 완료'],['INFO','상태 확인 성공'],['WARN','응답 지연 감지'],
 ['ERROR','연결 시간 초과'],['INFO','재시도 성공'],['INFO','상태 확인 성공']
];
function bindTelemetry(p){
 const log=app.querySelector('.project-logs'),monitor=app.querySelector('.project-monitor');
 const seed=samples.findIndex(s=>s.id===p.id);
 const context=esc(p.name)+' · '+esc(hosts[p.host]);
 log.innerHTML='<h3>서비스 로그</h3><small>'+context+' · 예시 기록</small><div class="log-filters"><select aria-label="로그 레벨"><option>전체</option><option>INFO</option><option>WARN</option><option>ERROR</option></select><input type="search" placeholder="메시지 검색" aria-label="로그 검색"></div><div class="log-lines" aria-live="polite"></div>';
 const rows=seed<0?[]:logSamples.map(([level,message],i)=>({time:'14:'+String(20+i).padStart(2,'0')+':'+String(12+seed).padStart(2,'0'),level,message:p.name+' · '+message}));
 function filterLogs(){
 const level=log.querySelector('select').value,query=log.querySelector('input').value.trim().toLowerCase();
 const visible=rows.filter(r=>(level==='전체'||r.level===level)&&r.message.toLowerCase().includes(query));
 log.querySelector('.log-lines').innerHTML=visible.map(r=>'<div><time>'+r.time+'</time><b data-level="'+r.level+'">'+r.level+'</b><span>'+esc(r.message)+'</span></div>').join('')||'<p>표시할 로그가 없습니다.</p>';
 }
 log.querySelector('select').onchange=filterLogs;log.querySelector('input').oninput=filterLogs;filterLogs();
 monitor.innerHTML='<h3>서비스 모니터링</h3><small>'+context+' · 예시 측정 기록</small><p class="monitor-status"></p><div class="metric-grid"></div>';
 const metrics=[['CPU 사용률','%',12+3*seed],['메모리 사용량','MB',96+24*seed],['응답 시간','ms',28+7*seed]];
 monitor.querySelector('.metric-grid').innerHTML=seed<0?'<p>아직 측정 기록이 없습니다.</p>':metrics.map(([label,unit,start],i)=>{
 const values=[2,3,1,4,7,3,4,6,2,3,2,4].map((v,j)=>start+v*((j+seed+i)%3+1));
 const max=Math.max(...values);
 return '<div class="metric-box"><small>'+label+'</small><h2>'+values.at(-1)+' '+unit+'</h2><div class="metric-bars" aria-label="최근 12개 측정값">'+values.map(v=>'<i title="'+v+' '+unit+'" style="height:'+Math.round(100*v/max)+'%"></i>').join('')+'</div><small>14:14 — 14:25</small></div>';
 }).join('');
 return ()=>monitor.querySelector('.monitor-status').textContent=(p.host===2?'호스트 오프라인':p.running?'서비스 실행 중':'서비스 중지됨')+' · '+(seed<0?'측정 대기':'마지막 기록 14:25');
}
