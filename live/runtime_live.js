// Loaded by studio.html. api(path) reads state and api(path, body) runs an action.
window.renderRuntime = function renderRuntime(host, project, element, view="both") {
  const hostId = typeof host === "string" ? host : host?.id;
  const slug = typeof project === "string" ? project : project?.name;
  if (!["mac", "mini"].includes(hostId) || !slug) {
    element.textContent = "런타임을 열 프로젝트를 선택하세요.";
    return;
  }
  const path = "/api/runtime/" + hostId + "/" + encodeURIComponent(slug);
  const panel = document.createElement("section");
  panel.innerHTML = `
    <h2>실행 · 배포</h2>
    <div class="actions">
      <button type="button" data-action="test">테스트 실행</button>
      <button type="button" data-action="deploy">현재 소스 배포</button>
      <button type="button" data-action="stop" disabled>배포 중지</button>
      <button type="button" data-action="refresh">새로고침</button>
    </div>
    <p role="status" aria-live="polite"></p>
    <details><summary>실행 환경</summary>
      <p>Node.js 22는 server.js 또는 npm start, Python 3.12는 app.py 또는 정적 index.html을 실행합니다. 앱은 컨테이너 안에서 PORT 환경 변수(8000)로 연결을 받습니다. 외부 네트워크는 차단되며 여기서 GET / 응답을 확인할 수 있습니다.</p>
      <p>테스트는 npm test, Node.js 테스트 파일 또는 Python unittest를 실행합니다. 소스는 최대 16 MiB이며 숨김 파일, 링크, node_modules, venv는 제외됩니다. 패키지는 자동 설치되지 않습니다.</p>
    </details>
    <h3>배포 상태</h3><p data-service></p><button type="button" data-action="probe" disabled>GET / 응답 확인</button><pre data-response></pre>
    <h3>모니터링</h3><p data-metrics></p>
    <h3>서비스 로그</h3><pre data-logs></pre>
    <h3>최근 테스트</h3><p data-test></p><pre data-output></pre>`;
  element.replaceChildren(panel);
  const find = selector => panel.querySelector(selector);
  if(view==="tests"||view==="deploy"){
    find("h2").textContent=view==="tests"?"최근 테스트 결과":"서비스 배포";
    const testOnly=view==="tests";
    find('[data-action="test"]').hidden=!testOnly;
    for(const key of ["deploy","stop","probe"])find('[data-action="'+key+'"]').hidden=testOnly;
    for(const key of ["service","metrics","logs","test","output","response"]){
      const node=find("[data-"+key+"]");
      node.hidden=(key==="test"||key==="output")?!testOnly:testOnly;
      if(node.previousElementSibling?.matches("h3"))node.previousElementSibling.hidden=node.hidden||key==="test";
    }
  }
  const status = find('[role="status"]');
  const buttons = [...panel.querySelectorAll("[data-action]")];
  let deployed = false;
  let running = false;
  let busy = false;

  function date(value) {
    return new Date(value).toLocaleString("ko-KR");
  }

  function display({service, test}) {
    deployed = Boolean(service);
    running = service?.state === "running";
    const names = {running: "실행 중", exited: "종료됨", created: "생성됨", restarting: "다시 시작 중", dead: "종료됨"};
    find("[data-service]").textContent = service
      ? [names[service.state] || service.state, service.kind, date(service.created),
         service.snapshot?.slice(0, 12), service.state === "exited" ? "종료 코드 " + service.exitCode : ""].filter(Boolean).join(" · ")
      : "배포된 서비스가 없습니다.";
    const metrics = service?.metrics;
    find("[data-metrics]").textContent = metrics
      ? "CPU " + metrics.CPUPerc + " · 메모리 " + metrics.MemUsage + " · 프로세스/스레드 " + metrics.PIDs
      : "현재 측정값이 없습니다.";
    find("[data-logs]").textContent = service?.logs || "표시할 서비스 로그가 없습니다.";
    find("[data-test]").textContent = test
      ? [test.passed ? "통과" : "실패", "종료 코드 " + test.exitCode, date(test.finished),
         test.snapshot.slice(0, 12)].join(" · ") : "실행한 테스트가 없습니다.";
    find("[data-output]").textContent = test?.logs || "";
    find("[data-output]").hidden = view==="deploy" || !test?.logs;
  }

  async function request(action) {
    if (busy) return;
    busy = true;
    buttons.forEach(button => { button.disabled = true; });
    const progress = {test: "테스트 실행 중…", deploy: "새 스냅샷 배포 중…", stop: "배포 중지 중…", refresh: "상태 조회 중…", probe: "GET / 요청 중…"};
    status.textContent = progress[action];
    let message = "";
    try {
      if (action === "probe") {
        find("[data-response]").textContent = "";
        const response = await api(path, {action});
        find("[data-response]").textContent = "HTTP " + response.status + "\n" + response.text;
        status.textContent = "응답 조회 시각 " + new Date().toLocaleTimeString("ko-KR");
        return;
      }
      if (action !== "refresh") {
        if (action !== "test") find("[data-response]").textContent = "";
        try {
          message = (await api(path, {action})).message;
          if(action==="stop"||action==="deploy")element.closest(".project-view")?.dispatchEvent(new Event("studio:state"));
        } catch (error) {
          message = error.message;
        }
      }
      if (panel.parentNode !== element) return;
      display(await api(path));
      status.textContent = message || "조회 시각 " + new Date().toLocaleTimeString("ko-KR");
    } catch (error) {
      status.textContent = [message, error.message].filter(Boolean).join("\n");
    } finally {
      busy = false;
      buttons.forEach(button => { button.disabled = (button.dataset.action === "stop" && !deployed) || (button.dataset.action === "probe" && !running); });
    }
  }
  for (const button of buttons) button.onclick = () => request(button.dataset.action);
  element.closest(".project-view")?.addEventListener("studio:runtime",()=>request("refresh"));
  return request("refresh");
};
