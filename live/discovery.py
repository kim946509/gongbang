"""Review public GitHub projects before creating a local catalog definition."""
import hashlib
import json
import re

import catalog_live as catalog
from project_ops import REPO, command

TOOL_NAME = r"[A-Za-z0-9가-힣][A-Za-z0-9가-힣._-]{0,79}"


def named_candidate(name, description):
    if not re.fullmatch(TOOL_NAME, name):
        raise ValueError("후보로 보관할 도구 이름을 확인하세요.")
    ident = hashlib.sha256(("tools/name/"+name.casefold()).encode()).hexdigest()[:32]
    return dict(id=ident,name=name,section="tools",description=description,repository="",source="")


def candidate(section, repo, summary):
    if not isinstance(repo,str) or not REPO.fullmatch(repo) or not isinstance(summary,str):
        raise ValueError("공개 GitHub 저장소 정보를 확인하세요.")
    return {"id":hashlib.sha256((section+"/"+repo.lower()).encode()).hexdigest()[:32],
            "repository":repo,"name":repo.split("/")[1],"source":"https://github.com/"+repo,
            "description":summary[:600],"section":section}


def request(method, parts, body):
    if len(parts)!=3 or parts[2] not in ("tools","agents"):
        raise ValueError("후보 유형을 확인하세요.")
    section = parts[2]
    if method == "GET":
        with catalog.database() as con:
            return [c for c in catalog.records(con,"candidates") if c.get("section")==section]
    action = body.get("action")
    if action=="search":
        query=body.get("query")
        if not isinstance(query,str) or not re.fullmatch(r"[\w .-]{1,80}",query) or not query.strip() or query.strip().startswith("-"):
            raise ValueError("검색할 공개 저장소 키워드를 입력하세요.")
        fmt="fullName,description"
        term = query.strip() + (" topic:mcp-server" if section=="tools" else " topic:ai-agents")
        results=command(["gh","search","repos","--visibility","public","--limit","10","--json",fmt,"--",term])
        return [candidate(section,item["fullName"],item.get("description") or "") for item in json.loads(results.stdout)]
    if section=="tools" and action in ("dismiss","resolve") and "id" in body:
        if not isinstance(body["id"],str) or not re.fullmatch(r"[a-f0-9]{32}",body["id"]):
            raise ValueError("후보 목록에서 항목을 선택하세요.")
        with catalog.database() as con:
            old=catalog.get(con,"candidates",body["id"])
            if not old or old.get("section")!=section or old.get("repository"):
                raise ValueError("출처 확인이 필요한 후보를 다시 선택하세요.")
            if action=="resolve":
                item=candidate(section,body.get("repository"),old["description"])
                item["name"]=old["name"]
                if catalog.get(con,"candidates",item["id"]):
                    raise ValueError("이 저장소는 이미 후보 목록에 있습니다.")
                catalog.put(con,"candidates",item)
            con.execute("DELETE FROM records WHERE section='candidates' AND id=?",(old["id"],))
            return {"registered":False}
    item = candidate(section,body.get("repository"),body.get("description",""))
    with catalog.database() as con:
        ident=item["id"]
        if action=="save":
            catalog.put(con,"candidates",item)
            return item
        row=catalog.get(con,"candidates",ident)
        if not row:
            raise ValueError("보관한 후보를 먼저 선택하세요.")
        if action=="register":
            matches=[d for d in catalog.records(con,section) if d.get("source")==row["source"]]
            if not matches:
                description=row["description"] or row["name"]
                data = (dict(name=row["name"],kind="mcp",description=description,source=row["source"])
                        if section=="tools" else dict(name=row["name"],type="worker",engine="Codex CLI",
                        duty=body.get("duty") or description,source=row["source"]))
                if catalog.get(con,section,ident):
                    raise ValueError("같은 식별자의 카탈로그 항목이 있습니다.")
                catalog.edit_record(con,section,ident,data)
        elif action!="dismiss":
            raise ValueError("후보 작업을 확인하세요.")
        con.execute("DELETE FROM records WHERE section='candidates' AND id=?",(ident,))
        return {"registered":action=="register"}
