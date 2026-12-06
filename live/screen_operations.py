"""Review owner requests in the screen conversation before invoking registered operations."""
import re
import time

import agent_permissions
import catalog_live as catalog
import manager_capabilities as caps
import project_groups
import project_ops
import tool_assistant


TEST = re.compile(r"(?:(?P<target>[A-Za-z0-9_.-]+)\s+)?(?:로컬\s+)?테스트(?:를)?\s*(?:돌려|실행(?:해)?)(?:\s*(?:줘|주세요))?")
RENAME = re.compile(r"([\w.-]+?)(?:의)?\s+(?:프로젝트\s*)?(?:표시\s*)?(?:이름|명칭)(?:을|를)?\s+(.{1,100}?)(?:으로|로)\s*(?:변경|수정|바꿔)(?:해)?\s*(?:줘|주세요)?")
TOOL = re.compile(r".{1,120}?\s+(?:설치|활성화|비활성화|제거|삭제)(?:해)?\s*(?:줘|주세요)?")
COMMANDS = {"테스트": TEST, "프로젝트": RENAME, "도구": TOOL}


def test_target(name):
    spec = project_ops.get(name)
    if not spec or spec.get("phase") != "ready":
        raise ValueError("Mac에서 준비가 끝난 관리 프로젝트의 등록 테스트를 선택해 주세요.")
    project_groups.require_server("mac", name)
    with project_groups.database() as con:
        binding = con.execute("""SELECT group_name, revision FROM members
            JOIN groups ON groups.primary_name=members.group_name WHERE member_key=?""",
                              (project_groups.key(name),)).fetchone()
    return caps.fingerprint([spec, tuple(binding) if binding else None])


def review(screen, match, text, project):
    if screen == "테스트":
        target = match["target"] or (project or "").removeprefix("mac/")
        if not target or project != "mac/" + target or not project_groups.NAME.fullmatch(target):
            raise ValueError("테스트를 실행할 Mac 프로젝트의 테스트 화면을 열어 주세요.")
        return {"op":"run_project_tests", "args":{"project":target}, "targetRevision":test_target(target),
                "label":target + " 로컬 테스트 (설정에 따라 컨테이너 실행)"}
    if screen == "프로젝트":
        target, title = match.groups()
        with project_groups.database() as con:
            group = project_groups.group(con, target)
        if not group:
            raise ValueError("등록한 프로젝트 이름을 확인하세요.")
        return {"op":"rename_project", "args":{"project":target, "revision":group["revision"], "title":title},
                "label":target + " → " + title}
    proposal = tool_assistant.handle({"action":"review", "text":text}, None)
    return {"op":"tool_change", "args":{"text":text, "review":proposal["review"]},
            "label":proposal["name"] + " " + proposal["operation"]}


def handle(screen, session, question, history, project=None):
    if screen not in COMMANDS:
        return None
    text = question.strip().rstrip(".!").strip()
    confirm = text in ("승인", "실행 승인")
    cancel = text in ("취소", "거절")
    match = COMMANDS[screen].fullmatch(text)
    if not (confirm or cancel or match):
        return None
    key = "screen-action/" + session
    with catalog.database() as con:
        actor = catalog.system_agents(con)[screen]
        name = catalog.get(con, "agents", actor)["name"]
        if confirm or cancel:
            pending = catalog.get(con, "screen_actions", key)
            if not pending:
                return None
            # A receipt is valid only immediately after the real owner request and our
            # review in this room. A later model message repeating the prompt isn't approval.
            adjacent = list(map(tuple, history[-2:])) == [
                ("user", pending.get("question")), ("assistant", pending["prompt"])]
            con.execute("DELETE FROM records WHERE section='screen_actions' AND id=?", (key,))
            if not adjacent or pending["screen"] != screen or pending.get("project") != project:
                return None
            if cancel:
                return {"agent":name, "text":"요청한 작업을 취소했습니다."}
            if pending["expires"] <= time.time():
                return {"agent":name, "text":"승인이 만료됐습니다. 작업을 다시 요청해 주세요."}
        agent_permissions.require_permission("screen.consult", screen=screen, agent_id=actor, con=con)
        op = pending["op"] if confirm else {"테스트":"run_project_tests", "프로젝트":"rename_project", "도구":"tool_change"}[screen]
        revision = agent_permissions.require_permission(op, screen=screen, agent_id=actor, con=con)
    if confirm:
        if revision != pending["revision"]:
            raise ValueError("담당 권한이 변경되었습니다. 다시 요청해 주세요.")
        args = pending["args"]
        if op == "run_project_tests" and test_target(args["project"]) != pending["targetRevision"]:
            raise ValueError("테스트 대상이 변경되었습니다. 다시 요청해 주세요.")
        if op == "tool_change":
            tool_assistant.handle({"action":"apply", **args}, caps._run)
            message = "실행 완료"
        else:
            result = caps.execute(op, args)
            message = "테스트 실패" if result.get("passed") is False else "실행 완료"
        return {"agent":name, "text":pending["label"] + " · " + message}
    proposal = review(screen, match, text, project)
    prompt = proposal["label"] + " 작업을 준비했습니다. 실행하려면 3분 안에 ‘승인’이라고 보내 주세요."
    with catalog.database() as con:
        current = agent_permissions.require_permission(op, screen=screen, agent_id=actor, con=con)
        if current != revision:
            raise ValueError("담당 권한이 변경되었습니다. 다시 요청해 주세요.")
        catalog.put(con, "screen_actions", dict(proposal, id=key, screen=screen, project=project,
                    question=question, revision=revision, prompt=prompt, expires=time.time()+180))
    return {"agent":name, "text":prompt}
