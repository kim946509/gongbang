// The studio supplies api(path, body?) and owns navigation.
(() => {
  "use strict";
  const kinds = {skill: "스킬", plugin: "플러그인", mcp: "MCP 서버"};
  const roles = {dialogue: "개인 대화 에이전트", worker: "작업 에이전트"};
  const agentGroups = {system: "시스템 에이전트", project: "프로젝트 담당", ...roles};
  const engines = ["Hermes", "Claude Code", "OpenCode", "Codex CLI"];
  const providers = {OpenAI: "Codex CLI", Anthropic: "Claude Code"};
  const states = {active: "활성", disabled: "비활성", configured: "설정됨", installed: "설치됨",
    conflict: "설정 충돌", pending: "설치 기록 확인 필요", absent: "미설치", cached:"로컬 캐시", removed:"설치 삭제됨"};
  const operations = {install: "설치", enable: "활성화", disable: "비활성화", remove: "삭제", forget: "관리 기록 해제"};
  const titles = {tools: "AI 도구", agents: "에이전트", settings: "개인 설정"};
  const descriptions = {tools:"호스트별 MCP 서버, 스킬, 플러그인의 설치와 활성 상태를 관리하세요.",
    agents:"모든 에이전트는 공방 서버에서 실행됩니다.", settings:"표시 이름과 AI 제공자별 인증 방식을 관리하세요."};

  function node(tag, parent, text, className) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    parent.append(el);
    return el;
  }
  function button(parent, label, click) {
    const b = node("button", parent, label);
    b.type = "button";
    b.onclick = click;
    return b;
  }
  function field(parent, label, tag, value, choices) {
    const wrap = node("label", parent, label + " ");
    const input = node(tag, wrap);
    if (tag === "select") input.classList.add("select");
    input.setAttribute("aria-label", label);
    if (choices) {
      for (const [key, text] of Object.entries(choices)) input.add(new Option(text, key));
    }
    input.value = value ?? "";
    return input;
  }
  function textField(parent, label, val, max, required = false, multiline = false) {
    const input = field(parent, label, multiline ? "textarea" : "input", val);
    input.required = required;
    input.maxLength = max;
    if (multiline) input.rows = 5;
    return input;
  }
  function linkOrText(parent, value) {
    let url;
    try { url = new URL(value); } catch { /* Local paths and package names are text. */ }
    if (url && ["https:", "http:"].includes(url.protocol) && !url.username && !url.password) {
      const a = node("a", parent, value + " ↗");
      a.href = url.href;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
    } else {
      parent.textContent = value || "—";
    }
  }
  function card(parent, label, name, description) {
    const item = node("article", parent, undefined, "catalog-card");
    node("small", item, label);
    node("h3", item, name);
    if (description) node("p", item, description);
    return node("div", item, undefined, "catalog-actions");
  }

  window.renderCatalog = function renderCatalog(section, element) {
    if (!Object.hasOwn(titles, section)) return;
    const root = document.createElement("div");
    root.className = "live-catalog";
    element.replaceChildren(root);
    const title = node("div", root, undefined, "title");
    const heading = node("div",title);
    node("h1", heading, titles[section]);
    node("p", heading, descriptions[section]);
    const actions = node("div", title, undefined, "actions");
    const status = node("p", root);
    status.setAttribute("role", "status");
    const body = node("div", root);
    const path = "/api/catalog/" + section;
    let data, revision = 0;
    let kind = "", term = "", hostId = "", toolState = "", type = "system", limit = 36, refreshPlugins = false;
    const mounted = () => root.parentNode === element;

    async function refresh() {
      const version = ++revision;
      status.textContent = "불러오는 중…";
      try {
        const result = await api(path);
        if (!mounted() || version !== revision) return;
        data = result;
        body.replaceChildren();
        actions.replaceChildren();
        status.textContent = "";
        if (section === "tools") toolsPage();
        if (section === "agents") agentsPage();
        if (section === "settings") settingsPage();
      } catch (e) {
        if (!mounted() || version !== revision) return;
        status.textContent = e.message || "목록을 불러올 수 없습니다.";
        button(status, "다시 시도", refresh);
      }
    }
    // Keep form errors and values visible when a host or validation check fails.
    function dialog(title, build, saveLabel) {
      const d = node("dialog", root);
      d.setAttribute("aria-label", title);
      const form = node("form", d);
      node("h2", form, title);
      const submit = build(form);
      const error = node("p", form);
      error.setAttribute("role", "alert");
      const bar = node("div", form, undefined, "actions");
      const cancel = button(bar, submit ? "취소" : "닫기", () => d.close());
      let busy = false;
      if (submit) {
        const save = node("button", bar, saveLabel || "저장", "primary");
        save.type = "submit";
        form.onsubmit = async event => {
          event.preventDefault();
          if (busy) return;
          busy = save.disabled = cancel.disabled = true;
          error.textContent = "처리 중…";
          try {
            await submit();
            d.close();
            if (mounted()) await refresh();
          } catch (e) {
            error.textContent = e.message || "요청을 완료할 수 없습니다.";
          } finally {
            busy = save.disabled = cancel.disabled = false;
          }
        };
      } else form.onsubmit = e => e.preventDefault();
      d.oncancel = e => { if (busy) e.preventDefault(); };
      d.onclose = () => d.remove();
      d.showModal();
    }
    function details(title, fields, source, permissions) {
      dialog(title, form => {
        let parent = form;
        if (permissions) {
          permissions(form);
          parent = node("details", form, undefined, "agent-role-details");
          node("summary", parent, "역할 및 실행기");
        }
        const list = node("dl", parent, undefined, "catalog-details");
        for (const [key, value] of Object.entries(fields)) {
          node("dt", list, key);
          node("dd", list, value || "—");
        }
        if (source !== undefined || !permissions) {
          node("dt", list, "출처");
          linkOrText(node("dd", list), source);
        }
      });
    }
    function confirmAction(title, message, label, submit) {
      dialog(title, form => {
        node("p", form, message);
        return submit;
      }, label);
    }

    function toolForm(tool, installNow = false) {
      dialog(installNow ? "도구 설치" : tool ? "도구 수정" : "도구 등록", form => {
        let definition = tool?.id;
        let matches = [], sequence = 0;
        const name = textField(form, "이름", tool?.name, 120, true);
        const category = field(form, "종류", "select", tool?.kind || (installNow ? "plugin" : "skill"), kinds);
        const source = textField(form, "출처 URL, 패키지명 또는 경로", tool?.source, 1200);
        const plugin = textField(form, "플러그인 ID", tool?.kind === "plugin" ? tool.registration : "", 161);
        plugin.placeholder = "plugin@marketplace";
        const endpoint = textField(form, "MCP HTTPS 주소", tool?.kind === "mcp" ? tool.registration : "", 1200);
        endpoint.type = "url";
        endpoint.placeholder = "https://example.org/mcp";
        const desc = textField(form, "설명", tool?.description, 600);
        const md = textField(form, "스킬 지침 (Markdown)", tool?.content, 12000, false, true);
        const help = node("p", form);
        const store = node("div", form);
        const term = field(store, "마켓플레이스 검색", "input");
        term.type="search";term.placeholder="플러그인 이름 또는 마켓플레이스";
        const list = field(store, "설치할 플러그인", "select");
        const result = node("p", store);
        result.setAttribute("role","status");
        async function search() {
          const version=++sequence;
          list.replaceChildren();matches=[];result.textContent="Codex 마켓플레이스 조회 중…";
          try {
            const found=await api(path+"/marketplace",{mode:"available",query:term.value});
            if(version!==sequence||!form.isConnected)return;
            matches=found.items;
            list.add(new Option("설치할 플러그인을 선택하세요",""));
            for(const item of matches) list.add(new Option(item.selector,item.selector));
            result.textContent=found.count>matches.length ? found.count+"개 중 "+matches.length+"개 표시 · 검색어로 좁혀주세요." :
              matches.length ? matches.length+"개 사용 가능" : "설치 가능한 검색 결과가 없습니다.";
          } catch(e){if(version===sequence)result.textContent=e.message;}
        }
        button(store,"검색",search);
        term.oninput=()=>{++sequence;matches=[];list.replaceChildren();result.textContent="검색을 눌러 결과를 확인하세요.";};
        term.onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing){e.preventDefault();search();}};
        function update() {
          const browse=installNow && category.value==="plugin";
          store.hidden=!browse;
          name.disabled=name.parentElement.hidden=browse;
          source.parentElement.hidden=desc.parentElement.hidden=browse;
          list.required=browse;list.disabled=!browse;
          if(browse&&!matches.length)search();
          md.parentElement.hidden = category.value !== "skill";
          plugin.disabled = plugin.parentElement.hidden = category.value !== "plugin" || browse;
          endpoint.disabled = endpoint.parentElement.hidden = category.value !== "mcp";
          if (tool?.placements?.includes("mac")) {
            category.disabled = true;
            plugin.readOnly = endpoint.readOnly = true;
          }
          endpoint.required=installNow && category.value==="mcp";
          desc.required = md.required = category.value === "skill";
          help.textContent = md.required ? "입력한 지침을 선택한 호스트의 Codex 스킬로 설치합니다." :
            browse ? "선택한 플러그인을 Mac Codex에 설치합니다." : category.value === "plugin" ? "Mac Codex에 설정된 마켓플레이스의 ID를 입력하면 설치할 수 있습니다." :
            "서버 주소를 입력하면 Mac Codex에 등록할 수 있습니다. 인증 정보와 쿼리는 제외하세요.";
        }
        category.onchange = update;
        update();
        return async () => {
          if(installNow && category.value==="plugin"){
            const selected=matches.find(item=>item.selector===list.value);
            if(!selected)throw Error("설치할 플러그인을 선택하세요.");
            await nativeAction(selected);
            return;
          }
          const saved=await api(definition ? path+"/"+definition : path,{name:name.value,source:source.value,
            description:desc.value,content:md.value,kind:category.value,
            registration:category.value==="plugin"?plugin.value:category.value==="mcp"?endpoint.value:""});
          definition=saved.id;
          if(installNow)await api(path+"/"+definition+"/mac",{action:"install"});
        };
      },installNow?"설치":"저장");
    }
    function nativeAction(tool) {
      return api(path+"/native",{target:tool.target,revision:tool.revision,action:tool.operation});
    }
    function hostState(tool, h) {
      return h.managed[tool.id]?.state || (tool.placements.includes(h.id) ? "pending" : "absent");
    }
    function manage(tool, h, action) {
      const label = operations[action];
      confirmAction(tool.name + " " + label, action === "forget" ? "공방의 관리 기록을 해제합니다. Mac의 현재 등록과 파일은 유지됩니다." :
        h.name + " · Codex CLI · " + (tool.registration || tool.name), label,
        () => api(path + "/" + tool.id + "/" + h.id, {action}));
    }
    function toolCard(list, tool, h) {
      const isDefinition = !tool.engine;
      const bar = card(list, kinds[tool.kind] + " · " + (isDefinition ? "공방 카탈로그" : h.name + " · " + tool.engine),
        tool.name, tool.description);
      if (!isDefinition) {
        node("span", bar, states[tool.state], "catalog-state");
        button(bar, "상세", () => details(tool.name, {
          "종류": kinds[tool.kind], "호스트": h.name, "실행기": tool.engine, "상태": states[tool.state],
          "발견 위치": tool.path, ...(tool.version ? {"버전": tool.version} : {}), "설명": tool.description,
        }, tool.source || tool.path));
        if(tool.operation){
          const remove=tool.operation==="remove";
          const label=remove?"삭제":"설치";
          const explanation=tool.kind==="skill" ? remove?"스킬을 실행기에서 제거합니다. 공방에서 다시 설치하면 원래 파일과 함께 복원됩니다.":"보관한 스킬을 원래 실행기 경로에 복원합니다." :
            tool.kind==="mcp"?"Codex의 사용자 MCP 등록을 삭제합니다. 다시 연결하려면 서버 설정이 필요합니다." :
            (tool.selector+" · Codex에서 "+(remove?"플러그인과 로컬 캐시를 삭제합니다.":"플러그인을 설치합니다."));
          button(bar,label,()=>confirmAction(tool.name+" "+label,explanation,label,()=>nativeAction(tool)));
        }else if(tool.managedBy || tool.path.includes("/.system/")){
          node("small",bar,tool.managedBy || "Codex 기본 제공");
        }else if(tool.kind!=="plugin"){
          node("small",bar,"실행기에서 관리");
        }
        return;
      }
      const places = data.hosts.filter(item => hostState(tool, item) !== "absent");
      const previousMini = tool.placements.includes("mini");
      const locations = places.map(item => item.name + " · " +
        (item.online ? states[hostState(tool, item)] : "연결 확인 필요") +
        (item.managed[tool.id]?.updateAvailable ? " · 재설치 시 수정본 적용" : "")).join(", ");
      node("span", bar, locations || (tool.kind === "skill" || tool.registration ? "미설치" : "목록 전용"), "catalog-state");
      button(bar, "상세", () => details(tool.name, {
        "종류": kinds[tool.kind], "설명": tool.description, "설치 위치": locations || "없음",
        ...(previousMini ? {"이전 설치 기록": "미니 PC · 현재 상태 미조회"} : {}),
        ...(tool.kind === "skill" ? {"실행기": "Codex CLI", "스킬 지침": tool.content} : {}),
        ...(tool.registration ? {"Codex 등록 대상": tool.registration} : {}),
      }, tool.source));
      button(bar, "수정", () => toolForm(tool));
      if (!places.length) {
        button(bar, "목록 삭제", () => confirmAction(tool.name + " 삭제", previousMini ?
          "카탈로그 정의와 이전 미니 PC 설치 기록을 삭제합니다. 미니 PC의 파일은 그대로 유지됩니다." : "공방 카탈로그에서 이 정의를 삭제할까요?",
          "삭제", () => api(path + "/" + tool.id + "/delete", {})));
      }
      if (tool.kind !== "skill" && !tool.registration) return;
      for (const target of data.hosts.filter(item => item.online && (!h || item.id === h.id))) {
        const state = hostState(tool, target);
        const ops = {active: ["disable", "remove"], disabled: ["enable", "remove"],
          absent: ["install"], pending: ["install", "remove"], conflict: tool.kind === "skill" ? [] : ["forget"]}[state] || [];
        for (const op of ops) button(bar, operations[op], () => manage(tool, target, op));
      }
    }
    function toolsPage() {
      button(actions, "도구 설치", () => toolForm(null,true)).className="primary";
      button(actions, "도구 등록", () => toolForm(null));
      button(actions, "새로고침", () => { refreshPlugins=true; return refresh(); });
      const filters = node("div", body, undefined, "toolbar");
      const hosts = field(filters, "설치 위치", "select", hostId,
        {"":"전체 호스트",...Object.fromEntries(data.hosts.map(h=>[h.id,h.name]))});
      const search = field(filters, "도구 검색", "input", term);
      search.type = "search";
      search.placeholder = "이름 또는 출처 검색";
      const stateFilter = field(filters, "설치 상태", "select", toolState, {"":"전체 상태",installed:"설치됨",available:"설치 가능"});
      const kindsRow = node("div", body, undefined, "filters tool-kinds");
      const kindButtons = Object.entries({"":"전체", ...kinds}).map(([key,label]) => {
        const b = button(kindsRow,label,()=>{kind=key;limit=36;show()});
        return [key,b];
      });
      const notice = node("div", body);
      const results = node("section", body, undefined, "panel tool-results");
      const count = node("h3", results);
      const list = node("div", results, undefined, "catalog-grid");
      const more = button(results, "더 보기", () => { limit += 36; show(); });
      let installed;
      const pluginsNote=node("p",body);
      pluginsNote.setAttribute("role","status");
      async function loadInstalled(){
        pluginsNote.textContent="플러그인 설치 상태 확인 중…";
        try{
          const force=refreshPlugins;refreshPlugins=false;
          installed=(await api(path+"/marketplace",{mode:"installed",query:"",refresh:force})).items;
          pluginsNote.textContent="";
        }catch(e){pluginsNote.textContent="플러그인 상태 조회 실패 · "+e.message;
          button(pluginsNote,"다시 조회",loadInstalled);}
        if(filters.isConnected)show();
      }
      function show() {
        for(const [key,b] of kindButtons){
          b.classList.toggle("selected",kind===key);b.setAttribute("aria-pressed",String(kind===key));
        }
        notice.replaceChildren();
        const visible = data.hosts;
        for (const h of visible) {
          if (!h.online) node("p", notice, h.name + " · " + h.error);
          if (h.warnings.length) node("p", notice, h.name + " · 읽지 못한 설정: " + h.warnings.join(", "));
        }
        let rows = data.tools.map(tool => [tool, visible[0]]);
        for (const h of visible) {
          const bySelector=new Map((installed || []).map(item=>[item.selector,item]));
          for(const item of h.items){
            const actual=item.selector && bySelector.get(item.selector);
            if(actual)bySelector.delete(item.selector);
            rows.push([actual?{...item,...actual,path:item.path,description:item.description}:item,h]);
          }
          for(const item of bySelector.values())rows.push([item,h]);
        }
        const query = term.trim().toLocaleLowerCase();
        rows = rows.filter(([t,h]) => {
          const state=t.engine?t.state:hostState(t,h);
          const present=["active","disabled","installed","configured"].includes(state);
          const available=t.operation==="install" || (!t.engine && state==="absent" && (t.kind==="skill"||t.registration));
          return (!hostId || (h.id===hostId && (t.engine || state!=="absent"))) &&
            (!kind||kind===t.kind) && (!toolState||(toolState==="installed"?present:available)) &&
            [t.name,t.selector,t.description,t.source,t.path].join(" ").toLocaleLowerCase().includes(query);
        });
        count.textContent = hosts.selectedOptions[0].textContent + " · 도구 " + rows.length + "개";
        list.replaceChildren();
        for (const [tool, h] of rows.slice(0, limit)) toolCard(list, tool, h);
        if (!rows.length) node("p", list, "조건에 맞는 도구가 없습니다.");
        more.hidden = rows.length <= limit;
      }
      function filter() {
        hostId = hosts.value;
        toolState = stateFilter.value;
        term = search.value;
        limit = 36;
        show();
      }
      hosts.onchange = stateFilter.onchange = search.oninput = filter;
      show();loadInstalled();
    }
    function agentPermissions(form, agent, screens) {
      form.closest("dialog").classList.add("agent-detail-dialog");
      const scope = agent.kind === "manager" ? "공방 대표가 담당자에게 업무를 위임하는 권한입니다." :
        agent.kind === "project" ? agent.title + " 프로젝트에 등록된 업무 권한입니다." :
        agent.kind === "personal" ? "개인 작업실 기본 담당" : agent.system ? "고정 담당 화면 · " + screens.join(", ") : roles[agent.type];
      node("p", form, scope);
      node("h3", form, "업무 권한");
      const rows = node("div", form, undefined, "agent-permissions");
      const notice = node("p", form, undefined, "agent-permission-status");
      notice.setAttribute("role", "status");
      const retry = button(form, "권한 다시 불러오기", () => request());
      retry.hidden = true;
      const endpoint = path + "/" + encodeURIComponent(agent.id) + "/permissions";
      const visible = () => form.isConnected && form.closest("dialog")?.open;
      let state, busy = false;

      function show(result) {
        if (!Array.isArray(result?.permissions) || !Number.isSafeInteger(result.revision) || result.revision < 0 ||
            result.permissions.some(p => !p || typeof p.id !== "string" || typeof p.label !== "string" || typeof p.enabled !== "boolean")) {
          throw Error("권한 목록을 확인할 수 없습니다.");
        }
        state = result;
        rows.replaceChildren();
        if (!state.permissions.length) node("p", rows, "이 역할에 등록된 실행 권한이 없습니다.");
        for (const item of state.permissions) {
          const line = node("div", rows, undefined, "agent-permission-row");
          const info = node("div", line);
          const title = node("strong", info, item.label);
          const desc = node("p", info, item.description || "");
          // A readable label and description survive keyboard and screen-reader navigation.
          const stem = "agent-permission-" + agent.id + "-" + item.id;
          title.id = stem + "-name";
          desc.id = stem + "-help";
          if (item.editable === false) {
            node("span", line, item.enabled ? "허용 · 고정" : "제한 · 고정");
          } else {
            const toggle = button(line, item.enabled ? "허용" : "제한", () => request(item));
            toggle.className = "agent-permission-switch";
            toggle.setAttribute("role", "switch");
            toggle.setAttribute("aria-checked", String(item.enabled));
            toggle.setAttribute("aria-labelledby", title.id);
            toggle.setAttribute("aria-describedby", desc.id);
            toggle.dataset.permission = item.id;
          }
        }
      }

      async function request(item) {
        if (busy) return;
        busy = true;
        retry.hidden = true;
        rows.setAttribute("aria-busy", "true");
        for (const toggle of rows.querySelectorAll("button")) toggle.disabled = true;
        notice.textContent = item ? item.label + " 권한을 변경하는 중…" : "권한을 불러오는 중…";
        try {
          const result = await api(endpoint, item ? {id:item.id, enabled:!item.enabled, revision:state.revision} : undefined);
          if (!visible()) return;
          show(result);
          if (item) {
            const saved = state.permissions.find(p => p.id === item.id);
            if (!saved || saved.enabled === item.enabled) throw Error("변경된 권한을 확인할 수 없습니다.");
            notice.textContent = item.label + " 권한을 " + (saved.enabled ? "허용했습니다." : "제한했습니다.");
            const toggle = [...rows.querySelectorAll("button")].find(b => b.dataset.permission === item.id);
            if (!form.contains(document.activeElement)) toggle?.focus({preventScroll:true});
          } else {
            notice.textContent = "";
          }
        } catch (e) {
          if (!visible()) return;
          // A lost response may follow a committed write. Read the server again
          // before offering further mutations, and never replay the old write.
          rows.replaceChildren();
          notice.textContent = e.message || "현재 권한을 확인할 수 없습니다.";
          retry.hidden = false;
          if (!form.contains(document.activeElement)) retry.focus({preventScroll:true});
        } finally {
          busy = false;
          rows.removeAttribute("aria-busy");
        }
      }
      request();
    }
    function agentForm(agent) {
      dialog(agent ? "에이전트 설정" : "에이전트 추가", form => {
        const role = field(form, "유형", "select", agent?.type || (Object.hasOwn(roles, type) ? type : "dialogue"), roles);
        const name = textField(form, "이름", agent?.name, 120, true);
        const engine = field(form, "실행기", "select", agent?.engine || "Hermes",
          Object.fromEntries(engines.map(x => [x, [x, data.engines[x]].filter(Boolean).join(" · ")])));
        const credential = field(form, "인증 설정", "select");
        const profile = textField(form, "Hermes 프로필", agent?.runnerProfile, 80);
        const duty = textField(form, "역할 지침", agent?.duty, 6000, true, true);
        const source = textField(form, "출처 URL", agent?.source, 1200);
        source.type = "url";
        function credentials(preferred) {
          credential.replaceChildren(new Option("실행기 자체 설정", ""));
          for (const [provider, auth] of Object.entries(data.providers)) {
            if (providers[provider] === engine.value ||
                (["Hermes", "OpenCode"].includes(engine.value) && auth.method === "env")) {
              credential.add(new Option(provider, provider));
            }
          }
          if ([...credential.options].some(o => o.value === preferred)) credential.value = preferred;
          profile.parentElement.hidden = engine.value !== "Hermes";
        }
        credentials(agent?.credential);
        engine.onchange = () => credentials(credential.value);
        return async () => {
          await api(agent ? path + "/" + agent.id : path, {type: role.value, name: name.value, engine: engine.value,
            credential: credential.value, runnerProfile: profile.value, duty: duty.value,
            source: source.value});
          type = role.value;
        };
      });
    }
    function agentsPage() {
      button(actions, "에이전트 추가", () => agentForm(null)).className="primary";
      const filters = node("div", body, undefined, "filters registry-filters");
      const tabs = Object.entries(agentGroups).map(([value,label])=>[value,button(filters,label,()=>{type=value;show()})]);
      const explanation = node("p",body);
      const list = node("div", body, undefined, "catalog-grid agent-list");
      const operational = document.createElement("div");
      operational.className = "catalog-operational";
      let roster, rosterError = "";
      function agentCard(parent, agent) {
        const screens = data.screens.filter(s => data.bindings[s] === agent.id);
        const assigned = ["manager","project","personal"].includes(agent.kind);
        const group = agent.kind === "manager" ? "대표" : agentGroups[type];
        const bar = card(parent, group + " · " + agent.engine, agent.name, agent.duty);
        bar.parentElement.dataset.agentId = agent.id;
        if (agent.chatProblem) node("small", bar, agent.chatProblem);
        if (screens.length) node("small", bar, screens.join(" · "));
        const fields = {"역할 지침":agent.duty, "실행기":agent.engine};
        if (agent.kind === "project") {
          fields["담당 프로젝트"] = (agent.host === "mac" ? "Mac" : "미니 PC") + " / " + agent.project;
          node("small", bar, fields["담당 프로젝트"]);
        } else if (!assigned) {
          fields["인증 설정"] = agent.credential || "실행기 자체 설정";
          if (agent.engine === "Hermes") fields["Hermes 프로필"] = agent.runnerProfile;
        }
        button(bar, "상세 · 권한", () => details(agent.name, fields, agent.source,
          form => agentPermissions(form, agent, screens)));
        if (!agent.system && !assigned) {
          button(bar, "설정", () => agentForm(agent));
          button(bar, "삭제", () => confirmAction(agent.name + " 삭제",
            "공방에서 이 에이전트 정의를 삭제할까요?", "삭제", () => api(path + "/" + agent.id + "/delete", {})));
        }
      }
      function showOperational() {
        operational.replaceChildren();
        if (!["system","project","dialogue"].includes(type)) return;
        if (!roster) {
          const message = node("div", operational);
          node("p", message, rosterError || (type === "project" ? "프로젝트 담당자를 불러오는 중…" : "담당자를 불러오는 중…"))
            .setAttribute("role","status");
          if (rosterError) button(message, "담당자 목록 다시 불러오기", loadOperational);
          return;
        }
        const kind = type === "system" ? "manager" : type === "dialogue" ? "personal" : "project";
        for (const agent of roster.filter(a => a.kind === kind)) agentCard(operational, agent);
        if (kind === "project" && !operational.children.length) node("p", operational, "등록된 프로젝트 담당자가 없습니다.");
      }
      async function loadOperational() {
        rosterError = "";
        showOperational();
        try {
          const result = await api("/api/catalog/operational-agents");
          if (!Array.isArray(result?.agents)) throw Error("담당자 목록을 확인할 수 없습니다.");
          roster = [...result.agents,...(result.personal || [])];
        } catch (e) {
          rosterError = e.message || "담당자 목록을 불러올 수 없습니다.";
        }
        if (list.isConnected) showOperational();
      }
      function show() {
        for (const [value,b] of tabs) { b.classList.toggle("selected",type===value); b.setAttribute("aria-pressed",String(type===value)); }
        explanation.textContent={system:"공방 대표와 각 화면의 고정 담당자입니다.",project:"프로젝트를 선택해 상담과 개발 등 해당 담당자에게 등록된 업무 권한을 확인하세요.",
          dialogue:"개인 작업실에서 대화 담당으로 선택할 수 있습니다.",worker:"등록한 역할 지침과 실행기 설정을 확인할 수 있습니다."}[type];
        list.replaceChildren();
        if (["system","project","dialogue"].includes(type)) {
          list.append(operational);
          showOperational();
        }
        for (const agent of data.agents.filter(a => (a.system ? "system" : a.type) === type)) agentCard(list, agent);
        if (!list.children.length) node("p", list, "등록된 에이전트가 없습니다.");
      }
      let refreshVersion=0;
      async function refreshAgents() {
        const ticket=++refreshVersion;
        try {
          const result=await api(path);
          if (!list.isConnected || ticket!==refreshVersion) return;
          status.replaceChildren();
          const rows=source=>source.agents.filter(agent=>(agent.system ? "system" : agent.type)===type);
          const changed=JSON.stringify(rows(data))!==JSON.stringify(rows(result));
          data=result;
          if (!changed) return;
          const focused=document.activeElement;
          const focusedId=list.contains(focused) && focused.closest("[data-agent-id]")?.dataset.agentId;
          show();
          if (focusedId) {
            const sameCard=[...list.querySelectorAll("[data-agent-id]")].find(card=>card.dataset.agentId===focusedId);
            const target=sameCard && [...sameCard.querySelectorAll("button")].find(b=>b.textContent===focused.textContent);
            (target || tabs.find(([value])=>value===type)[1]).focus({preventScroll:true});
          }
        } catch (error) {
          if (!list.isConnected || ticket!==refreshVersion) return;
          status.textContent=error.message || "에이전트 목록을 갱신할 수 없습니다.";
          button(status, "다시 불러오기", refreshAgents);
        }
      }
      list.addEventListener("studio:agents-changed",refreshAgents);
      show();
      loadOperational();
    }
    function settingsPage() {
      showAccountName(data.name);
      const account = node("div", body, undefined, "account-page");
      const panel = node("form", account, undefined, "panel");
      panel.id="account-profile";
      node("h2", panel, "프로필");
      const displayName=textField(panel,"표시 이름",data.name,32,true);
      const save=node("button",panel,"저장");save.type="submit";
      const feedback=node("small",panel);feedback.setAttribute("role","status");
      panel.onsubmit=async event=>{
        event.preventDefault();if(save.disabled)return;
        save.disabled=true;
        try{const result=await api(path,{name:displayName.value});showAccountName(result.name);feedback.textContent="저장됨";}
        catch(e){feedback.textContent=e.message;}
        finally{save.disabled=false;}
      };
      const heading=node("div",account,undefined,"section-title");
      node("h2", heading, "AI 계정 및 API 자격 증명");
      node("small",heading,"인증 위치 · 공방 서버");
      const list = node("div", account, undefined, "catalog-grid");
      for (const [provider, engine] of Object.entries(providers)) {
        const config = data.providers[provider];
        let status = "미설정";
        if (config?.method === "env") status = config.ref + (config.present ? " · 서버에 설정됨 · 인증 미확인" : " · 서버에 없음");
        if (config?.method === "cli") status = data.engines[engine] || "서버 CLI 로그인 · 인증 미확인";
        const bar = card(list, engine, provider, status);
        button(bar, config ? "수정" : "인증 방식 설정", () => dialog(provider + " 인증 설정", form => {
          const method = field(form, "인증 방식", "select", config?.method || "cli",
            {cli: "서버 CLI 로그인", env: "서버 환경 변수"});
          const ref = textField(form, "환경 변수 이름", config?.ref || (provider === "OpenAI" ? "OPENAI_API_KEY" : "ANTHROPIC_API_KEY"), 80);
          ref.pattern = "[A-Z_][A-Z0-9_]*";
          function change() {
            ref.disabled = ref.parentElement.hidden = method.value !== "env";
            ref.required = !ref.disabled;
          }
          method.onchange = change;
          change();
          return () => api(path, {provider, method: method.value, ref: ref.disabled ? "" : ref.value});
        }));
        if (config) button(bar, "설정 해제", () => confirmAction(provider + " 설정 해제",
          "이 인증 설정을 사용한 에이전트는 실행기 자체 설정을 사용합니다.", "해제",
          () => api(path, {provider, method: "clear"})));
      }
    }
    return refresh();
  };
})();
