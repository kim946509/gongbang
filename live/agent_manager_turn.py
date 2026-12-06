"""Chat proposals from the fixed agent catalog manager. Each receipt belongs to one room."""
import hashlib
import json
import re
import time
import uuid

import catalog_live as catalog
from agent_permissions import REPRESENTATIVE, _permissions, require_permission
from model_input import checked_model_input

SCREEN="에이전트"
TABLE="agent_chat_proposals"
CONFIRM=re.compile(r"(?:응|네|예|좋아|확인|승인|그래|그대로|추갛새줘|(?:그대로\s*)?(?:추가|생성|등록|저장|적용|수정|변경)(?:해\s*(?:줘|주세요)|하세요))"
                   r"(?:[,. ]+(?:그대로\s*)?(?:추가|생성|등록|저장|적용|수정|변경)해\s*(?:줘|주세요))?[.!]?",re.I)
CANCEL=re.compile(r"(?:아니|아니요|됐어|취소(?:해\s*(?:줘|주세요))?|그만)[.!]?")
CREATE=re.compile(r"(?:에이전트|담당자)[을를]?\s*(?:하나|한\s*명|새로)?\s*(?:추가|생성|등록|만들)(?:해\s*(?:줘|주세요)|어\s*(?:줘|주세요)|해주세요|하세요)")
EDIT=re.compile(r"(?:역할|담당\s*업무|설명)[을를은는]?[^\n]{0,500}?(?:수정해|변경해|바꿔)\s*(?:줘|주세요)")
TOPIC_CHANGE=re.compile(r"말고|대신|다른\s*(?:담당|이름|에이전트|역할)|바꾸|바꿔|변경해|수정해|권한.{0,15}(?:켜|꺼|빼|추가해|부여해)|추가하지|만들지")
SOCIAL_DUTY="인스타그램 게시물·스토리 초안을 작성하고, 사용자가 맡긴 브라우저에서 업로드 준비를 돕습니다. 게시 전 사용자가 대상을 확인하고 승인합니다."
TTL=1800


def permission(action,con,manager=False):
    delegation=require_permission("manager.delegate",agent_id=REPRESENTATIVE,con=con) if manager else None
    actor=catalog.system_agents(con)[SCREEN]
    require_permission("screen.consult",screen=SCREEN,agent_id=actor,con=con)
    revision=require_permission(action,screen=SCREEN,agent_id=actor,con=con)
    return actor,revision,delegation


def digest(doc):
    return hashlib.sha256(json.dumps(doc,sort_keys=True).encode()).hexdigest()


def proposed_name_duty(question):
    fields=re.search(r"(?:에이전트\s*)?이름\s*[:：]\s*([^\n,;]{1,80}?)\s*(?:[,;\n]|\s)\s*역할\s*[:：]\s*(.{1,600})",question,re.S)
    if fields:
        name=fields[1].strip(' “”"\'')
        duty=re.sub(r"\s*[,.。]?\s*(?:에이전트\s*)?(?:추가|등록|생성)해\s*(?:줘|주세요)[.!]?\s*$","",fields[2]).strip()
        explicit=(re.fullmatch(r"(?:새\s*)?(?:대화\s*)?에이전트(?:를)?\s*(?:하나\s*)?(?:추가|등록|생성)해\s*(?:줘|주세요)[.!]?\s*",question[:fields.start()]) or
                  (fields.start()==0 and CREATE.search(fields[2]) and CREATE.search(fields[2]).end()>=len(fields[2].rstrip(".! "))))
        return name,duty,bool(explicit)
    if "인스타그램" in question and ("스토리" in question or "게시물" in question):
        return "인스타그램 도우미",SOCIAL_DUTY,False
    # Only the assigned engine may summarize the owner's request. It proposes two
    # display fields; the server chooses the identity, type, credentials and rights.
    from assistant_chat import ask
    result=ask(SCREEN,"사용자가 원하는 새 에이전트의 한국어 이름과 역할을 제안하세요. 이름과 역할을 담은 "
               'JSON {"name":"...","duty":"..."}만 답하세요. 다른 설정이나 권한을 만들지 마세요.',
               json.dumps({"요청":question},ensure_ascii=False),[],data_only=True)
    try:
        value=json.loads(result["text"])
        if isinstance(value,dict) and set(value)=={"name","duty"}:
            return value["name"],value["duty"],False
    except (KeyError,TypeError,ValueError):
        pass
    raise ValueError("등록할 에이전트의 이름과 역할을 입력해 주세요.")


def engine_for(question):
    return next((e for e in ("Codex CLI","Claude Code","Hermes") if e.casefold() in question.casefold()),"Codex CLI")

def requests_publish(question):
    if not re.search(r"인스타(?:그램)?|\bInstagram\b", question, re.I):
        return False
    if not re.search(r"게시|업로드|올리|올려|browser\.publish", question, re.I):
        return False
    if re.search(r"(?:권한|게시|업로드).{0,24}(?:금지|제외|빼|끄|꺼|말고|주지|하지\s*마|안\s*줘|필요\s*없)", question):
        return False
    return bool(re.search(r"(?:모든|전체|게시(?:\s*보조)?|업로드(?:\s*보조)?)\s*권한|browser\.publish",question,re.I))


def browser_comment(question):
    return bool(len(question)<=400 and not TOPIC_CHANGE.search(question) and
                re.search(r"브라우저|browser",question,re.I) and
                re.search(r"업로드|올리|올릴|게시|스토리|인스타",question,re.I))


def handle(session,question,history,*,manager=False):
    if not isinstance(session,str) or not session or not isinstance(question,str):
        return None
    question=question.strip()
    key=hashlib.sha256((("manager/" if manager else "")+session).encode()).hexdigest()
    confirm=bool(CONFIRM.fullmatch(question))
    browser_follow=browser_comment(question)
    creation=bool(CREATE.search(question))
    edit=EDIT.search(question)
    with catalog.database() as con:
        pending=catalog.get(con,TABLE,key)
        if pending and pending["expires"]<time.time():
            con.execute("DELETE FROM records WHERE section=? AND id=?",(TABLE,key))
            pending=None
        if pending and CANCEL.fullmatch(question):
            con.execute("DELETE FROM records WHERE section=? AND id=?",(TABLE,key))
            return {"agent":catalog.get(con,"agents",catalog.system_agents(con)[SCREEN])["name"],"text":"에이전트 변경 요청을 취소했습니다."}
        related=(pending and not (creation or edit or TOPIC_CHANGE.search(question)) and
                 (pending["name"] in question or
                  bool(re.search(r"(?:권한|실행기|계정|역할|담당\s*업무).{0,50}(?:뭐|무엇|어떤|어떻게|인가|죠|나요|\?)",question))))
        if not (confirm or browser_follow or creation or edit or related):
            if pending:
                con.execute("DELETE FROM records WHERE section=? AND id=?",(TABLE,key))
            return None
        if pending and not (creation or edit) and (confirm or browser_follow or related):
            actor,revision,delegation=permission(pending["action"],con,manager)
            responder=catalog.get(con,"agents",actor)["name"]
            if (actor,revision,delegation)!=(pending["actor"],pending["revision"],pending.get("delegation")):
                raise ValueError("담당자나 권한이 변경되었습니다. 새로 요청해 주세요.")
            if browser_follow and not ("인스타" in pending["duty"] or "인스타" in pending["name"] or "브라우저" in pending["duty"]):
                con.execute("DELETE FROM records WHERE section=? AND id=?",(TABLE,key))
                return None
            if pending.get("applied"):
                return {"agent":responder,"text":receipt(pending)}
            if browser_follow or related:
                text=review(pending)
                if browser_follow:
                    text="브라우저를 맡기면 선택한 미디어로 게시를 준비할 수 있습니다. 게시 직전에 직접 확인합니다.\n\n"+text
                return {"agent":responder,"text":text}
            apply(con,pending)
            return {"agent":responder,"text":receipt(pending)}
        if pending and (creation or edit):
            con.execute("DELETE FROM records WHERE section=? AND id=?",(TABLE,key))
    if not (creation or edit) and (confirm or browser_follow):
        # Old conversations predate the receipt table. Use only consecutive user
        # requests, never a name, permission, or role written by an assistant.
        original=None
        for role,text in reversed((history or [])[-8:]):
            if role!="user":continue
            if CREATE.search(text):original=text
            elif browser_comment(text) or CONFIRM.fullmatch(text.strip()):continue
            break
        if not original:return None
        question,creation,edit=original,True,None
    checked_model_input(question)
    action="create_agent" if creation else "update_agent_duty"
    with catalog.database() as con:
        actor,revision,delegation=permission(action,con,manager)
        responder=catalog.get(con,"agents",actor)["name"]
    if creation:
        if "작업 에이전트" in question:
            return {"agent":responder,"text":"작업 에이전트는 에이전트 화면의 추가 메뉴에서 등록해 주세요. 이 대화에서는 대화 에이전트를 등록할 수 있습니다."}
        name,duty,direct=proposed_name_duty(question)
        if not all(isinstance(s,str) and s.strip() and len(s)<=n for s,n in ((name,120),(duty,600))):
            raise ValueError("에이전트 이름과 역할을 다시 확인하세요.")
        if not all(c.isprintable() for c in name):
            raise ValueError("에이전트 이름을 한 줄로 입력하세요.")
        checked_model_input(name+" "+duty)
        proposal=dict(target=uuid.uuid4().hex,name=name.strip(),duty=duty.strip(),engine=engine_for(question),
                      type="dialogue",publish=requests_publish(question),prior=None)
    with catalog.database() as con:
        if permission(action,con,manager)!=(actor,revision,delegation):
            raise ValueError("담당자나 권한이 변경되었습니다. 새로 요청해 주세요.")
        if not creation:
            agents=[a for a in catalog.records(con,"agents") if re.search(
                r"(?<![가-힣\w-])"+re.escape(a["name"])+r"(?=\s|['\"’”]|[의를은는]|$)",question[:edit.start()])]
            if len(agents)!=1:
                return {"agent":responder,"text":"수정할 에이전트의 등록 이름과 새 역할을 알려 주세요."}
            agent=agents[0]
            if agent["id"] in catalog.system_agents(con).values():
                raise ValueError("화면에 고정된 에이전트의 역할은 수정할 수 없습니다.")
            duty=re.sub(r"^(?:역할|담당\s*업무|설명)[을를은는]?\s*[:：]?\s*","",edit[0])
            duty=re.sub(r"(?:으?로\s*)?(?:수정해|변경해|바꿔)\s*(?:줘|주세요)$","",duty).strip(' “”"\'')
            if not duty:
                return {"agent":responder,"text":"새 역할에 넣을 업무 설명을 알려 주세요."}
            proposal=dict(target=agent["id"],name=agent["name"],duty=duty,engine=agent["engine"],type=agent["type"],prior=digest(agent))
            direct=False
        proposal.update(id=key,action=action,actor=actor,revision=revision,delegation=delegation,expires=time.time()+TTL)
        if creation and matching(con,proposal["name"]):
            old=matching(con,proposal["name"])
            if len(old)==1 and old[0]["duty"]==proposal["duty"] and old[0]["engine"]==proposal["engine"] and old[0]["type"]==proposal["type"]:
                return {"agent":responder,"text":f"{proposal['name']} 에이전트는 같은 역할로 이미 등록되어 있습니다."}
            raise ValueError("같은 이름의 에이전트가 있습니다. 다른 이름을 지정하거나 역할 수정을 요청하세요.")
        if direct and not proposal.get("publish") and not (confirm or browser_follow):
            apply(con,proposal)
            return {"agent":responder,"text":receipt(proposal)}
        catalog.put(con,TABLE,proposal)
        return {"agent":responder,"text":review(proposal)}


def matching(con,name):
    return [a for a in catalog.records(con,"agents") if a["name"].casefold()==name.casefold()]


def apply(con,p):
    if p["action"]=="create_agent":
        if matching(con,p["name"]):
            raise ValueError("같은 이름의 에이전트가 생겼습니다. 다시 확인해 주세요.")
        doc=catalog.new_agent(p["name"],p["duty"],p["type"],p["engine"],p["target"])
    else:
        old=catalog.get(con,"agents",p["target"])
        if not old or digest(old)!=p["prior"]:
            raise ValueError("에이전트 설정이 변경되었습니다. 새로 요청해 주세요.")
        doc=dict(old,duty=p["duty"])
    catalog.edit_record(con,"agents",p["target"],doc)
    if p["action"]=="create_agent" and p.get("publish"):
        _permissions(con,p["target"],dict(id="browser.publish",enabled=True,revision=0),None)
    catalog.put(con,TABLE,dict(p,applied=True))


def review(p):
    action="추가" if p["action"]=="create_agent" else "역할 변경"
    kind="대화" if p["type"]=="dialogue" else "작업"
    return (f"{p['name']} · {kind} 에이전트 · {p['engine']}\n\n{p['duty']}\n\n"
            +("기본 실행기 계정을 사용합니다. " if p["action"]=="create_agent" else "")
            +("Instagram 게시 보조 권한을 켭니다. 최종 게시 시 브라우저에서 직접 승인합니다.\n\n" if p.get("publish") else "")
            +f"이대로 {action}할까요?")


def receipt(p):
    return f"{p['name']} 에이전트를 추가했습니다." if p["action"]=="create_agent" else f"{p['name']} 에이전트의 역할을 변경했습니다."
