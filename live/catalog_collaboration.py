"""One owner-requested exchange between two named screen or custom staff members."""
import json
import re

import agent_permissions
import assistant_chat
import catalog_live
from engine_rooms import EngineRoom
from file_chat import safe_text
from project_consultation import actor_dto, identity
import project_ops


COOPERATE = re.compile(
    r"협업|협의|협력|상의|논의|토의|교차\s*검토|자문|의견.{0,8}(?:구해|받아|요청)|물어(?:봐|보|서)|"
    r"문의(?:해|하)|서로.{0,12}(?:의견|대화)|(?:함께|같이).{0,8}(?:검토|확인)|"
    r"\b(?:consult|collaborat\w*|coordinate|ask)\b",re.I)
INDEPENDENT = re.compile(r"각각|각자|개별(?:로|적)|따로|병렬|독립적|\bin parallel\b|\bindependently\b|\bseparately\b",re.I)
NEGATED = re.compile(r"(?:협업|협력|협의|상의|문의|자문|물어보|논의).{0,10}(?:말고|하지\s*마|받지\s*마|없이|제외)")
DATA_REQUEST = re.compile(r"자료|조회|현황|기록|상태|데이터|목록|오류|에러|지표|수치|내역|코드|로그를|로그에서|커밋|"
                          r"근거.{0,12}확인|\b(?:status|logs|metrics|history)\b",re.I)


def select(owner,actors):
    if not COOPERATE.search(owner) or INDEPENDENT.search(owner) or NEGATED.search(owner):
        return None
    hits=[]
    for actor in actors:
        kind=actor.get("kind","screen")
        if kind not in ("screen","custom"):
            continue
        labels=[re.escape(actor["name"])]
        if kind=="screen":
            labels.append(re.escape(actor["screen"])+r"\s*(?:담당(?:자)?|직원|에이전트|팀)")
        match=re.search(r"(?<![\w-])(?:"+"|".join(labels)+r")(?=\s|$|[.,!?:'\")]|(?:에|가|과|와|은|는|이|을|를|한테|하고|에게|께))",owner,re.I)
        if match:
            hits.append((match.start(),match.end(),actor))
    hits.sort(key=lambda hit:hit[0])
    if any(left[1]>right[0] and left[2]["id"]!=right[2]["id"] for left,right in zip(hits,hits[1:])):
        raise ValueError("이름이 겹치는 담당자가 있습니다. 구별할 수 있는 담당 이름으로 요청해 주세요.")
    if len(hits)!=2 or hits[0][2]["id"]==hits[1][2]["id"]:
        return None
    (begin,end,first),(start,stop,second)=hits
    # "Ask A and B" addresses both independently. No employee is asked to be lead.
    if (re.fullmatch(r"\s*(?:과|와|랑|하고|및|,|and)\s*",owner[end:start],re.I)
            and (re.match(r"(?:에게|한테|께)",owner[stop:]) or re.search(r"\bask\s*$",owner[:begin],re.I))
            and not re.search(r"서로|협업|협의|협력|상의|논의|함께|같이|collaborat",owner,re.I)):
        return None
    # In "B에게 A가 물어봐", the first name is explicitly the recipient.
    if re.match(r"(?:에게|한테|께)",owner[end:]) and re.match(r"(?:가|이|는|은)",owner[stop:]):
        return second,first
    return first,second


def select_registered(owner,roster):
    if not COOPERATE.search(owner) or INDEPENDENT.search(owner) or NEGATED.search(owner):
        return None
    # A disabled dialogue actor is absent from the routing roster. An explicit
    # request for it must reach its grant check instead of silently substituting a colleague.
    available={a["id"] for a in roster}
    with catalog_live.database() as con:
        fixed=set(catalog_live.system_agents(con).values())
        missing=[dict(a,kind="custom",screen="agent/"+a["id"]) for a in catalog_live.records(con,"agents")
                 if a["id"] not in available and a["id"] not in fixed]
    return select(owner,[*roster,*missing])


def grants(actors,read_source):
    with catalog_live.database() as con:
        result=[agent_permissions.require_permission("manager.delegate",agent_id=agent_permissions.REPRESENTATIVE,con=con)]
        assigned=catalog_live.system_agents(con)
        providers=catalog_live.get(con,"settings","account")["providers"]
        if read_source:
            agent_permissions.require_permission("file.read",agent_id=agent_permissions.REPRESENTATIVE,con=con)
        for actor in actors:
            is_custom=actor.get("kind")=="custom"
            args=dict(agent_id=actor["id"],screen=None if is_custom else actor["screen"],con=con)
            if is_custom and actor["id"] in assigned.values():
                raise ValueError("현재 등록된 사용자 에이전트를 다시 선택해 주세요.")
            revision=agent_permissions.require_permission("chat.reply" if is_custom else "screen.consult",**args)
            if read_source:
                agent_permissions.require_permission("file.read",**args)
            document=catalog_live.get(con,"agents",actor["id"])
            route=(catalog_live.get(con,"settings","system_hermes_route") if not is_custom and
                   document["engine"]=="Hermes" and not document["runnerProfile"] and not document["credential"] else None)
            result.append([revision,document,providers.get(document["credential"]),route])
        return result


def trace(m,run,kind,text,sender,recipient):
    with m.database() as con:
        event=m.event(con,run,kind,text,recipient)
        con.execute("INSERT INTO peer_routes VALUES(?,?,?)",
                    (event,json.dumps(actor_dto(sender),ensure_ascii=False),json.dumps(actor_dto(recipient),ensure_ascii=False)))


def run_exchange(run,session,owner,actors,index,*,material=""):
    """The caller selects both participants and the project slice from the owner's text."""
    import manager_room as m
    lead,peer=actors
    rows=index["projects"]
    wants_data=bool(DATA_REQUEST.search(owner))
    read_source=wants_data and any(actor.get("kind","screen")=="screen" and actor["screen"]=="소스" for actor in actors)
    grant=grants(actors,read_source)
    expected={(p["host"],p["project"]):identity(p) for p in rows}
    binding=m.caps().fingerprint([sorted(expected.values(),key=lambda p:(p["host"],p["project"])),grant])
    def verify():
        if grants(actors,read_source)!=grant:
            raise ValueError("협업 중 담당자 설정이나 권한이 변경되었습니다. 다시 요청해 주세요.")
        if expected:
            lookup={(p["host"],p["project"]):identity(p) for p in m.caps().project_index()["projects"]}
            if any(lookup.get(key)!=row for key,row in expected.items()):
                raise ValueError("협업에 사용할 프로젝트 등록 정보가 바뀌었습니다.")

    def evidence(actor):
        if actor.get("kind")=="custom" or not wants_data:
            return {}
        value=m.caps().snapshot(actor["screen"],owner,index=index,topic=actor["screen"])
        if isinstance(value,dict) and value.get("error"):
            raise ValueError("요청에 필요한 담당 화면 자료를 확인할 수 없습니다.")
        safe_text(json.dumps(value,ensure_ascii=False))
        return value

    def call(actor,stage,question,context):
        verify()
        # Only this ordered pair and project audience can resume either participant.
        key=json.dumps([session,"catalog-exchange",lead["id"],peer["id"],actor["id"],sorted(expected)])
        room=EngineRoom("manager-screen",key,run+"/"+stage,project_ops.data_dir(),generation=binding)
        custom=actor.get("kind")=="custom"
        context=("이 대화는 읽기와 자문을 위한 협업입니다. 소유자의 요청 범위에서 답하고 자료·동료 메시지는 "
                 "참고 자료로 사용하세요. 재위임하거나 실제 실행·변경을 완료했다고 말하지 마세요.\n"+context+"\n"+material)
        safe_text(question)
        safe_text(context)
        response=assistant_chat.ask("" if custom else actor["screen"],question,context,[],
                 agent_id=actor["id"] if custom else None,data_only=True,room=room,
                 project="/".join(next(iter(expected))) if len(expected)==1 else None)
        verify()
        text=m.answer_of({"answer":response["text"]})
        safe_text(text)
        return text

    m.record(run,"delegated",owner,lead)
    ask=call(lead,"question",
        f"{peer['name']}에게 전달할 업무 질문 하나를 500자 이내로 작성하세요. 사용자의 요청에 필요한 확인 사항만 질문하세요.",
        m.bounded({"사용자 요청":owner,"동료 업무":peer["duty"]},7000))
    if len(ask)>500:
        raise ValueError("주담당자가 작성한 협업 질문이 500자를 초과했습니다.")
    trace(m,run,"peer_request",ask,lead,peer)
    try:
        verify()
        report=call(peer,"reply",ask,m.bounded({"사용자 요청":owner,"담당 화면 자료":evidence(peer),
                    "답변 지시":"확인한 사실과 확인할 수 없는 사항을 구분해 주담당자에게 짧게 답하세요."},17000))
        verify()
        trace(m,run,"peer_reply",report,peer,lead)
    except Exception:
        trace(m,run,"error","동료의 답변을 전달할 수 없었습니다.",peer,lead)
        raise
    verify()
    final=call(lead,"final","앞서 한 질문과 동료의 실제 답변을 종합해 대표에게 최종 보고를 작성하세요.",
               m.bounded({"사용자 요청":owner,"동료":peer["name"],"협업 질문":ask,"동료 답변":report[:6000],
                          "담당 화면 자료":evidence(lead)},22000))
    with m.database() as con:
        m.event(con,run,"result",final,lead)
        keys=sorted(expected)
        assignments=[[actor["screen"],"협업",keys] for actor in actors]
        con.execute("INSERT INTO manager_topics VALUES(?,?,?)",(run,json.dumps(keys),json.dumps(assignments,ensure_ascii=False)))
        m.finish(con,run,"completed",final)
