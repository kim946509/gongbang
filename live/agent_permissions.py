"""Owner-controlled switches for the operations a registered agent is eligible to perform."""
import re

import catalog_live as catalog


# A catalog role or a custom duty description cannot introduce new operations.
OPERATIONS = {
    "folder.find": ("개발 폴더 찾기", "Mac에 설정된 개발 경로에서 프로젝트 폴더 이름과 위치를 확인합니다."),
    "file.read": ("프로젝트 파일 조회", "요청에서 지정한 Mac 프로젝트의 파일 목록과 일반 소스 파일을 읽습니다."),
    "file.write": ("프로젝트 파일 수정", "지정한 Mac 프로젝트의 소스 파일에 요청한 변경을 적용합니다."),
    "create_agent": ("사용자 에이전트 추가", "에이전트 관리 채팅에서 사용자 대화 에이전트를 등록합니다."),
    "browser.use": ("공유 브라우저 조작", "소유자가 이 대화에 넘겨준 브라우저에서 링크를 확인하고 이동합니다."),
    "browser.publish": ("Instagram 게시 보조", "공유 브라우저에서 게시물을 준비하고 소유자에게 게시 승인을 요청합니다."),
    "screen.consult": ("화면 상담", "담당 화면의 자료를 확인하고 사용자 또는 공방 대표의 질문에 답합니다."),
    "project.register": ("프로젝트 등록", "Mac의 개발 폴더에서 원본을 찾고, 같은 대화에서 경로를 확인받아 프로젝트 목록에 연결합니다."),
    "rename_project": ("프로젝트 이름 변경", "공방 대표가 맡긴 프로젝트의 표시 이름을 소유자 승인 후 변경합니다."),
    "run_project_tests": ("등록 테스트 실행", "공방 대표가 맡긴 관리 프로젝트의 Mac 로컬 테스트를 소유자 승인 후 실행합니다."),
    "tool_change": ("도구 변경", "Mac 카탈로그 도구의 설치·활성화·비활성화·제거를 승인 후 적용합니다."),
    "update_agent_duty": ("사용자 에이전트 역할 수정", "공방 대표가 맡긴 사용자 에이전트의 역할 설명을 소유자 승인 후 수정합니다."),
    "chat.reply": ("개인 대화 응답", "개인 작업실에서 이 에이전트를 선택해 대화할 수 있습니다."),
    "manager.delegate": ("담당자에게 업무 위임", "공방 대표가 이번 요청을 맡을 화면 또는 프로젝트 담당자에게 업무를 배정합니다."),
    "project.consult": ("프로젝트 상담 위임 받기", "공방 대표가 요청한 이 프로젝트의 자료 조회와 자문에 답합니다."),
    "project.develop": ("프로젝트 코드 변경", "소유자가 개발을 요청하면 이 관리 프로젝트의 소스를 확인하고 검증된 변경을 적용합니다."),
}
COMMON_OPERATIONS = ("browser.use","file.read","file.write","folder.find")
REPRESENTATIVE = "office:representative"
PROJECT_ID = re.compile(r"project-[0-9a-f]{24}")

SCREEN_ACTIONS = {"프로젝트": ("project.register", "rename_project"), "테스트": ("run_project_tests",),
                  "도구": ("tool_change",), "에이전트": ("create_agent", "update_agent_duty",)}


def _representative():
    from manager_room import MANAGER, MANAGER_DUTY, MANAGER_ENGINE
    return {"id":REPRESENTATIVE,"kind":"manager","name":MANAGER,"duty":MANAGER_DUTY,"engine":MANAGER_ENGINE}


def _projects(index):
    if index is None:
        from manager_capabilities import project_index
        index = project_index()
    return catalog.project_agents(index)


PERSONAL_ROLES = {"일반":"general", "개발":"development", "문서 작성":"writing", "웹 조사":"research", "상품 비교":"shopping"}


def personal_actor(role):
    if isinstance(role,str) and role.startswith("agent/"):
        return role[6:]
    if role not in PERSONAL_ROLES:
        raise ValueError("현재 대화 담당을 확인하세요.")
    return "personal:" + PERSONAL_ROLES[role]


def _personal_agents():
    return [{"id":personal_actor(role),"name":role,"kind":"personal","engine":"Codex CLI",
             "duty":"개인 작업실의 " + role + " 담당입니다."} for role in PERSONAL_ROLES]


def operational_agents():
    return {"agents":[_representative(), *_projects(None)], "personal":_personal_agents()}


def _operational_actor(ident, index=None):
    if isinstance(ident,str) and ident.startswith("personal:"):
        return next((a for a in _personal_agents() if a["id"]==ident),None)
    if ident == REPRESENTATIVE:
        return _representative()
    if isinstance(ident, str) and PROJECT_ID.fullmatch(ident):
        for actor in _projects(index):
            if actor["id"] == ident:
                return actor
        raise ValueError("현재 등록된 프로젝트 담당자를 찾을 수 없습니다.")
    return None


def _state(con, ident, screen=None, actor=None):
    if actor:
        agent = actor
        if screen is not None and actor.get("screen") != screen:
            raise ValueError("현재 프로젝트에 배정된 담당자를 확인하세요.")
        if actor["kind"]=="project":
            eligible={"project.consult":True}
            if actor["managed"]:
                eligible["project.develop"]=True
        elif actor["kind"]=="personal":
            eligible={}
        else:
            eligible={"manager.delegate":True}
    else:
        agent = catalog.get(con, "agents", ident)
        if not agent:
            raise ValueError("등록된 에이전트를 찾을 수 없습니다.")
        screens = [name for name,assigned in catalog.system_agents(con).items() if assigned == ident]
        if screen is not None and screen not in screens:
            raise ValueError("현재 화면에 지정된 담당자를 확인하세요.")
        eligible = {}
        if screens:
            eligible["screen.consult"] = True
            for name in [screen] if screen is not None else screens:
                for operation in SCREEN_ACTIONS.get(name, ()):
                    eligible[operation] = True
        elif agent["type"] in ("dialogue","worker"):
            eligible.update({"chat.reply":True,"browser.publish":False})
    eligible.update(dict.fromkeys(COMMON_OPERATIONS,True))
    if actor and actor.get("host")=="mini":
        eligible.pop("file.write")
    state = catalog.get(con, "agent_permissions", ident) or {"id":ident,"revision":0,"overrides":{}}
    for operation in eligible:
        if operation == "tool_change":
            eligible[operation] = agent.get("write") is True
        elif operation in state["overrides"]:
            eligible[operation] = state["overrides"][operation] is True
    return agent, state, eligible


def permission_request(ident, change=None):
    actor = _operational_actor(ident)
    with catalog.database() as con:
        return _permissions(con, ident, change, actor)


def _permissions(con, ident, change, actor):
    agent, state, eligible = _state(con, ident, actor=actor)
    if change is not None:
        if (not isinstance(change, dict) or set(change) != {"id","enabled","revision"}
                or type(change["enabled"]) is not bool or type(change["revision"]) is not int
                or not isinstance(change["id"],str)):
            raise ValueError("권한과 현재 버전을 확인하세요.")
        operation = change["id"]
        if operation not in eligible:
            raise ValueError("이 역할에 등록된 권한만 변경할 수 있습니다.")
        if change["revision"] != state["revision"]:
            raise ValueError("다른 창에서 권한이 변경되었습니다. 다시 불러오세요.")
        enabled = change["enabled"]
        if eligible[operation] != enabled:
            if operation == "tool_change":
                # The existing tool approval path also checks this bit.
                agent["write"] = enabled
                catalog.put(con, "agents", agent)
            else:
                state["overrides"][operation] = enabled
            eligible[operation] = enabled
            state["revision"] += 1
            catalog.put(con, "agent_permissions", state)
    return {"permissions":[{"id":op, "label":OPERATIONS[op][0], "description":OPERATIONS[op][1],
                            "enabled":enabled} for op,enabled in eligible.items()], "revision":state["revision"]}


def require_permission(permission, *, screen=None, agent_id=None, con=None, index=None):
    """Return the current revision for a trusted acting screen or a custom dialogue ID."""
    actor = _operational_actor(agent_id, index)
    if con is None:
        with catalog.database() as connection:
            return _check(connection, permission, screen, agent_id, actor)
    return _check(con, permission, screen, agent_id, actor)


def _check(con, permission, screen, agent_id, actor):
    if actor:
        if actor["kind"]=="project" and not screen:
            raise ValueError("해당 작업의 담당 프로젝트를 확인하세요.")
    elif screen is not None:
        assigned = catalog.system_agents(con).get(screen)
        if not assigned or (agent_id is not None and agent_id != assigned):
            raise ValueError("현재 화면에 지정된 담당자를 확인하세요.")
        agent_id = assigned
    elif permission not in ("chat.reply","browser.use","browser.publish","file.read","file.write","folder.find"):
        raise ValueError("해당 작업의 담당 화면을 확인하세요.")
    _, state, eligible = _state(con, agent_id, screen, actor)
    if not eligible.get(permission):
        raise ValueError("에이전트의 "+OPERATIONS.get(permission,("요청한 작업",))[0]+" 권한이 없습니다.")
    return state["revision"]


def has_permission(permission, *, screen=None, agent_id=None, con=None, index=None):
    try:
        require_permission(permission, screen=screen, agent_id=agent_id, con=con, index=index)
        return True
    except ValueError:
        return False
