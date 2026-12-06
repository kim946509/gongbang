/* Gongbang office. Character artwork and license: /manager-credits.txt. */
(() => {
  'use strict';
  const W=336, BASE_HEIGHT=272, PROJECT_SEATS=6, ROW_HEIGHT=65;
  const directorX=168;
  const directorY=operations=>operations?74:221;
  const reportAisle=operations=>operations?114:187;
  const labels={idle:'대기',active:'작업 중',done:'완료',failed:'실패',stopped:'중단'};
  const colors={idle:'#bbcaba',active:'#2f847a',done:'#357e55',failed:'#b14450',stopped:'#91552f'};
  const peerKinds={peer_request:'협업 요청',peer_reply:'동료 보고',error:'협업 오류'};
  function peerEvent(event){
    return Object.hasOwn(peerKinds,event.kind)&&event.sender?.id&&event.recipient?.id;
  }
  const atlas=new Image();
  atlas.src='/manager-characters.png';

  function element(tag,parent,cls,text){
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(text!==undefined)node.textContent=text;
    parent.append(node);
    return node;
  }
  function seat(slot,operations){
    return [60+(slot%3)*107,(operations?155:87)+Math.floor(slot/3)*ROW_HEIGHT];
  }
  function lounge(slot,operations){const [x,y]=seat(slot,operations);return [x+20,y+16];}

  // Draw to a small fixed-resolution surface so floor seams, sprites, and furniture share a pixel grid.
  function scene(ctx,operations,rows){
    const H=ctx.canvas.height;
    const r=(x,y,w,h,c)=>{ctx.fillStyle=c;ctx.fillRect(x,y,w,h);};
    const ink='#404649',wood='#9a664d',light='#e8b378';
    function plant(x,y,scale=1){
      ctx.save();ctx.translate(x,y);ctx.scale(scale,scale);
      r(-6,-1,14,3,'#ad937e');r(-5,-7,10,6,'#996850');r(-4,-5,7,5,'#cd8869');r(-6,-8,12,3,'#edb589');
      r(-1,-17,2,10,'#5b7354');r(-4,-17,4,7,'#568265');r(-7,-19,4,6,'#558965');
      r(-9,-20,4,3,'#78aa80');r(1,-15,5,4,'#43755e');r(4,-19,4,6,'#56906e');r(5,-21,4,3,'#83b58a');
      r(-1,-22,3,9,'#507e5a');r(0,-24,3,5,'#8eb788');ctx.restore();
    }
    function windowBay(x,y,w){
      r(x-2,y-2,w+4,31,'#829987');r(x,y,w,28,'#586c67');r(x+2,y+2,w-4,23,'#a5cccb');
      r(x+2,y+2,w-4,7,'#b8ded7');r(x+12,y+7,12,2,'#d6e6d9');r(x+15,y+5,6,2,'#d6e6d9');
      for(let j=0;j<w-7;j+=7){
        const hh=[5,8,6,11,7][Math.floor(j/7)%5];
        r(x+2+j,y+25-hh,7,hh,'#87a9a1');r(x+4+j,y+27-hh,2,2,'#bbcdc0');
      }
      for(const fraction of [1/3,2/3]){const xx=x+Math.floor(w*fraction);r(xx,y+1,3,25,'#63776e');r(xx+2,y+2,1,24,'#ded8b8');}
      r(x+1,y+12,w-2,2,'#758980');r(x-3,y+27,w+6,3,'#eee1b9');r(x-2,y+30,w+4,2,'#8e9c87');
    }
    function bookcase(x,y){
      r(x+2,y+2,27,26,'#9b8f76');r(x,y,27,26,wood);r(x+2,y+2,23,19,'#655a4c');
      const books=['#80a99b','#d99878','#dfbd78','#7e929f','#b97e78'];
      for(let j=0;j<7;j++){const h=5+j%3;r(x+3+j*3,y+10-h,2,h,books[j%5]);r(x+3+j*3,y+9,2,1,'#d9c9a4');}
      r(x+1,y+11,25,2,light);r(x+4,y+17,10,4,'#a6ad91');r(x+6,y+16,8,1,'#d9caa2');
      r(x+17,y+14,5,7,'#788f98');r(x+1,y+22,25,2,light);
    }
    function desk(x,y,slot){
      r(x-28,y+5,61,5,'#ab8d77');r(x-28,y-2,3,10,wood);r(x+23,y-2,3,10,wood);
      r(x-30,y-13,60,15,'#72584a');r(x-29,y-13,58,12,'#dba972');r(x-28,y-12,56,2,'#eac291');
      r(x-28,y+1,56,3,'#ad7751');r(x-26,y-6,6,1,'#c18d5f');r(x+17,y-8,4,1,'#c18d5f');
      r(x-12,y-20,23,13,ink);r(x-10,y-18,19,9,'#6d8d89');r(x-8,y-17,6,1,'#a8c9b4');
      r(x-3,y-7,4,2,ink);r(x-7,y-5,12,2,'#636866');r(x-11,y-2,16,2,'#f3d3a5');
      r(x+11,y-3,3,2,'#eee0b9');
      if(slot%2){r(x-23,y-6,5,5,'#ece1c6');r(x-22,y-5,3,1,'#835b48');r(x-18,y-5,2,3,'#c89268');}
      else {r(x+18,y-6,7,5,'#779691');r(x+19,y-7,6,2,'#e1d9b0');}
      r(x-5,y+14,12,2,'#aa8d76');r(x-6,y+8,13,6,'#5c756c');r(x-5,y+6,11,7,'#90aa91');
      r(x-3,y+12,7,2,'#72937e');r(x-5,y+14,2,2,ink);r(x+4,y+14,2,2,ink);
    }
    function settee(x,y){
      r(x+2,y+11,58,4,'#8d9279');r(x+2,y+1,55,12,'#5a7770');r(x+4,y-5,51,12,'#597a76');
      r(x+5,y-4,49,9,'#89a7a0');r(x+7,y-3,45,2,'#a6bcb0');
      r(x+6,y+4,46,6,'#9ab5a7');r(x+28,y+3,1,8,'#708e82');
      r(x,y+1,5,11,'#6b8d84');r(x+54,y+1,5,11,'#6b8d84');
      r(x+2,y+1,2,3,'#acbfae');r(x+55,y+1,2,3,'#acbfae');
      r(x+5,y+12,3,3,wood);r(x+51,y+12,3,3,wood);
    }
    r(0,0,W,H,'#3e4949');r(2,2,W-4,H-5,'#748b7b');
    r(5,4,W-10,43,'#b3c1a6');r(5,4,W-10,4,'#718f80');
    for(let x=7;x<W-7;x+=17){r(x,8,1,32,'#a5b69d');r(x+2,8,1,32,'#bfccb1');}
    r(5,42,W-10,4,'#806a56');r(5,41,W-10,2,'#dec3a0');
    r(5,46,W-10,H-52,'#d7b58e');
    for(let row=0;row<Math.ceil((H-52)/10);row++){
      const y=47+row*10;
      r(5,y,W-10,1,'#c6a27e');
      for(let xx=6+((row*29)%57);xx<329;xx+=57){
        r(xx,y+1,1,8,'#c6a27e');r(xx+1,y+1,Math.min(13,329-xx),1,'#dec09a');
        if(xx<310){r(xx+8,y+6,6,1,'#d1ad85');r(xx+14,y+5,2,1,'#d1ad85');}
      }
    }
    r(5,46,2,H-51,'#b29579');r(329,46,2,H-51,'#b29579');r(3,H-6,330,3,'#8a745e');
    windowBay(16,12,61);windowBay(115,12,65);windowBay(224,12,58);
    bookcase(83,16);bookcase(295,16);
    // A framed architectural drawing beside the west-facing monitors.
    r(190,14,23,18,wood);r(192,16,19,14,'#799598');r(195,19,12,1,'#c0d0bd');
    r(195,19,1,8,'#c0d0bd');r(200,22,8,1,'#c0d0bd');r(204,20,1,6,'#c0d0bd');r(197,26,9,1,'#c0d0bd');
    ctx.save();ctx.translate(0,directorY(operations)-221);
    r(13,205,310,47,'#aa8e73');r(13,203,310,47,'#819d90');r(16,207,304,39,'#aaba9e');
    for(let xx=17;xx<320;xx+=7){r(xx,204,2,2,'#d3cfaa');r(xx,247,2,2,'#cccaac');}
    settee(22,225);settee(252,225);
    // Executive workspace: a high-backed chair, a broad walnut desk and a brass reading lamp.
    r(159,197,18,21,'#505a52');r(161,196,14,19,'#7b6755');r(162,199,12,10,'#a18467');
    r(138,222,62,5,'#8c8c73');r(140,216,4,10,wood);r(191,216,4,10,wood);
    r(136,210,64,10,'#705241');r(137,209,62,9,'#c79562');r(138,210,60,2,'#dfb47e');
    r(141,214,7,1,'#75614b');r(144,208,2,6,'#86663c');r(141,207,8,2,'#c39a58');
    r(183,212,9,4,'#ebd9ab');r(188,212,1,4,'#b99871');r(178,214,3,1,'#725944');
    ctx.restore();
    for(let i=0;i<rows*3;i++){const [x,y]=seat(i,operations);desk(x,y-14,i);}
    plant(15,75);plant(320,129);plant(15,168);
    // Wall-mounted duct and entry threshold.
    r(6,2,324,2,'#596b61');r(153,H-6,30,3,'#d8b891');r(155,H-3,26,2,'#b79979');
  }

  // Fold explicit run events. A historical result stays visible as a result but never keeps a desk busy.
  function assignments(events,agentFor){
    const runs=new Map();
    for(const [index,event] of events.entries()){
      const run=event.runId||'current';
      if(!runs.has(run))runs.set(run,{jobs:new Map(),status:''});
      const record=runs.get(run);
      record.status=event.status||record.status;
      if(['completed','interrupted'].includes(event.kind))record.ending=event.kind;
      if(peerEvent(event)){
        const request=event.kind==='peer_request';
        const worker=request?event.recipient:event.sender,lead=request?event.sender:event.recipient;
        const key=JSON.stringify([worker.id,lead.id]);
        const job={...record.jobs.get(key),id:worker.id,peer:true,run,index};
        if(request)Object.assign(job,{state:'active',task:event.text||'',result:''});
        else Object.assign(job,{state:event.kind==='peer_reply'?'done':'failed',result:event.text||''});
        record.jobs.set(key,job);
        continue;
      }
      const id=agentFor(event)?.id;
      if(!id)continue;
      if(event.kind==='delegated'){
        record.jobs.set(id,{id,state:'active',task:event.text||'',index,run});
      }else if(['result','error','interrupted'].includes(event.kind)){
        const job=record.jobs.get(id)||{id,task:'',run};
        record.jobs.set(id,{...job,state:event.kind==='result'?'done':event.kind==='error'?'failed':'stopped',result:event.text||'',index});
      }
    }
    const visible=new Map();
    for(const record of runs.values())for(const job of record.jobs.values()){
      const id=job.id;
      if(job.state==='active'){
        if(record.ending==='interrupted'||['failed','interrupted','cancelled','error'].includes(record.status))job.state='stopped';
        else if(record.ending==='completed'||['done','completed','complete','succeeded'].includes(record.status))job.state=job.peer?'stopped':'done';
      }
      const other=visible.get(id);
      if(!other||(job.state==='active'&&other.state!=='active')||
        (job.state==='active')===(other.state==='active')&&job.index>other.index)visible.set(id,job);
    }
    return visible;
  }

  function renderManagerOffice(host,agents=[],events=[],representative={}){
    const director={id:'office:representative',name:representative.name||'공방 대표',duty:representative.duty||'',engine:representative.engine};
    host.replaceChildren();
    const root=element('section',host,'manager-office');
    const header=element('header',root,'manager-office-head');
    element('h2',header,'','에이전트 작업실');
    const pager=element('select',header,'manager-office-floor');pager.setAttribute('aria-label','작업실 층 선택');
    const stage=element('div',root,'manager-office-stage');
    const canvas=element('canvas',stage);canvas.width=W;canvas.setAttribute('aria-hidden','true');
    const targets=element('div',stage,'manager-office-targets');
    const exchange=element('div',root,'manager-office-exchange');exchange.hidden=true;
    exchange.setAttribute('role','group');exchange.setAttribute('aria-label','최근 직원 간 협업');
    const exchangeTitle=element('strong',exchange),exchangeRoute=element('div',exchange);
    const roster=element('div',root,'manager-office-roster');roster.setAttribute('aria-label','작업실 에이전트 선택');
    const details=element('section',root,'manager-office-details');details.setAttribute('aria-label','선택한 에이전트');
    const line=element('div',details,'manager-office-detail-head');
    const name=element('strong',line),badge=element('span',line,'manager-office-badge');
    const assignment=element('p',details),outcome=element('p',details,'manager-office-outcome');
    const credit=element('a',root,'manager-office-credit','캐릭터 크레딧');credit.href='/manager-credits.txt';credit.target='_blank';credit.rel='noopener';
    const base=document.createElement('canvas');base.width=W;
    let layoutKey='';
    const ctx=canvas.getContext('2d');ctx.imageSmoothingEnabled=false;
    const motion=matchMedia('(prefers-reduced-motion: reduce)');
    let team=[],floors=[],floor=0,jobs=new Map(),selected='',signature='',seen=null,previous=0,raf=0,disposed=false;
    let actors=new Map(),people=new Map(),lastReport=null,exchangeKey='';
    const idle={state:'idle',task:''};
    const track=new Map();
    let stageWidth=0;
    function current(){return floors[floor]?.staff.filter(Boolean)||[];}
    function agentFor(e){
      if(e.agentId||e.agent?.id)return team.find(a=>a.id===(e.agentId||e.agent.id));
      if(e.screen)return team.find(a=>a.screen===e.screen);
      return team.find(a=>a.id===e.agent||a.name===(e.agent?.name||e.agent));
    }
    function work(p,phase,points){
      p.phase=phase;p.path=points.filter(([x,y],i)=>i||x!==p.x||y!==p.y);
    }
    function rest(p,active){
      [p.x,p.y]=active?seat(p.slot,p.operations):lounge(p.slot,p.operations);
      p.phase=active?'working':'idle';p.path=[];p.queue=[];p.wait=0;
    }
    function reorganize(agents){
      const ids=new Set();
      team=agents.filter(a=>a?.id&&a.id!==director.id&&!ids.has(a.id)&&ids.add(a.id));
      for(const id of actors.keys())if(!ids.has(id))actors.delete(id);
      floors=[];
      for(const kind of ['project','system','custom']){
        const members=team.filter(a=>(['project','custom'].includes(a.kind)?a.kind:'system')===kind);
        if(!track.has(kind))track.set(kind,[]);
        const order=track.get(kind),remaining=new Set(members.map(a=>a.id));
        for(let n=0;n<order.length;n++)if(!remaining.has(order[n]))order[n]=null;
        for(const a of members)if(!order.includes(a.id)){
          const empty=order.indexOf(null);if(empty===-1)order.push(a.id);else order[empty]=a.id;
        }
        while(order.length&&!order[order.length-1])order.pop();
        const byId=new Map(members.map(a=>[a.id,a]));
        const operations=kind==='system';
        const floorSize=operations?Math.max(1,order.length):PROJECT_SEATS;
        for(let n=0;n<order.length;n+=floorSize){
          const staff=order.slice(n,n+floorSize).map(id=>byId.get(id));
          if(!staff.some(Boolean))continue;
          const nFloor=floors.length;
          floors.push({kind,number:n/floorSize+1,staff});
          for(const [slot,a] of staff.entries())if(a){
            let p=actors.get(a.id);
            if(!p||p.slot!==slot||p.operations!==operations){p={id:a.id,slot,operations};rest(p,false);actors.set(a.id,p);}
            p.floor=nFloor;
          }
        }
      }
      if(!floors.length)floors.push({kind:'system',number:1,staff:[]});
    }
    function select(id){
      selected=id;
      for(const p of people.values()){
        p.chip.setAttribute('aria-pressed',String(p.id===id));p.target.setAttribute('aria-pressed',String(p.id===id));
      }
      detail();paint(performance.now());
    }
    function showExchange(e){
      const key=JSON.stringify(e?[e.kind,e.sender,e.recipient,team.some(a=>a.id===e.sender.id),team.some(a=>a.id===e.recipient.id)]:[]);
      if(key===exchangeKey)return;
      exchangeKey=key;exchange.hidden=!e;exchangeRoute.replaceChildren();
      if(!e)return;
      exchangeTitle.textContent=peerKinds[e.kind];
      for(const [i,person] of [e.sender,e.recipient].entries()){
        if(i)element('span',exchangeRoute,'','→');
        const target=actors.get(person.id);
        if(!target)element('span',exchangeRoute,'',person.name||person.screen);
        else{
          const control=element('button',exchangeRoute,'',person.name||person.screen);control.type='button';
          control.onclick=()=>{floor=actors.get(person.id).floor;selected=person.id;pager.value=String(floor);redrawRoster();};
        }
      }
    }
    function detail(){
      const boss=selected===director.id;
      const a=boss?director:team.find(a=>a.id===selected),j=jobs.get(selected)||idle;
      name.textContent=a?.name||'';badge.hidden=false;badge.textContent=boss?['총괄 매니저',director.engine].filter(Boolean).join(' · '):labels[j.state];badge.dataset.state=j.state;
      assignment.textContent=j.task||a?.duty||'아직 배정된 작업이 없습니다.';
      const report=boss&&lastReport;
      outcome.textContent=report?(report.agent+' · '+report.text):(j.result||'');
      outcome.hidden=!outcome.textContent||outcome.textContent===j.task;
    }
    function buildControl(a,p,boss){
      const chip=element('button',roster,'manager-office-chip');chip.type='button';
      const dot=element('span',chip,'manager-office-mark');dot.setAttribute('aria-hidden','true');
      element('span',chip,'',a.name);const state=element('span',chip,'manager-office-chip-state');
      const target=element('button',targets,'manager-office-target');target.type='button';
      const plate=element('span',target,'manager-office-nameplate',a.name);plate.setAttribute('aria-hidden','true');
      for(const node of [chip,target]){node.dataset.role=boss?'representative':'employee';node.dataset.agentId=a.id;}
      target.onclick=chip.onclick=()=>select(a.id);
      Object.assign(p,{chip,target,state,plate});people.set(a.id,p);
    }
    const chief={id:director.id,slot:-1,x:directorX,y:directorY(false),phase:'representative',path:[]};
    function redrawRoster(){
      const view=floors[floor],operations=view.kind==='system';
      const rows=Math.max(2,Math.ceil(view.staff.length/3)),layout=view.kind+'-'+rows;
      if(layout!==layoutKey){
        layoutKey=layout;
        canvas.height=base.height=BASE_HEIGHT+(rows-2)*ROW_HEIGHT;
        stage.style.setProperty('--office-height',String(canvas.height));
        ctx.imageSmoothingEnabled=false;
        scene(base.getContext('2d'),operations,rows);
        chief.y=directorY(operations);
      }
      const group=current(),key=JSON.stringify([floor,...group.map(a=>[a.id,a.name,a.screen])]);
      if(key!==signature){
        signature=key;people.clear();roster.replaceChildren();targets.replaceChildren();
        buildControl(director,chief,true);
        for(const a of group)buildControl(a,actors.get(a.id),false);
        measure();
      }
      for(const p of people.values()){
        const boss=p===chief,j=jobs.get(p.id)||idle,a=boss?director:team.find(a=>a.id===p.id);
        const status=boss?'총괄 매니저':labels[j.state];
        p.chip.dataset.state=j.state;p.state.textContent=status;
        p.target.setAttribute('aria-label',a.name+' · '+status);p.target.title=a.name+' · '+status;
      }
      select(selected);
    }
    function measure(){
      stageWidth=stage.clientWidth;
      for(const p of people.values()){
        p.plate.style.maxWidth=Math.max(40,Math.floor(stageWidth*.285))+'px';
        p.labelW=p.plate.offsetWidth;p.labelH=p.plate.offsetHeight;
      }
    }
    function captions(){
      if(!stageWidth)return;
      const scale=stageWidth/W,boxes=[];
      for(const p of [...people.values()].sort((a,b)=>a.y-b.y||a.x-b.x)){
        const x=p.x*scale,y=p.y*scale,w=p.labelW,h=p.labelH;
        const left=Math.max(2,Math.min(x-w/2,stageWidth-w-2));
        let top=y+2;
        for(const box of boxes.sort((a,b)=>a.bottom-b.bottom)){
          if(left<box.right+2&&left+w>box.left-2&&top<box.bottom+2&&top+h>box.top-2)top=box.bottom+2;
        }
        p.plate.style.marginLeft=Math.round(left-x)+'px';p.plate.style.marginTop=Math.round(top-y)+'px';
        boxes.push({left,right:left+w,top,bottom:top+h});
      }
    }
    function paint(now){
      if(disposed)return;
      ctx.drawImage(base,0,0);
      for(const p of people.values()){
        if(p===chief)continue;
        const [x,y]=seat(p.slot,p.operations),a=team.find(a=>a.id===p.id);
        function prop(dx,dy,w,h,c){ctx.fillStyle=c;ctx.fillRect(x+dx,y+dy,w,h);}
        if(['소스','Git','테스트','소스 흐름','ERD'].includes(a.screen)){
          prop(16,-33,10,12,'#475b5a');prop(17,-32,8,8,'#8cb0a7');prop(20,-21,3,2,'#586d65');
        }else if(['로그','모니터링','배포','호스트','호스트 목록'].includes(a.screen)){
          prop(-26,-30,10,11,'#6b7774');prop(-25,-28,8,1,'#aeb9a6');prop(-25,-25,8,1,'#aeb9a6');
          prop(-19,-22,1,1,'#cbb07e');
        }else{
          prop(-25,-22,9,6,'#e8d9ae');prop(-24,-24,8,4,'#a88578');prop(-24,-23,6,1,'#f0cf9f');
        }
      }
      for(const p of [...people.values()].sort((a,b)=>a.y-b.y)){
        const x=Math.round(p.x), y=Math.round(p.y),j=jobs.get(p.id)||idle;
        const boss=p===chief,walking=p.path.length>0,working=p.phase==='working';
        const step=motion.matches?1:Math.floor(now/145);
        const direction=walking?p.dir||'front':working?'back':p.phase==='handoff'?(x<(p.reportX??directorX)?'right':'left'):'front';
        const row=direction==='back'?1:['right','left'].includes(direction)?2:0;
        const frame=walking?[0,1,2,1][step%4]:working?3+(motion.matches?0:Math.floor(now/380)%2):1;
        const skin=boss?3:(p.slot+floor)%6,yy=y+(working?2:0);
        ctx.fillStyle='#827d6899';ctx.fillRect(x-6,y-1,12,2);
        if(atlas.complete&&atlas.naturalWidth){
          ctx.save();ctx.translate(x,yy);if(direction==='left')ctx.scale(-1,1);
          ctx.drawImage(atlas,16*frame,96*skin+32*row,16,32,-8,-32,16,32);ctx.restore();
        }
        if(boss){
          // Tailored navy jacket, white collar and brass tie pin on the director's front-facing sprite.
          const r=(dx,dy,w,h,c)=>{ctx.fillStyle=c;ctx.fillRect(x+dx,y+dy,w,h);};
          r(-5,-24,10,2,'#443d3c');r(-6,-22,6,2,'#504747');r(-6,-20,2,3,'#595053');
          r(-5,-18,4,2,'#314654');r(1,-18,4,2,'#314654');r(-1,-18,2,1,'#586364');
          r(-4,-18,2,1,'#a9c5bb');r(2,-18,2,1,'#a9c5bb');
          r(-6,-12,12,8,'#263949');r(-4,-13,8,6,'#354b59');r(-2,-13,4,3,'#f7ead2');
          r(-1,-11,2,5,'#ab7350');r(0,-9,1,1,'#e6bb7e');r(3,-10,2,1,'#e7d5a7');
          r(-5,-5,4,4,'#364353');r(1,-5,4,4,'#364353');
        }
        if(p.phase==='handoff'){
          ctx.fillStyle='#796e4f';ctx.fillRect(x+7,y-13,8,6);
          ctx.fillStyle='#fcf1ce';ctx.fillRect(x+8,y-12,6,4);ctx.fillStyle='#8ba79b';ctx.fillRect(x+9,y-11,4,1);
        }
        if(selected===p.id){
          ctx.fillStyle='#325c58';ctx.fillRect(x-10,y+2,5,1);ctx.fillRect(x+5,y+2,5,1);
          ctx.fillRect(x-10,y,1,2);ctx.fillRect(x+9,y,1,2);
        }
        if(j.state!=='idle'){
          const xx=x+6,yy=y-28;
          ctx.fillStyle='#404c4b';ctx.fillRect(xx,yy,9,8);ctx.fillRect(xx+1,yy+7,2,2);
          ctx.fillStyle=colors[j.state];ctx.fillRect(xx+1,yy+1,7,6);
          ctx.fillStyle='#fffbe5';
          if(j.state==='active'){for(let n=0;n<3;n++)ctx.fillRect(xx+2+n*2,yy+3,1,1);}
          else if(j.state==='done'){ctx.fillRect(xx+2,yy+3,1,1);ctx.fillRect(xx+3,yy+4,1,1);ctx.fillRect(xx+4,yy+3,1,1);ctx.fillRect(xx+5,yy+2,1,1);}
          else {ctx.fillRect(xx+4,yy+1,1,3);ctx.fillRect(xx+4,yy+5,1,1);}
        }
        if(working){const [dx,dy]=seat(p.slot,p.operations);ctx.fillStyle='#c3e0ad';ctx.fillRect(dx-7,dy-29,7,1);ctx.fillRect(dx-7,dy-27,4,1);}
        p.target.dataset.phase=p.phase;p.target.style.left=(100*x/W)+'%';p.target.style.top=(100*y/canvas.height)+'%';
      }
      captions();
    }
    // Preserve a short observed job when delegation and report arrive in the same poll.
    // Only newly observed events enqueue animations. The first snapshot is positioned immediately.
    function advance(p,elapsed){
      let budget=elapsed;
      for(let i=0;i<15&&budget>0;i++){
        if(p.path.length){
          const [x,y]=p.path[0],dx=x-p.x,dy=y-p.y,span=Math.abs(dx)+Math.abs(dy),need=span/0.19;
          p.dir=dx===0?(dy<0?'back':'front'):(dx<0?'left':'right');
          if(need>budget){p.x+=dx*budget/need;p.y+=dy*budget/need;return;}
          p.x=x;p.y=y;p.path.shift();budget-=need;continue;
        }
        if(p.wait>0){const used=Math.min(p.wait,budget);p.wait-=used;budget-=used;if(p.wait>0)return;}
        const [sx,sy]=seat(p.slot,p.operations),[ix,iy]=lounge(p.slot,p.operations),lane=sx-35,aisle=reportAisle(p.operations);
        if(p.phase==='to-desk'){p.phase='working';p.wait=420;continue;}
        if(p.phase==='to-representative'||p.phase==='to-peer'){p.phase='handoff';p.wait=760;continue;}
        if(p.phase==='handoff'){
          work(p,'returning',[[p.x,aisle],[lane,aisle],[lane,iy],[ix,iy]]);continue;
        }
        if(p.phase==='returning'){p.phase='idle';p.reportX=undefined;}
        const next=p.queue[0];
        if(!next)return;
        if(next==='report'){
          // Deliver one report at this desk at a time, even when a poll contains several results.
          const occupied=[...actors.values()].some(q=>q!==p&&q.floor===p.floor&&['to-representative','handoff'].includes(q.phase));
          if(occupied)return;
        }
        p.queue.shift();
        if(next==='work'){
          if(p.phase!=='working')work(p,'to-desk',[[sx,p.y],[sx,sy]]);
        }else if(next==='report'){
          p.reportX=directorX;
          const hx=p.slot%3===2?directorX+32:directorX-32;
          work(p,'to-representative',[[lane,p.y],[lane,aisle],[hx,aisle],[hx,directorY(p.operations)+3]]);
        }else if(next?.peer){
          const recipient=actors.get(next.peer);
          if(recipient?.floor===p.floor){
            const [dx,dy]=seat(recipient.slot,recipient.operations),hx=dx+(dx>sx?-25:25);
            p.reportX=dx;
            work(p,'to-peer',[[lane,p.y],[lane,dy+18],[hx,dy+18],[hx,dy+3]]);
          }else if(p.phase!=='idle')work(p,'returning',[[sx,iy],[ix,iy]]);
        }else if(p.phase!=='idle'){work(p,'returning',[[sx,iy],[ix,iy]]);}
      }
    }
    function animate(now){
      raf=0;if(disposed)return;
      const elapsed=Math.min(now-(previous||now),64);previous=now;
      let again=false;
      for(const p of actors.values()){
        advance(p,elapsed);
        if(p.queue.length||p.phase!=='idle')again=true;
      }
      paint(now);if(again&&!motion.matches&&!document.hidden)raf=requestAnimationFrame(animate);
    }
    function schedule(){if(!raf&&!disposed&&!motion.matches&&!document.hidden){previous=0;raf=requestAnimationFrame(animate);}}
    function changeFloor(next){
      floor=next;pager.value=String(next);selected=current()[0]?.id||director.id;redrawRoster();schedule();
    }
    pager.onchange=()=>changeFloor(Number(pager.value));
    function settingsChanged(){
      if(raf)cancelAnimationFrame(raf);raf=0;
      if(motion.matches)for(const p of actors.values())rest(p,jobs.get(p.id)?.state==='active');
      paint(performance.now());schedule();
    }
    function update(agents=[],events=[]){
      if(disposed)return;
      const before=actors.size&&floors[floor],floorKind=before?.kind,nFloor=before?.number;
      reorganize(agents);jobs=assignments(events,agentFor);
      const options=floors.map(f=>f.kind==='system'?'공방 운영팀':
        (f.kind==='project'?'프로젝트팀':'사용자 에이전트팀')+' · '+f.number+'층');
      if(options.join()!==Array.from(pager.options,o=>o.text).join()){
        pager.replaceChildren();options.forEach((label,i)=>pager.add(new Option(label,String(i))));
      }
      pager.hidden=false;
      floor=Math.max(0,floors.findIndex(f=>f.kind===floorKind&&f.number===nFloor));
      const fresh=seen!==null;
      if(!seen)seen=new Set();
      lastReport=null;
      let latestExchange;
      for(const [index,e] of events.entries()){
        const peer=peerEvent(e);
        if(peer)latestExchange=e;
        const a=peer?team.find(a=>a.id===(e.kind==='peer_request'?e.recipient.id:e.sender.id)):agentFor(e);
        if(!a)continue;
        const ticket=JSON.stringify([e.runId||'',e.id??index,e.kind]);
        if(e.kind==='result')lastReport={agent:a.name,text:e.text};
        if(seen.has(ticket))continue;
        seen.add(ticket);
        if(!fresh)continue;
        const p=actors.get(a.id);
        if(peer){
          if(e.kind==='peer_request'){p.queue.push('work');floor=p.floor;selected=a.id;}
          else{
            p.wait=0;p.queue.push(e.kind==='peer_reply'?{peer:e.recipient.id}:'stop');
            if(jobs.get(a.id)?.state==='active')p.queue.push('work');
          }
          continue;
        }
        if(e.kind==='delegated'){p.queue.push('work');floor=p.floor;selected=a.id;}
        if(e.kind==='result'){
          if(p.phase==='working')p.wait=0;
          p.queue.push('report');
        }
        if(e.kind==='error'||e.kind==='interrupted')p.queue.push('stop');
      }
      showExchange(latestExchange);
      for(const p of actors.values()){
        const active=jobs.get(p.id)?.state==='active';
        if(!fresh||motion.matches)rest(p,active);
        else{
          const headedToWork=p.queue.length?p.queue[p.queue.length-1]==='work':['to-desk','working'].includes(p.phase);
          if(headedToWork&&!active)p.queue.push('stop');
          advance(p,.001);
        }
      }
      if(selected!==director.id&&!current().some(a=>a.id===selected))selected=current()[0]?.id||director.id;
      pager.value=String(floor);redrawRoster();schedule();
    }
    const observer=new ResizeObserver(()=>{measure();paint(performance.now());});observer.observe(stage);
    function imageReady(){paint(performance.now());}
    atlas.addEventListener('load',imageReady);
    motion.addEventListener('change',settingsChanged);document.addEventListener('visibilitychange',settingsChanged);
    update(agents,events);
    return {update,dispose(){
      disposed=true;observer.disconnect();cancelAnimationFrame(raf);motion.removeEventListener('change',settingsChanged);
      document.removeEventListener('visibilitychange',settingsChanged);atlas.removeEventListener('load',imageReady);root.remove();
    }};
  }
  window.renderManagerOffice=renderManagerOffice;
})();
