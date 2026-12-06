"""Data and confirmed operations available to the workshop manager's screen agents."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import re
import subprocess

import catalog_live as catalog
from agent_permissions import has_permission, require_permission
import project_groups as groups
from installation_settings import host_names
import project_ops as ops

# Same owner gateway adapters as the corresponding screens. No model-supplied endpoints or commands.
_run = _inventory = _db = None


def connect(run, inventory, db):
    global _run, _inventory, _db
    _run, _inventory, _db = run, inventory, db


def roster(index=None):
    with catalog.database() as con:
        result = []
        for screen, ident in catalog.system_agents(con).items():
            if screen in ("문서 작성", "웹 검색", "쇼핑"):
                continue
            agent = catalog.get(con, "agents", ident)
            result.append({"kind":"screen","screen":screen,"id":ident,"name":agent["name"],"duty":agent["duty"]})
        assigned=set(catalog.system_agents(con).values())
        for agent in catalog.records(con,"agents"):
            if agent["id"] not in assigned and has_permission("chat.reply",agent_id=agent["id"],con=con):
                result.append({"kind":"custom","screen":"agent/"+agent["id"],"id":agent["id"],
                               "name":agent["name"],"engine":agent["engine"],"duty":agent["duty"]})
    if index is None:
        index = project_index()
    result.extend(catalog.project_agents(index))
    return result


def fields(row, names):
    return {k: row[k] for k in names if k in row}


def fingerprint(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def project_index():
    managed = {p["name"]: p for p in ops.records()}
    with groups.database() as con:
        con.execute("BEGIN")
        configured = [groups.group(con, row[0]) for row in con.execute("SELECT primary_name FROM groups ORDER BY primary_name")]
    items, members = [], set()
    for group in configured:
        repos = []
        for m in group["members"]:
            members.add(m["name"])
            repos.append({**fields(m,("name","label","kind","repository","folder","workflow","branch")),
                          **fields(managed.get(m["name"],{}),("phase","target","framework","resource","cache"))})
        items.append({"project":group["primary"],"title":group["title"],"host":"mac","revision":group["revision"],
                      "directory":group["directory"],"members":repos})
    for name,p in managed.items():
        if name not in members:
            items.append({"project":name,"host":"mac", **fields(p,("repository","phase","target","branch","framework","resource","cache"))})
    from projects import project_request
    host_errors = []
    folders = project_request("GET",["api","projects"],{},_run) if _run else []
    for host in folders:
        if host.get("error"):
            host_errors.append({"host":host["host"],"error":host["error"]})
        for name in host["projects"]:
            if host["host"]=="mac" and (name in managed or name in members):
                continue
            if managed.get(name,{}).get("migratedFrom")==host["host"]:
                continue
            items.append({"project":name,"host":host["host"]})
    unique = {(p["host"],p["project"]):p for p in items}
    return {"projects":list(unique.values()),"hostNames":host_names(),"unavailable":host_errors}


def _tools():
    data = catalog.list_section("tools",_run)
    with catalog.database() as con:
        rows = {t["id"]:t for t in catalog.records(con,"tools")}
    return {"tools":[{**fields(t,("id","name","kind","placements")),"revision":fingerprint(rows[t["id"]])}
                     for t in data["tools"] if t["id"] in rows],
            "hosts":[{"id":h.get("id"),"error":h.get("error"),"installed":[fields(i,("name","kind","engine","state")) for i in h.get("items",[])[:100]],
                      "managed":[{"id":ident,**fields(copy,("state","updateAvailable"))} for ident,copy in h.get("managed",{}).items()]} for h in data["hosts"]]}


def _agents():
    with catalog.database() as con:
        fixed=set(catalog.system_agents(con).values())
        return {"system":roster_from_catalog(con),"custom":[{**fields(a,("id","name","duty","type","engine")),
                "revision":fingerprint(a)} for a in catalog.records(con,"agents") if a["id"] not in fixed]}


def roster_from_catalog(con):
    return [{"screen":screen,"agent":catalog.get(con,"agents",ident)["name"]} for screen,ident in catalog.system_agents(con).items()]


def _source_evidence(result, paths, question, read):
    from pathlib import PurePosixPath
    from workspace_files import allowed, text_check
    from model_input import checked_model_input
    paths = [p for p in paths if all(allowed(part) for part in p.split("/"))]
    result.update(listedFileCount=len(paths),files=paths[:45])
    matches = [p for p in paths if p in question]
    if matches:
        path = max(matches,key=len)
        text = read(path)["text"]
        text_check(text)
        result["file"] = {"path":path,"text":text[:4000]}
    elif re.search(r"남은|잔여|미완료|개발\s*(계획|항목|진척|현황)|계획\s*문서|백로그|로드맵|체크리스트|roadmap|backlog|todo",question,re.I):
        names = re.compile(r"(?:^|[._\-\s])(?:todo|roadmap|backlog|tasks?|plans?|checklist|milestones?|status|진척|계획|로드맵|백로그)(?:$|[._\-\s])",re.I)
        docs = sorted((p for p in paths if PurePosixPath(p).suffix.lower() in (".md",".txt",".rst")
                       and names.search(PurePosixPath(p).stem)),key=lambda p:(p.count("/"),p))
        result.update(planCandidates=len(docs),planDocuments=[])
        for path in docs[:3]:
            try:
                text = read(path)["text"]
                text_check(text)
                checked_model_input(text)
                doc = {"path":path, "text":text[:3000], "truncated":len(text)>3000}
            except (OSError,ValueError,subprocess.SubprocessError):
                doc = {"path":path,"state":"문서 내용을 확인할 수 없습니다."}
            result["planDocuments"].append(doc)


def _details(screen, p, member, question):
    import monitoring
    name = member["name"] if member else p["project"]
    host = p["host"]
    parts = ["api","project-groups",p["project"],"workspace"]
    result = {"project":p["project"],"component":name}
    if screen in ("Git","소스") and p.get("directory"):
        if screen=="Git":
            changes=groups.request("GET",parts+[name,"git"],{})
            result["workingTree"]=changes["text"][:3000]
            result["commits"]=groups.request("GET",parts+[name,"history"],{})[:6]
        else:
            paths=groups.request("GET",parts+["files"],{})
            _source_evidence(result,paths,question,lambda path:groups.request("POST",parts+["read"],{"path":path}))
        return result
    if screen in ("Git","소스"):
        from projects import project_request
        action="git" if screen=="Git" else "files"
        value=project_request("GET",["api","projects",host,name,action],{},_run)
        if action=="git":
            result["workingTree"]=value["text"][:3000]
            result["commits"]=project_request("GET",["api","projects",host,name,"history"],{},_run)[:6]
        else:
            _source_evidence(result,value,question,lambda path:project_request(
                "POST",["api","projects",host,name,"read"],{"path":path},_run))
    elif screen in ("ERD","소스 흐름"):
        from insights import insights
        model=insights(host,name,_run)
        result.update(fields(model,("scanned","partial","truncated")))
        for k in (("tables","relations","models","modelRelations","browserStorage") if screen=="ERD" else ("routes","imports","pages")):
            result[k]=model.get(k,[])[:18]
    elif screen in ("모니터링","로그"):
        if member and member["kind"]!="server":
            result["state"]="이 구성 요소에는 수집 중인 서버 지표나 컨테이너 로그가 없습니다."
            return result
        view="logs" if screen=="로그" else "monitoring"
        data=(monitoring.group_report(_db,_run,p["project"],name,view) if member else monitoring.report(_db,_run,host,name,view))
        result.update(fields(data,("target","message")))
        if view=="logs":
            lines=data.get("logs","").splitlines()
            result.update(lines=len(lines),errors=sum(bool(re.search(r'\b(error|exception|fatal)\b',line,re.I)) for line in lines),
                          warnings=sum(bool(re.search(r'\bwarn(?:ing)?\b',line,re.I)) for line in lines))
        else:
            samples=data.get("samples",[])
            metrics = ("unixTimeSeconds", "cpuPercent", "memoryMiB", "latencyMs")
            result.update(samples=len(samples), latest=dict(zip(metrics, samples[-1])) if samples else None)
    elif host=="mini" and screen in ("테스트","배포"):
        from runtime_live import runtime_request
        state=runtime_request("GET",["api","runtime",host,name],{},_run)
        result["lastTest"]=fields(state.get("test") or {},("passed","finished"))
        if screen=="배포":
            result["service"]=fields(state.get("service") or {},("state","created","exitCode","kind"))
    elif screen=="테스트":
        spec=ops.get(name)
        if spec and spec.get("phase")=="ready" and (not member or member["kind"]=="server"):
            status=ops.local_state(spec)
            result.update(running=status["running"],lastTest=fields(status["test"],("passed","finished")) if status.get("test") else None)
            result["testTarget"] = {"project":name, "primary":p["project"], "title":p.get("title") or p["project"],
                                    "version":fingerprint([spec.get("claim"),spec.get("repository"),
                                    spec.get("workBranch"),spec.get("framework"),p.get("revision"),p.get("directory")])}
        else: result["state"]="이 구성 요소에 등록한 로컬 테스트 기록이 없습니다."
    elif screen=="배포":
        if member and member["kind"]=="ios" and member.get("workflow"):
            result["workflow"]=member["workflow"]
            result["runs"]=[fields(r,("number","status","conclusion","headBranch","headSha","createdAt")) for r in groups.runs(p["project"],name)["runs"][:4]]
        elif spec:=ops.get(name):
            result["configuration"]=fields(spec,("repository","branch","phase","target","resource","cache","mode","container"))
            # The project status path queries GitHub and the configured deployment, without starting a deployment.
            if spec.get("phase")=="ready":
                state=ops.operation_request("POST",["api","operations",name,"status"],{},_run)
                result["delivery"]=fields(state.get("delivery") or {},("health","status","revision"))
                result["runs"]=[fields(r,("status","conclusion","headSha")) for r in state.get("runs",[])[:4]]
    return result


TOPICS = ("정보","Git","소스","ERD","소스 흐름","테스트","배포","로그","모니터링")


def snapshot(screen, question, *, index=None, topic="정보"):
    scoped = screen.startswith("project/")
    if scoped:
        index = project_index() if index is None else index
        selected = next((p for p in index["projects"] if screen=="project/"+p["host"]+"/"+p["project"]),None)
        if not selected or topic not in TOPICS:
            raise ValueError("현재 등록한 프로젝트와 조회할 자료를 확인하세요.")
        result={"projects":[selected],"host":selected["host"]}
        screen = topic
    elif screen not in catalog.SCREENS or screen in ("문서 작성","쇼핑","웹 검색"):
        raise ValueError("등록한 화면 담당을 선택하세요.")
    if screen=="에이전트": return _agents()
    if screen=="도구": return _tools()
    if screen in ("호스트","호스트 목록","개요"):
        with ThreadPoolExecutor(2) as pool:
            hosts=list(pool.map(_inventory,host_names()))
        result={"hosts":[{**fields(h,("id","name","online","system","error")),"containers":[fields(c,("Names","State","Status")) for c in h.get("containers",[])[:45]]} for h in hosts]}
        result["checkedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if screen=="개요": result.update(project_index() if index is None else index)
        return result
    if not scoped:
        result=dict(project_index() if index is None else index)
    if scoped and screen=="정보":
        return result
    elif screen in ("프로젝트","정보"):
        return result
    q=question.casefold()
    targets=[]
    for p in result["projects"]:
        slug=p["project"].casefold()
        # A hyphenated component/project can start with the entire primary project ID.
        by_slug=bool(re.search(r"(?<![a-z0-9_-])"+re.escape(slug)+r"(?![a-z0-9_-])",q))
        title=p.get("title","").casefold()
        by_title=bool(title and title!=slug and title in q)
        members=p.get("members",[])
        explicit=[m for m in members if (m.get("repository") and m["repository"].casefold() in q)
                  or (m["name"]!=p["project"] and m["name"].casefold() in q)]
        if not (scoped or by_slug or by_title or explicit): continue
        labels=[m for m in members if (scoped or by_slug or by_title) and m.get("label") and m["label"].casefold() in q]
        matches=explicit or labels
        if not matches and members:
            if screen in ("Git","배포","ERD","소스 흐름"):
                matches=members
            else:
                matches=[next((m for m in members if m["kind"]=="server"),members[0])]
        targets.extend((p,m) for m in (matches or [None]))
    evidence=[]
    for p,m in targets[:6]:
        try: evidence.append(_details(screen,p,m,question))
        except (OSError,ValueError,subprocess.SubprocessError):
            evidence.append({"project":p["project"],"component":m["name"] if m else p["project"],"state":"현재 화면 자료를 조회할 수 없습니다."})
    result["observations"]=evidence
    return result


def observed_targets(screen, facts):
    """Compact target identities from this operational employee's actual material."""
    if screen=="프로젝트":
        return [{"action":"rename_project","project":p["project"],"title":p.get("title") or p["project"],"revision":p["revision"]}
                for p in facts.get("projects",[]) if p.get("host")=="mac" and type(p.get("revision")) is int]
    if screen=="테스트":
        return [{"action":"run_project_tests",**r["testTarget"]} for r in facts.get("observations",[]) if r.get("testTarget")]
    if screen=="에이전트":
        return [{"action":"update_agent_duty","id":r["id"],"title":r["name"],"revision":r["revision"]}
                for r in facts.get("custom",[])]
    if screen=="도구":
        mac=next((h for h in facts.get("hosts",[]) if h["id"]=="mac" and not h.get("error")),None)
        if mac:
            installed={r["id"]:r for r in mac.get("managed",[])}
            return [{"action":"tool_change","id":r["id"],"title":r["name"],"revision":r["revision"],
                     "state":fingerprint([r.get("placements",[]),installed.get(r["id"])])}
                    for r in facts.get("tools",[])]
    return []


def authorized_target(action,args,targets):
    spec=next((s for s in action_specs() if s["action"]==action),None)
    if not spec or not isinstance(args,dict) or set(args)!=set(spec["args"]):
        raise ValueError("등록된 작업과 인수를 확인하세요.")
    if action=="tool_change" and args["operation"] not in ("install","enable","disable","remove"):
        raise ValueError("설치·활성화·비활성화·제거 중 하나를 선택하세요.")
    target_key="id" if action in ("tool_change","update_agent_duty") else "project"
    for row in targets:
        if row.get("action")!=action or row.get(target_key)!=args[target_key]:
            continue
        if "revision" in args and (type(args["revision"]) is not type(row.get("revision")) or args["revision"]!=row["revision"]):
            continue
        return row
    raise ValueError("해당 운영 담당자가 확인한 대상과 버전만 변경할 수 있습니다.")


ACTION_SPECS = [
        {"action":"rename_project","screen":"프로젝트","description":"등록한 공통 작업 폴더 프로젝트의 표시 이름 변경","args":{"project":"프로젝트 ID","revision":"현재 정수 revision","title":"새 표시 이름"}},
        {"action":"run_project_tests","screen":"테스트","description":"선택한 관리 프로젝트에 등록된 Mac 로컬 테스트 실행","args":{"project":"테스트할 관리 프로젝트 또는 서버 구성 요소 ID"}},
        {"action":"tool_change","screen":"도구","description":"Mac 카탈로그 도구의 설치·활성화·비활성화·제거","args":{"id":"도구 ID","revision":"현재 도구 revision","operation":"install, enable, disable 또는 remove"}},
        {"action":"update_agent_duty","screen":"에이전트","description":"사용자 등록 에이전트의 역할 설명 수정","args":{"id":"사용자 등록 에이전트 ID","revision":"현재 revision","duty":"새 역할 설명"}},
]


def action_specs():
    with catalog.database() as con:
        return [s for s in ACTION_SPECS if has_permission(s["action"], screen=s["screen"], con=con)
                and has_permission("screen.consult", screen=s["screen"], con=con)]


def proposal_permissions(action, screen):
    from agent_permissions import REPRESENTATIVE
    with catalog.database() as con:
        require_permission("screen.consult", screen=screen, con=con)
        return [require_permission("manager.delegate", agent_id=REPRESENTATIVE, con=con),
                require_permission(action, screen=screen, con=con)]


def proposal_target(action,args):
    section = {"tool_change":"tools","update_agent_duty":"agents"}.get(action)
    if not section:
        return None
    with catalog.database() as con:
        row = catalog.get(con,section,args["id"])
        if not row or fingerprint(row)!=args["revision"]:
            raise ValueError("대상 정보가 변경되었습니다. 다시 조회하세요.")
        return row["name"]


def execute(action,args):
    spec=next((s for s in ACTION_SPECS if s["action"]==action),None)
    if not spec or not isinstance(args,dict) or set(args)!=set(spec["args"]):
        raise ValueError("관리인이 적용할 수 있는 작업과 인수를 확인하세요.")
    require_permission("screen.consult", screen=spec["screen"])
    require_permission(action, screen=spec["screen"])
    if action=="rename_project":
        name=args["project"]
        groups.key(name)
        with groups.database() as con: group=groups.group(con,name)
        if not group or type(args["revision"]) is not int or args["revision"]!=group["revision"]:
            raise ValueError("프로젝트 구성이 변경되었습니다. 다시 조회하세요.")
        saved=groups.save(name,{**group,"title":args["title"]},local=group.get("mode")=="local")
        return fields(saved["group"],("primary","title","revision"))
    if action=="run_project_tests":
        name=args["project"]
        groups.key(name)
        with groups.server_mutation("mac",name):
            try: result=ops.operation_request("POST",["api","operations",name,"local-test"],{},_run)
            except ValueError as e:
                # Build output may contain unredacted environment or dependency details.
                raise ValueError("로컬 테스트를 마치지 못했습니다. 프로젝트 테스트 화면에서 결과를 확인하세요.") from e
        return fields(result,("passed","finished"))
    ident=args["id"]
    if not isinstance(ident,str) or not catalog.ID.fullmatch(ident): raise ValueError("등록 항목 ID를 확인하세요.")
    section="tools" if action=="tool_change" else "agents"
    with catalog.database() as con:
        row=catalog.get(con,section,ident)
        if not row or fingerprint(row)!=args["revision"]: raise ValueError("등록 내용이 바뀌었습니다. 다시 조회하세요.")
        if section=="agents":
            if ident in catalog.system_agents(con).values(): raise ValueError("화면 담당 역할은 고정되어 있습니다.")
            catalog.edit_record(con,"agents",ident,{**row,"duty":args["duty"]})
            return {"agent":row["name"],"duty":args["duty"]}
        from tool_assistant import ACTIONS, review_digest
        operation=args["operation"]
        if not isinstance(operation,str) or operation not in ACTIONS: raise ValueError("도구 작업을 확인하세요.")
        who=catalog.system_agents(con)["도구"]
        revision=require_permission("tool_change", screen="도구", agent_id=who, con=con)
        review=review_digest(who,row,operation,revision)
    from tool_assistant import handle
    return handle({"text":row["name"]+" "+ACTIONS[operation],"action":"apply","review":review},_run)
