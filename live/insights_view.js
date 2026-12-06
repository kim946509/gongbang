/* PostgreSQL and source schema diagrams, and source import/route exploration. */
(() => {
  const svgNS = 'http://www.w3.org/2000/svg';
  let sequence = 0;
  function add(parent, tag, content) {
    const node = document.createElement(tag);
    if (content !== undefined) node.textContent = content;
    parent.append(node);
    return node;
  }
  function svg(parent, tag, attrs, text) {
    const node = document.createElementNS(svgNS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    parent.append(node);
    return node;
  }
  function button(parent, label, onClick) {
    const item = add(parent, 'button', label);
    item.type = 'button';
    item.onclick = onClick;
    return item;
  }

  function diagram(parent, selected, edges, title, change) {
    const incoming = [...new Set(edges.filter(e => e.target === selected).map(e => e.source))];
    const outgoing = [...new Set(edges.filter(e => e.source === selected).map(e => e.target))];
    if (!incoming.length && !outgoing.length) {
      add(parent, 'p', '소스에서 확인한 연결이 없습니다.');
      return;
    }
    const maxRows = 8;
    const height = 48 * Math.max(Math.min(maxRows, Math.max(incoming.length, outgoing.length)), 2) + 22;
    const middle = height / 2;
    const viewport = add(parent, 'div');
    viewport.style.cssText = 'overflow-x:auto;background:#f4f6f0;border:1px solid #d9dfd3;border-radius:10px;margin:12px 0';
    const graph = svg(viewport, 'svg', {viewBox: '0 0 800 ' + height, width: '100%', role: 'group', 'aria-label': title});
    graph.style.cssText = 'display:block;min-width:560px;max-height:460px;font:13px system-ui,sans-serif';
    svg(graph, 'title', {}, title);
    const id = 'insight-arrow-' + (++sequence);
    const marker = svg(svg(graph, 'defs', {}), 'marker', {
      id, viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 6, markerHeight: 6, orient: 'auto'
    });
    svg(marker, 'path', {d: 'M0 0 L10 5 L0 10 Z', fill: '#55735a'});
    const cards = [];
    function group(names, left) {
      const shown = names.slice(0, maxRows);
      shown.forEach((name, i) => {
        const y = (height - (shown.length - 1) * 48) / 2 + 48 * i;
        const x1 = left ? 228 : 502, x2 = left ? 297 : 571;
        const y1 = left ? y : middle, y2 = left ? middle : y;
        const d = 'M' + x1 + ' ' + y1 + ' C' + (x1 + 34) + ' ' + y1 + ' ' + (x2 - 34) + ' ' + y2 + ' ' + x2 + ' ' + y2;
        svg(graph, 'path', {d, fill: 'none', stroke: '#57795e', 'stroke-width': 1.7, 'marker-end': 'url(#' + id + ')'});
        cards.push({name, x: left ? 12 : 572, y, w: 216});
      });
    }
    group(incoming, true);
    group(outgoing, false);
    cards.push({name: selected, x: 298, y: middle, w: 204, current: true});
    for (const card of cards) {
      const g = svg(graph, 'g', card.current ? {} : {role: 'button', tabindex: '0', 'aria-label': card.name});
      svg(g, 'title', {}, card.name);
      svg(g, 'rect', {x: card.x, y: card.y - 17, width: card.w, height: 34, rx: 7,
        fill: card.current ? '#334c3c' : '#fff', stroke: card.current ? '#334c3c' : '#bdc9bb'});
      const short = card.name.split('/').pop();
      svg(g, 'text', {x: card.x + card.w / 2, y: card.y + 4, 'text-anchor': 'middle',
        fill: card.current ? '#fff' : '#26372a'}, short.length > 26 ? short.slice(0, 24) + '…' : short);
      if (!card.current) {
        g.style.cursor = 'pointer';
        g.onclick = () => change(card.name);
        g.onkeydown = event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            change(card.name);
          }
        };
      }
    }
    if (incoming.length > maxRows || outgoing.length > maxRows) add(parent, 'p', '그래프에는 방향별 첫 8개 연결을 표시합니다. 전체 연결은 아래 목록에서 확인하세요.');
  }

  function schemaOverview(parent, tables, relations, liveSchema, models = false) {
    const definitions = new Map(tables.map(table => [table.name, table]));
    const names = [...new Set([...definitions.keys(), ...relations.flatMap(edge => [edge.source, edge.target])])].sort();
    if (!names.length) {
      add(parent, 'p', liveSchema ? '표시할 사용자 테이블이 없습니다.' : '분석한 파일에서 SQL 테이블 또는 JPA 엔티티 선언을 찾지 못했습니다.');
      return;
    }

    const incident = new Map(names.map(name => [name, []]));
    const ids = new Map(names.map((name, index) => [name, 'n' + index]));
    const graphData = cytoscape({
      headless: true,
      elements: [
        ...names.map(name => ({data: {id: ids.get(name), name}})),
        ...relations.map((edge, i) => ({data: {id: 'e' + i, source: ids.get(edge.source), target: ids.get(edge.target)}}))
      ]
    });
    const ordered = [];
    for (const component of graphData.elements().components()) {
      const root = component.nodes().max(node => node.degree()).ele;
      component.bfs({roots: root, visit(node) { ordered.push(node.data('name')); }});
    }
    graphData.destroy();
    for (const edge of relations) {
      incident.get(edge.source).push(edge);
      if (edge.target !== edge.source) incident.get(edge.target).push(edge);
    }
    const displayName = name => definitions.get(name)?.label || name;
    const tools = add(parent, 'div');
    tools.className = 'erd-tools';
    const label = add(tools, 'label', models ? '모델' : '테이블');
    const picker = add(label, 'select');
    add(picker, 'option', '전체 보기').value = '';
    for (const name of names) add(picker, 'option', displayName(name)).value = name;
    const controls = add(tools, 'div');
    controls.className = 'erd-zoom';
    const smaller = button(controls, '−', () => resize(zoom / 1.6));
    smaller.setAttribute('aria-label', '관계도 축소');
    const larger = button(controls, '+', () => resize(zoom * 1.6));
    larger.setAttribute('aria-label', '관계도 확대');
    const fit = button(controls, '전체 맞춤', () => resize(1));
    const viewport = add(parent, 'div');
    viewport.className = 'erd-viewport';
    const detail = add(parent, 'div');
    detail.className = 'erd-detail';
    detail.id = 'schema-detail-' + (++sequence);
    picker.setAttribute('aria-controls', detail.id);

    const previewLimit = 6;
    const rowCount = Math.max(0, ...tables.map(t => Math.min(previewLimit + 1, t.columns?.length || 0)));
    const cardW = 264, cardH = 48 + rowCount * 20, dx = cardW + 48, dy = cardH + 52, margin = 24;
    const columns = Math.min(names.length, Math.max(1, Math.round(Math.sqrt(
      names.length * dy / dx * (viewport.clientWidth || 640) / (viewport.clientHeight || 320)))));
    const rows = Math.ceil(names.length / columns);
    const width = columns * dx - (dx - cardW) + margin * 2;
    const height = rows * dy - (dy - cardH) + margin * 2;
    const pos = new Map();
    ordered.forEach((name, i) => {
      const row = Math.floor(i / columns), col = row % 2 ? columns - 1 - i % columns : i % columns;
      pos.set(name, {x: margin + col * dx, y: margin + row * dy});
    });
    const frameW = Math.max(width, viewport.clientWidth), frameH = Math.max(height, viewport.clientHeight);
    const bounds = [(width - frameW) / 2, (height - frameH) / 2, frameW, frameH].join(' ');
    const graph = svg(viewport, 'svg', {viewBox: bounds, role: 'group',
      'aria-label': models ? '전체 데이터 모델 관계도' : '전체 테이블 관계도', preserveAspectRatio: 'xMidYMid meet'});
    const markerId = 'schema-arrow-' + (++sequence);
    const marker = svg(svg(graph, 'defs', {}), 'marker', {id: markerId, viewBox:'0 0 10 10',
      refX: 9, refY: 5, markerWidth: 6, markerHeight: 6, orient: 'auto'});
    svg(marker, 'path', {d:'M0 0L10 5L0 10Z', fill:'#58745c'});

    const multiplicities = {
      OneToOne:['one','one'], OneToMany:['one','many'],
      ManyToOne:['many','one'], ManyToMany:['many','many']
    };
    for (const [kind, path] of Object.entries({one:'M12 1V13', many:'M15 1L2 7L15 13M15 7H2'})) {
      const mark = svg(marker.parentNode, 'marker', {id:markerId+'-'+kind, viewBox:'0 0 16 14',
        refX:15, refY:7, markerWidth:16, markerHeight:14, markerUnits:'userSpaceOnUse', orient:'auto-start-reverse'});
      svg(mark,'path',{d:path,fill:'none',stroke:'#58745c','stroke-width':1.8});
    }

    // Reciprocal and parallel references share a corridor but use distinct ports.
    const bundles = new Map();
    for (const edge of relations) {
      const key = JSON.stringify([edge.source, edge.target].sort());
      if (!bundles.has(key)) bundles.set(key, []);
      bundles.get(key).push(edge);
    }
    const connections = [];
    for (const edges of bundles.values()) edges.forEach((edge, index) => {
      const a = pos.get(edge.source), b = pos.get(edge.target);
      const lane = edges.length === 1 ? 0 : 12 * index / (edges.length - 1) - 6;
      const fromX = a.x + cardW / 2 + lane, toX = b.x + cardW / 2 + lane;
      const fromY = a.y + cardH / 2 + lane, toY = b.y + cardH / 2 + lane;
      let path;
      if (a === b) {
        path = 'M'+(a.x+cardW)+' '+fromY+'h'+(14+lane)+'V'+(a.y-12-lane)+'H'+toX+'V'+b.y;
      } else if (a.y === b.y && Math.abs(a.x - b.x) === dx) {
        path = 'M'+(a.x<b.x?a.x+cardW:a.x)+' '+fromY+'H'+(a.x<b.x?b.x:b.x+cardW);
      } else if (a.y === b.y) {
        path = 'M'+fromX+' '+a.y+'V'+(a.y-14-lane)+'H'+toX+'V'+b.y;
      } else {
        const below = a.y < b.y;
        const start = below ? a.y+cardH : a.y;
        const gutter = start + (below ? 1 : -1) * (18+lane);
        const side = a.x < b.x ? b.x : b.x+cardW;
        const alley = side + (a.x < b.x ? -1 : 1) * (16+lane);
        path = 'M'+fromX+' '+start+'V'+gutter+'H'+alley+'V'+toY+'H'+side;
      }
      const line = svg(graph,'path',{d:path,class:'erd-edge','marker-end':'url(#'+markerId+')'});
      const association = edge.kinds?.find(kind => multiplicities[kind]);
      if (association) {
        const [source, target] = multiplicities[association];
        line.setAttribute('marker-start','url(#'+markerId+'-'+source+')');
        line.setAttribute('marker-end','url(#'+markerId+'-'+target+')');
      }
      svg(line, 'title', {}, edgeLabel(edge));
      connections.push({line,edge});
    });
    if (relations.some(edge => edge.kinds?.some(kind => multiplicities[kind]))) {
      add(viewport.parentNode, 'small', '관계선 끝의 막대는 하나, 세 갈래는 여럿을 뜻합니다.');
    }
    const nodes = new Map();
    const measure = document.createElement('canvas').getContext('2d');
    measure.font = '600 15px system-ui,sans-serif';
    for (const [name, p] of pos) {
      const node = svg(graph, 'g', {class:'erd-node', transform:'translate('+p.x+' '+p.y+')',
        role:'button', tabindex:0, 'aria-label':displayName(name), 'aria-controls':detail.id, 'aria-pressed':'false'});
      svg(node, 'title', {}, displayName(name));
      svg(node,'rect',{width:cardW,height:cardH,rx:8});
      function row(value, y, field = false) {
        const text = svg(node, 'text', {x:12, y}, value);
        if (field) text.setAttribute('class', 'erd-field');
        measure.font = field ? '13px system-ui,sans-serif' : '600 15px system-ui,sans-serif';
        let lo = 0, hi = value.length;
        if (measure.measureText(value).width > cardW - 24) {
          while (hi - lo > 1) {
            const mid = (hi + lo) >> 1;
            if (measure.measureText(value.slice(0, mid) + '…').width <= cardW - 24) lo = mid;
            else hi = mid;
          }
          text.textContent = value.slice(0, lo) + '…';
          svg(text, 'title', {}, value);
        }
      }
      row(displayName(name), 26);
      const fields = definitions.get(name)?.columns || [];
      if (fields.length) svg(node, 'line', {x1:0, y1:37, x2:cardW, y2:37, stroke:'#bdc9bb'});
      const keys = foreignKeys(name);
      const ranked = [...fields].sort((a,b) => Number(Boolean(b.primary || keys.has(b.name))) - Number(Boolean(a.primary || keys.has(a.name))));
      ranked.slice(0, previewLimit).forEach((col,i) => {
        const tags = [col.primary && 'PK', keys.has(col.name) && 'FK'].filter(Boolean);
        row([tags.join('·'), col.name + (col.optional ? '?' : ''), col.type].filter(Boolean).join('  '), 55 + i * 20, true);
      });
      if (fields.length > previewLimit) row('외 ' + (fields.length - previewLimit) + '개 필드', 55 + previewLimit * 20, true);
      node.onclick = () => select(name);
      node.onkeydown = e => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); select(name); }
      };
      nodes.set(name, node);
    }
    let zoom = 1;
    function resize(scale) {
      const max = Math.max(4, width / (viewport.clientWidth || 1), height / (viewport.clientHeight || 1)) * 1.5;
      const next = Math.max(1, Math.min(max, scale));
      const ratio = next / zoom;
      const left = (viewport.scrollLeft + viewport.clientWidth / 2) * ratio - viewport.clientWidth / 2;
      const top = (viewport.scrollTop + viewport.clientHeight / 2) * ratio - viewport.clientHeight / 2;
      zoom = next;
      graph.style.width = graph.style.height = (zoom * 100) + '%';
      viewport.scrollTo(left, top);
      smaller.disabled = fit.disabled = zoom === 1;
      larger.disabled = zoom === max;
    }
    resize(1);

    function foreignKeys(name) {
      return new Set(incident.get(name).filter(e => e.source === name && e.kinds?.includes('FK'))
        .flatMap(e => (e.column || '').split(',').map(c => c.trim())));
    }
    function edgeLabel(edge) {
      const from = displayName(edge.source) + (edge.column ? '.' + edge.column : '');
      const to = displayName(edge.target) + (edge.targetColumn ? '.' + edge.targetColumn : '');
      return from + ' → ' + to + (edge.kinds?.length ? ' (' + edge.kinds.join(', ') + ')' : '');
    }
    function select(name, focusDetail = false) {
      picker.value = name;
      for (const [id,node] of nodes) node.setAttribute('aria-pressed', String(id === name));
      for (const {line,edge} of connections) {
        line.classList.toggle('erd-muted', Boolean(name && edge.source !== name && edge.target !== name));
      }
      detail.replaceChildren();
      if (!name) return;
      const heading = add(detail, 'h3', displayName(name));
      heading.tabIndex = -1;
      if (focusDetail) heading.focus({preventScroll:true});
      const table = definitions.get(name), related = incident.get(name);
      if (table?.columns?.length) {
        const grid = add(detail,'table');
        grid.setAttribute('aria-label', displayName(name) + ' 열');
        const head = add(add(grid,'thead'),'tr');
        for (const title of ['열 이름','자료형','키 · 제약']) add(head,'th',title).scope = 'col';
        const body = add(grid,'tbody');
        const fk = foreignKeys(name);
        for (const col of table.columns) {
          const row = add(body,'tr');
          add(row,'td',col.name + (col.optional ? '?' : '')); add(row,'td',col.type);
          add(row,'td',[col.primary && 'PK', fk.has(col.name) && 'FK', col.nullable === false && 'NOT NULL'].filter(Boolean).join(' · '));
        }
      } else {
        add(detail,'p', table ? '제공된 열 정보가 없습니다.' : '참조 대상의 테이블 정의가 제공되지 않았습니다.');
      }
      for (const source of table?.sources || []) add(detail,'p',source.kind + ' · ' + source.path);
      if (related.length) {
        const links = add(detail,'details');
        links.open = related.length <= 8;
        add(links,'summary','전체 연결 ' + related.length + '개');
        const list = add(links,'ul');
        for (const edge of related) {
          button(add(list,'li'), edgeLabel(edge), () => select(edge.source === name ? edge.target : edge.source, true));
        }
      }
    }
    picker.onchange = () => select(picker.value);
  }

  function browserModels(parent, data) {
    const models = data.models || [];
    if (models.length) {
      add(parent,'h3','브라우저 데이터 모델');
      add(parent,'p','저장소를 사용하는 파일에서 찾은 타입입니다. 화살표는 필드가 참조하는 타입을 가리킵니다.');
      const id = (path, name) => JSON.stringify([path, name]);
      const counts = new Map();
      for (const m of models) counts.set(m.name, (counts.get(m.name) || 0) + 1);
      const tables = models.map(m => ({...m, name:id(m.path,m.name),
        label:counts.get(m.name) > 1 ? m.name + ' · ' + m.path : m.name,
        sources:[{kind:'TypeScript', path:m.path}]}));
      const known = new Set(tables.map(t => t.name));
      const edges = (data.modelRelations || []).map(e => ({...e, source:id(e.path,e.source), target:id(e.path,e.target)}))
        .filter(e => known.has(e.source) && known.has(e.target));
      schemaOverview(parent,tables,edges,false,true);
    }
    if (data.browserStorage?.length) {
      if (!models.length) add(parent,'p','브라우저 저장소 사용을 확인했지만 표시할 타입 선언을 찾지 못했습니다.');
      const details = add(parent,'details');
      add(details,'summary','브라우저 저장소 사용 위치');
      for (const store of data.browserStorage) add(details,'p',store.kind + ' · ' + store.path + ' · ' + store.operations.join(', '));
    }
  }

  window.renderInsights = function renderInsights(area, data, {liveSchema = false, mode = null} = {}) {
    area.replaceChildren();
    const tables = data.tables || [], relations = data.relations || [], imports = data.imports || [];
    const routes = data.routes || [];
    const counts = liveSchema ? '배포 PostgreSQL · 테이블 ' + tables.length + '개' : '소스 ' + data.scanned + ' / ' + data.total + '개 분석';
    const omissions = [data.partial && ('큰 SQL 파일 ' + data.partial + '개 앞부분 분석'),
      data.skipped && ('읽지 못한 파일 ' + data.skipped + '개'), data.truncated && '분석 한도 도달'].filter(Boolean);
    const summary = [counts];
    if (mode !== 'flow') {
      if (!liveSchema && (tables.length || relations.length || !data.models?.length)) summary.push('테이블 ' + tables.length + '개');
      if (liveSchema || tables.length || relations.length) summary.push('관계 ' + relations.length + '개');
      if (!liveSchema && data.models?.length) summary.push('데이터 모델 ' + data.models.length + '개');
    }
    add(area, 'p', [...summary, ...omissions].join(' · '));
    const bar = add(area, 'nav');
    bar.setAttribute('aria-label', liveSchema ? '데이터베이스 스키마 보기' : '소스 분석 보기');
    const erd = button(bar, '데이터 관계도', () => draw('erd'));
    const flow = button(bar, '소스 흐름 (' + (imports.length + routes.length) + ')', () => draw('flow'));
    flow.hidden=liveSchema;
    bar.hidden=Boolean(mode);
    const content = add(area, 'div');
    function draw(mode) {
      erd.setAttribute('aria-pressed', mode === 'erd');
      flow.setAttribute('aria-pressed', mode === 'flow');
      content.replaceChildren();
      const isErd = mode === 'erd';
      if (!isErd && data.pages?.length) {
        add(content,'h3','페이지와 이동 경로');
        const list=add(content,'ul');
        for(const page of data.pages){
          const row=add(list,'li');
          add(row,'code',page.path);add(row,'span',' · '+page.file);
          if(page.links.length)add(row,'span',' → '+page.links.join(', '));
        }
      }
      if (!isErd && routes.length) {
        add(content,'h3','HTTP 경로와 처리 함수');
        const grid=add(content,'table');
        const head=add(add(grid,'thead'),'tr');
        for(const name of ['메서드','경로','처리 함수','소스 파일'])add(head,'th',name).scope='col';
        const body=add(grid,'tbody');
        for(const route of routes){
          const row=add(body,'tr');
          for(const value of [route.method,route.path,route.handler,route.file])add(row,'td',value || '—');
        }
      }
      if (isErd) {
        if (tables.length || relations.length || liveSchema || !(data.models?.length || data.browserStorage?.length)) {
          schemaOverview(content, tables, relations, liveSchema);
        }
        if(!liveSchema)browserModels(content,data);
        return;
      }
      const edges = imports;
      const names = [...new Set(edges.flatMap(e => [e.source, e.target]))].sort();
      if (!names.length) {
        add(content, 'p', '분석한 파일에서 프로젝트 내부 파일로 연결되는 import를 찾지 못했습니다.');
        return;
      }
      const label = add(content, 'label', '소스 파일　');
      const picker = add(label, 'select');
      picker.style.maxWidth = '100%';
      names.forEach(name => { add(picker, 'option', name).value = name; });
      const detail = add(content, 'div');
      function select(name) {
        picker.value = name;
        detail.replaceChildren();
        const related = edges.filter(e => e.source === name || e.target === name);
        diagram(detail, name, related, '파일 간 import 방향', select);
        if (related.length) {
          const links = add(detail, 'details'); links.open = related.length <= 8;
          add(links, 'summary', '전체 연결 ' + related.length + '개');
          const list = add(links, 'ul');
          for (const edge of related) {
            const row = add(list, 'li');
            const dest = edge.source === name ? edge.target : edge.source;
            button(row, edge.source + ' → ' + edge.target, () => select(dest));
          }
        }
      }
      picker.onchange = () => select(picker.value);
      select(edges[0].source);
    }
    draw(mode || (liveSchema || tables.length || relations.length || data.models?.length || (!imports.length && !routes.length) ? 'erd' : 'flow'));
  };
})();
