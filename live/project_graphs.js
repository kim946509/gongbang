/* Project flow and architecture use the same directed graph and text alternatives. */
(() => {
  'use strict';
  const mounts = new WeakMap();
  const kinds = {service:'서비스', database:'데이터베이스', cache:'캐시', host:'호스트',
    client:'클라이언트', repository:'저장소', external:'외부 시스템', file:'파일', route:'경로',
    project:'프로젝트', module:'모듈', workflow:'워크플로', table:'테이블', component:'구성 요소',
    framework:'프레임워크', environment:'배포 환경', branch:'브랜치', storage:'브라우저 저장소', page:'페이지', document:'문서'};
  const planKinds = ['service','database','cache','host','client','repository','external'];
  const kindLabel = kind => kinds[kind] || kind || '항목';
  const nodeTitle = node => node.label + ' · ' + (node.group ? node.group + ' / ' : '') + kindLabel(node.kind);
  function add(parent, tag, text, klass) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (klass) node.className = klass;
    parent.append(node);
    return node;
  }
  function button(parent, title, click) {
    const node = add(parent,'button',title);
    node.type = 'button';
    node.onclick = click;
    return node;
  }
  function field(parent, text, tag) {
    const label = add(parent,'label',text);
    return add(label,tag);
  }
  const style = [
    {selector:'node', style:{'shape':'round-rectangle','width':104,'height':37,'background-color':'#e3efe5',
      'border-width':1.4,'border-color':'#78937e','color':'#253b2a','font-size':11,'font-weight':550,
      'label':'data(label)','text-valign':'center','text-halign':'center','text-wrap':'ellipsis','text-max-width':96}},
    {selector:'node.bucket',style:{'background-color':'#d8e6f3','border-color':'#718ca6','color':'#263f55'}},
    {selector:'node.plan',style:{'background-color':'#fff0cf','border-color':'#9d793c','border-style':'dashed','color':'#513d20'}},
    {selector:'edge',style:{'width':1.4,'line-color':'#8b9a90','target-arrow-shape':'triangle',
      'target-arrow-color':'#75877b','curve-style':'bezier','arrow-scale':0.85}},
    {selector:'edge.plan',style:{'line-color':'#a8803c','target-arrow-color':'#a8803c','line-style':'dashed'}},
    {selector:':selected',style:{'border-width':3,'border-color':'#226f4f','line-color':'#226f4f','target-arrow-color':'#226f4f'}}
  ];

  window.renderProjectGraph = function renderProjectGraph(area,kind,initial,save) {
    mounts.get(area)?.();
    const architecture = kind === 'architecture', editable = architecture && typeof save === 'function';
    const root = add(area,'div',undefined,'project-graph');
    const heading = add(root,'div',undefined,'pg-heading');
    add(heading,'h2',architecture?'프로젝트 아키텍처':'프로젝트 소스 흐름');
    const summary = add(heading,'p'), coverage = add(heading,'small');
    const tools = add(root,'div',undefined,'pg-tools');
    const groups = field(tools,'범위','select');
    const categories = field(tools,'종류 필터','select');
    const search = field(tools,'항목 찾기','input'); search.type='search';
    const picker = field(tools,'항목 선택','select');
    const zoomTools = add(tools,'div',undefined,'pg-buttons');
    const zoom = factor => {
      if (cy) cy.zoom({level:cy.zoom()*factor, renderedPosition:{x:cy.width()/2,y:cy.height()/2}});
    };
    button(zoomTools,'축소',()=>zoom(.8));
    button(zoomTools,'확대',()=>zoom(1.25));
    button(zoomTools,'전체 맞춤',()=>cy?.fit(undefined,28));
    const canvas = add(root,'div',undefined,'pg-canvas');
    canvas.setAttribute('role','img');
    const details = add(root,'div',undefined,'pg-detail');
    const list = add(root,'details',undefined,'pg-list');
    const listTitle=add(list,'summary');
    const listBody=add(list,'div');
    const editor = editable ? add(root,'div',undefined,'pg-editor') : null;
    const status = add(root,'p',undefined,'pg-status');status.setAttribute('role','status');
    let graph=initial, byId, groupNames, group='', category='', selected='', cy=null, disposed=false, saving=false;
    let linkPicking=false, firstLink=null, linkButton, from, to, edgeLabel;
    const bucket = n => n.group || kindLabel(n.kind);
    const origin = n => n.origin==='plan'?'설계안':'프로젝트 자료';
    const fullNodes = () => graph.nodes || [];
    const fullEdges = () => graph.edges || [];
    const groupNodes = () => fullNodes().filter(n=>!group || bucket(n)===group);
    const categoriesOf = nodes => [...new Set(nodes.map(n=>kindLabel(n.kind)))];
    const overviewLimit = () => (root.clientWidth<640 ? 12 : 24);
    const visibleNodes = () => groupNodes().filter(n=>!category || kindLabel(n.kind)===category);
    const titleFor = id => byId.has(id)?nodeTitle(byId.get(id)):id;

    function dispose() {
      disposed=true;
      cy?.destroy();cy=null;
      observer.disconnect();
      area.removeEventListener('studio:dispose',dispose);
      mounts.delete(area);
      root.remove();
    }
    const observer = new ResizeObserver(() => { if (cy) cy.resize(); });
    observer.observe(canvas);
    mounts.set(area,dispose);
    area.addEventListener('studio:dispose',dispose,{once:true});

    function selectNode(id,drill=true) {
      const node=byId.get(id);
      if(!node)return;
      if(drill && (group && bucket(node)!==group || category && kindLabel(node.kind)!==category ||
          !group && fullNodes().length>overviewLimit() || group && !category && groupNodes().length>overviewLimit())){
        group=bucket(node);groups.value=group;category='';
        const scoped=groupNodes();
        if(scoped.length>overviewLimit() && categoriesOf(scoped).length>1)category=kindLabel(node.kind);
        draw();
      }
      selected=id;
      if(![...picker.options].some(option=>option.value===id)){search.value='';fillPicker();}
      picker.value=id;
      if(cy){
        cy.elements().unselect();
        const item=cy.getElementById('n:'+id);
        if(item.length){
          item.select();
          if(drill || cy.zoom()<.85){cy.zoom(Math.max(cy.zoom(),1));cy.center(item);}
        }
      }
      showDetails();
    }
    function showDetails() {
      details.replaceChildren();
      const n=byId.get(selected);
      if(!n){add(details,'p',fullNodes().length?'항목을 선택하면 연결 방향과 근거를 확인할 수 있습니다.':'표시할 항목이 없습니다.');return;}
      add(details,'h3',nodeTitle(n));
      add(details,'small',origin(n));
      if(n.detail)add(details,'p',n.detail);
      const neighbours=fullEdges().filter(e=>e.source===n.id || e.target===n.id);
      if(!neighbours.length){add(details,'p','연결된 항목이 없습니다.');return;}
      const ul=add(details,'ul');
      for(const e of neighbours){
        const incoming=e.target===n.id,other=incoming?e.source:e.target;
        const li=add(ul,'li');
        add(li,'span',incoming?'들어오는 연결':'나가는 연결');
        button(li,byId.get(other)?.label || other,()=>selectNode(other));
        add(li,'small',[e.label,origin(e)].filter(Boolean).join(' · '));
      }
    }
    function fillPicker() {
      const query=search.value.trim().toLocaleLowerCase();
      picker.replaceChildren(new Option('항목 선택',''));
      for(const n of visibleNodes()){
        if(!query || nodeTitle(n).toLocaleLowerCase().includes(query))picker.add(new Option(nodeTitle(n),n.id));
      }
      picker.value=selected;
    }
    picker.onchange=()=>selectNode(picker.value);
    search.oninput=fillPicker;
    groups.onchange=()=>{group=groups.value;category='';selected='';search.value='';draw();};
    categories.onchange=()=>{category=categories.value;selected='';search.value='';draw();};

    function reportList(nodes,edges) {
      listTitle.textContent='텍스트로 보기 · 항목 '+nodes.length+'개, 연결 '+edges.length+'개';
      listBody.replaceChildren();
      if(!list.open)return;
      const nodeList=add(listBody,'ul');
      for(const n of nodes)button(add(nodeList,'li'),nodeTitle(n)+' · '+origin(n),()=>selectNode(n.id));
      if(edges.length){
        add(listBody,'h3','연결 방향');
        const lines=add(listBody,'ul');
        for(const e of edges)add(lines,'li',titleFor(e.source)+' → '+titleFor(e.target)+(e.label?' · '+e.label:'')+' · '+origin(e));
      }
    }
    function buildElements(nodes,edges,overview) {
      if(!overview){
        return [
          ...nodes.map(n=>({data:{id:'n:'+n.id,ref:n.id,label:n.label},classes:n.origin==='plan'?'plan':''})),
          ...edges.map((e,i)=>({data:{id:'e:'+i,source:'n:'+e.source,target:'n:'+e.target},
            classes:e.origin==='plan'?'plan':''}))
        ];
      }
      const counts=new Map(), pairs=new Map();
      const aggregate=group ? n=>kindLabel(n.kind) : bucket;
      for(const n of nodes)counts.set(aggregate(n),(counts.get(aggregate(n))||0)+1);
      for(const e of edges){
        const a=aggregate(byId.get(e.source)),b=aggregate(byId.get(e.target));
        if(a!==b)pairs.set(JSON.stringify([a,b]),[a,b]);
      }
      return [
        ...[...counts].map(([name,count])=>({data:{id:'g:'+name,bucket:name,label:name+' ('+count+')'},classes:'bucket'})),
        ...[...pairs.values()].map(([a,b],i)=>({data:{id:'e:'+i,source:'g:'+a,target:'g:'+b}}))
      ];
    }
    function draw() {
      if(disposed)return;
      cy?.destroy();cy=null;
      const scoped=groupNodes(), types=categoriesOf(scoped);
      const subgroups=Boolean(group && scoped.length>overviewLimit() && types.length>1);
      if(!subgroups || !types.includes(category))category='';
      categories.parentElement.hidden=!subgroups;
      categories.replaceChildren(new Option('모든 종류',''));
      for(const type of types)categories.add(new Option(type,type));
      categories.value=category;
      const nodes=visibleNodes(),ids=new Set(nodes.map(n=>n.id));
      const edges=fullEdges().filter(e=>ids.has(e.source)&&ids.has(e.target));
      const overview=!group ? nodes.length>overviewLimit() : subgroups && !category;
      fillPicker();showDetails();
      reportList(nodes,edges);list.ontoggle=()=>reportList(nodes,edges);
      canvas.hidden=zoomTools.hidden=!nodes.length || typeof window.cytoscape!=='function';
      canvas.setAttribute('aria-label',overview?'그룹별 전체 개요. 범위를 선택해 세부 항목을 확인하세요.':'항목 간 방향 그래프. 항목 선택과 텍스트 목록에서도 확인할 수 있습니다.');
      if(canvas.hidden){if(nodes.length)list.open=true;return;}
      try{
        const elements=buildElements(nodes,edges,overview);
        cy=window.cytoscape({container:canvas,elements,style,minZoom:.015,maxZoom:4,
          layout:{name:nodes.length>45&&!overview?'grid':'breadthfirst',directed:true,avoidOverlap:true,
            padding:28,spacingFactor:1.05,fit:true,animate:false}});
        cy.on('tap','node',event=>{
          const data=event.target.data();
          if(data.bucket){
            if(group)category=data.bucket;
            else {group=data.bucket;groups.value=group;}
            selected='';search.value='';draw();return;
          }
          const id=data.ref;
          if(linkPicking){
            if(firstLink===null){firstLink=id;from.value=id;status.textContent='도착할 항목을 선택하세요.';}
            else if(id!==firstLink){to.value=id;stopLink();status.textContent='연결 이름을 입력하거나 연결 추가를 누르세요.';edgeLabel.focus();}
          }
          selectNode(id,false);
        });
        if(selected)cy.getElementById('n:'+selected).select();
      }catch{
        cy?.destroy();cy=null;
        canvas.hidden=zoomTools.hidden=true;list.open=true;reportList(nodes,edges);
      }
    }

    function currentPlan() {
      return {revision:graph.revision,nodes:fullNodes().filter(n=>n.origin==='plan').map(({id,label,kind})=>({id,label,kind})),
        edges:fullEdges().filter(e=>e.origin==='plan').map(({source,target,label})=>({source,target,label:label||''}))};
    }
    async function change(update,after) {
      if(disposed||saving)return;
      const plan=currentPlan();
      if(update(plan)===false)return;
      saving=true;editor.inert=true;editor.setAttribute('aria-busy','true');status.textContent='설계안을 저장하는 중…';
      try{
        const next=await save(plan);
        if(disposed)return;
        graph=next;
        if(after)after();
        refresh();status.textContent='설계안을 저장했습니다.';
      }catch(error){
        if(!disposed)status.textContent=error.message || '설계안을 저장하지 못했습니다.';
      }finally{
        if(!disposed){saving=false;editor.inert=false;editor.removeAttribute('aria-busy');}
      }
    }
    function stopLink(){
      linkPicking=false;firstLink=null;
      if(linkButton){linkButton.setAttribute('aria-pressed','false');linkButton.textContent='그래프에서 양 끝 선택';}
    }
    function planEditor() {
      stopLink();editor.replaceChildren();
      add(editor,'h3','아키텍처 설계안');
      const nodes=add(editor,'form',undefined,'pg-form');
      const target=field(nodes,'편집할 항목','select');target.add(new Option('새 항목',''));
      for(const n of fullNodes().filter(n=>n.origin==='plan'))target.add(new Option(n.label,n.id));
      const name=field(nodes,'항목 이름','input');name.required=true;name.maxLength=100;
      const type=field(nodes,'종류','select');
      for(const k of planKinds)type.add(new Option(kindLabel(k),k));
      const submit=add(nodes,'button','항목 추가');submit.type='submit';
      const del=button(nodes,'항목 삭제',()=>change(plan=>{
        const id=target.value;if(!id)return false;
        plan.nodes=plan.nodes.filter(n=>n.id!==id);
        plan.edges=plan.edges.filter(e=>e.source!==id && e.target!==id);
      }));
      del.hidden=true;
      target.onchange=()=>{
        const n=byId.get(target.value);name.value=n?.label||'';
        if(n && ![...type.options].some(o=>o.value===n.kind))type.add(new Option(kindLabel(n.kind),n.kind));
        type.value=n?.kind||'service';del.hidden=!n;submit.textContent=n?'항목 변경':'항목 추가';
      };
      nodes.onsubmit=e=>{
        e.preventDefault();
        if(!name.value.trim()){name.focus();return;}
        const id=target.value || 'plan-'+crypto.randomUUID().replaceAll('-','');
        change(plan=>{
          const item={id,kind:type.value,label:name.value.trim()};
          const index=plan.nodes.findIndex(n=>n.id===id);
          if(index<0)plan.nodes.push(item);else plan.nodes[index]=item;
        },()=>{selected=id;});
      };
      const links=add(editor,'form',undefined,'pg-form');
      const existing=field(links,'편집할 연결','select');
      existing.add(new Option('새 연결',''));
      const planEdges=fullEdges().filter(e=>e.origin==='plan');
      planEdges.forEach((edge,index)=>existing.add(new Option(titleFor(edge.source)+' → '+titleFor(edge.target)+(edge.label?' · '+edge.label:''),String(index))));
      from=field(links,'출발 항목','select');to=field(links,'도착 항목','select');
      for(const select of [from,to]){
        select.required=true;select.add(new Option('선택',''));
        for(const n of fullNodes())select.add(new Option(nodeTitle(n),n.id));
      }
      edgeLabel=field(links,'연결 이름','input');edgeLabel.maxLength=100;
      const saveEdge=add(links,'button','연결 추가');saveEdge.type='submit';
      const removeEdge=button(links,'연결 삭제',()=>change(plan=>{
        if(existing.value==='')return false;plan.edges.splice(Number(existing.value),1);
      }));
      removeEdge.hidden=true;
      linkButton=button(links,'그래프에서 양 끝 선택',()=>{
        if(linkPicking){stopLink();status.textContent='';return;}
        linkPicking=true;firstLink=null;linkButton.setAttribute('aria-pressed','true');
        linkButton.textContent='선택 취소';status.textContent='출발할 항목을 선택하세요.';
      });
      linkButton.hidden=!cy;linkButton.setAttribute('aria-pressed','false');
      existing.onchange=()=>{
        const e=existing.value===''?null:planEdges[Number(existing.value)];
        from.value=e?.source||'';to.value=e?.target||'';edgeLabel.value=e?.label||'';
        saveEdge.textContent=e?'연결 변경':'연결 추가';removeEdge.hidden=!e;
      };
      links.onsubmit=e=>{
        e.preventDefault();
        if(from.value===to.value){status.textContent='서로 다른 두 항목을 선택하세요.';return;}
        change(plan=>{
          const edge={source:from.value,target:to.value,label:edgeLabel.value.trim()};
          const index=existing.value===''?-1:Number(existing.value);
          if(plan.edges.some((e,i)=>i!==index && e.source===edge.source && e.target===edge.target && e.label===edge.label)){
            status.textContent='같은 설계 연결이 있습니다.';return false;
          }
          if(index<0)plan.edges.push(edge);else plan.edges[index]=edge;
        });
      };
    }
    function refresh() {
      byId=new Map(fullNodes().map(n=>[n.id,n]));
      groupNames=[...new Set(fullNodes().map(bucket))].sort((a,b)=>a.localeCompare(b));
      if(!groupNames.includes(group))group='';
      if(!byId.has(selected))selected='';
      summary.textContent=graph.summary||'';
      coverage.textContent='항목 '+fullNodes().length+'개 · 연결 '+fullEdges().length+'개'+(graph.partial?' · 일부 자료만 분석됨':'');
      groups.replaceChildren(new Option('전체 개요',''));
      groupNames.forEach(name=>groups.add(new Option(name,name)));groups.value=group;
      draw();if(editable)planEditor();
    }
    refresh();
    return {dispose};
  };
})();
