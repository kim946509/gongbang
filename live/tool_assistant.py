"""Resolve a single Mac catalog action and verify the reviewed definition on execution."""
import hashlib
import json
import re
import catalog_live as catalog
from agent_permissions import require_permission

ACTIONS = {"install":"설치", "disable":"비활성화", "enable":"활성화", "remove":"제거"}


def candidate_turn(question):
    """Only an owner's complete, literal candidate-save instruction can write a row."""
    from discovery import TOOL_NAME, candidate, named_candidate
    from project_ops import REPO
    from model_input import checked_model_input

    if "후보" not in question or len(question)>1000:
        return None
    target=rf"(?:{REPO.pattern}|{TOOL_NAME}?)"
    command=re.fullmatch(
        rf"\s*(?:도구\s+)?(?P<quote>\x60?)(?P<target>{target})(?P=quote)(?:을|를)?\s+(?:도구\s+)?(?:검토\s+)?후보(?:\s*목록)?(?:로|에)?\s*"
        r"(?:넣어\s*(?:놔|놓아)?|추가(?:해)?|저장(?:해)?|보관(?:해)?|등록(?:해)?)\s*(?:줘|주세요|해줘)?[.!]?"
        r"(?:\s*(?:그리고\s*)?설명(?:은|도|을)?\s*(?:(?:한글|한국어)로\s*"
        r"(?:넣어\s*(?:놔|놓아)?|작성해|적어|써)?\s*(?:줘|주세요)?[.!]?|[:：]\s*(?P<description>[^\n]{1,400})))?\s*",
        question)
    if not command:return None
    checked_model_input(question)
    name=command["target"]
    description=(command["description"] or "").strip()
    if description and not re.search("[가-힣]",description):
        raise ValueError("후보에 저장할 설명을 한국어로 적어 주세요.")
    with catalog.database() as con:
        ident=catalog.system_agents(con)["도구"]
        for operation in ("screen.consult","tool_change"):
            require_permission(operation,screen="도구",agent_id=ident,con=con)
        agent=catalog.get(con,"agents",ident)["name"]
        if "/" in name:
            item=candidate("tools",name,"")
            old=catalog.get(con,"candidates",item["id"])
            draft=named_candidate(item["name"],"") if re.fullmatch(TOOL_NAME,item["name"]) else None
            if draft:
                pending=catalog.get(con,"candidates",draft["id"])
                if pending:
                    old=old or pending
                    con.execute("DELETE FROM records WHERE section='candidates' AND id=?",(pending["id"],))
        else:
            matches=[json.loads(row[0]) for row in con.execute("""
                SELECT doc FROM records WHERE section='candidates' AND json_extract(doc,'$.section')='tools'
                AND json_extract(doc,'$.name')=? COLLATE NOCASE LIMIT 2""",(name,))]
            if len(matches)>1:
                return {"agent":agent,"text":"이름이 같은 도구 후보가 여러 개입니다. 보관할 저장소를 소유자/이름으로 지정해 주세요."}
            old=matches[0] if matches else None
            item=old or named_candidate(name,"")
        prior=(old or {}).get("description","")
        if not description and not re.search("[가-힣]",prior):
            definitions=con.execute("""SELECT json_extract(doc,'$.description'), json_extract(doc,'$.source')
                FROM records WHERE section='tools' AND json_extract(doc,'$.name')=? COLLATE NOCASE""",
                                    (item["name"],))
            summaries=[summary or "" for summary,source in definitions if not item["source"] or
                       (source or "").rstrip("/").removesuffix(".git").casefold()==item["source"].casefold()]
            if len(summaries)==1:
                prior=summaries[0][:600]
        item["description"]=description or (prior if re.search("[가-힣]",prior) else
            (f"{item['name']} 저장소의 기능과 사용 조건을 확인할 도구 후보입니다." if item["repository"] else
             f"{item['name']}의 공식 출처와 기능을 확인할 도구 후보입니다."))
        checked_model_input(item["description"])
        catalog.put(con,"candidates",item)
        return {"agent":agent,"text":f"{item['name']}를 검토 후보에 보관했습니다.\n\n{item['description']}"}


def review_digest(actor, tool, action, revision):
    fields = [actor, tool, action]
    if revision:
        fields.append(revision)
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def handle(body, run):
    text=body.get("text","")
    if not isinstance(text,str) or not 1 <= len(text.strip()) <= 300:
        raise ValueError("도구 이름 하나와 작업을 입력하세요.")
    if re.search("미니\s*PC|원격|mini-pc",text,re.I):
        raise ValueError("도구를 관리할 호스트는 Mac입니다.")
    words=re.findall("비활성화|활성화|설치|제거|삭제",text)
    if len(words)!=1:
        raise ValueError("설치, 활성화, 비활성화, 제거 중 하나를 요청하세요.")
    keyword="제거" if words[0]=="삭제" else words[0]
    action=next(k for k,v in ACTIONS.items() if v==keyword)
    with catalog.database() as con:
        agent=catalog.get(con,"agents",catalog.system_agents(con)["도구"])
        revision = require_permission("tool_change", screen="도구", agent_id=agent["id"], con=con)
        entries=catalog.records(con,"tools")
        # Match a full catalog name even when followed by Korean postpositions.
        matches=[tool for tool in entries if re.search(r"(?<![\w-])"+re.escape(tool["name"])+r"(?:을|를|이|가|은|는)?(?![\w-])",text,re.I)]
        if len(matches)!=1:
            raise ValueError("등록한 도구의 정확한 이름 하나를 입력하세요.")
        tool=matches[0]
        digest=review_digest(agent["id"],tool,action,revision)
    if body.get("action") not in ("review","apply"):
        raise ValueError("먼저 도구 작업을 검토하세요.")
    # A free-form review is a proposal. Bind its literal wording as well as the
    # identified operation so approval of a different request cannot be replayed.
    command = re.escape(tool["name"])+r"(?:을|를)?\s+"+re.escape(words[0])+r"(?:해\s*(?:줘|주세요))?[.!]?"
    if not re.fullmatch(command, text.strip(), re.I):
        digest = hashlib.sha256((digest+"\0"+text.strip()).encode()).hexdigest()
    if body.get("action")=="apply":
        current = require_permission("tool_change", screen="도구", agent_id=agent["id"])
        if current != revision or body.get("review")!=digest:
            raise ValueError("도구 또는 요청이 변경되었습니다. 다시 검토하세요.")
        catalog.catalog_request("POST",["api","catalog","tools",tool["id"],"mac"],{"action":action},run)
        return {"message":tool["name"]+" "+keyword+" 완료"}
    return {"review":digest,"name":tool["name"],"operation":keyword,"agent":agent["name"],"host":"Mac"}
