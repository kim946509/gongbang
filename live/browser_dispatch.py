"""Open a fresh chat browser on owner intent and route only explicitly delegated work."""
import ipaddress
import re
from urllib.parse import unquote, urlsplit

import browser_rooms
from model_input import checked_model_input


URL = re.compile(r"""https?://(?:\[[a-z0-9:.%]+\]|[^\s<>"'`\[\]]+)[^\s<>"'`\[\]]*""",re.I)
DOMAIN = re.compile(r"""(?<![\w@./-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}(?::[0-9]+)?(?:/[^\s<>"'`\[\]]*)?(?![a-z0-9.-])""",re.I)
OPEN = re.compile(r"열어|열고|열어서|열어?\s*주|열자|띄워|보여\s*(?:줘|주)|방문해|이동해|접속(?:해|하[자고려]|할래|시켜|\s*부탁)|들어가|탐색해|둘러봐|확인해|"
                  r"\b(?:open|visit|navigate|browse|go to|bring up|check out)\b",re.I)
INSTAGRAM = re.compile(r"인스타(?:그램)?|\binstagram\b",re.I)
PUBLISH = re.compile(r"올려|올리(?:고\s*싶|자|려고)|게시해|게시하고\s*싶|업로드해|업로드\s*(?:해|준비|도와)|캡션.{0,10}(?:입력|작성해|넣어)|\b(?:publish|upload|post to)\b",re.I)
LOGIN = re.compile(r"(?:로그인|인증)\s*(?:해|하자|할래|하고\s*싶)|\b(?:log|sign)\s*in\b",re.I)
ADVICE = re.compile(r"(?:하는|여는|올리는|게시하는|접속하는|띄우는)\s*(?:법|방법)|(?:방법|차이|뜻)(?:을|를)?\s*(?:설명|알려)|"
                    r"\b(?:how (?:do|can) i|how to|explain how)\b|열지\s*마|열지\s*않|(?:열|접속|게시|업로드)하지\s*마|\b(?:do not|don't|never)\s+(?:open|visit|browse|upload|publish)",re.I)
READ = re.compile(r"읽어|요약|찾아|살펴|확인해|검토|탐색|비교|(?:내용|요점|핵심).{0,12}(?:알려|말해|설명)|\b(?:find|read|summarize|summarise|check|look for)\b",re.I)
BROWSER = re.compile(r"브라우저|웹페이지|\bbrowser\b",re.I)
PRIVATE_URL = re.compile(r"(?:[?&#;/](?:[^?&#;=/]*(?:token|password|passwd|secret|session|api[_-]?key|signature)|code|sig|key|auth|ticket|invite)\s*=)|"
                         r"[^\s/=?&]+@[^\s/=?&]+\.[\w-]+|\b(?:gh[pousr]_|sk-|eyJ)[\w.-]{10,}",re.I)


def target_url(raw):
    raw=re.sub(r"(?:으로|에서|에게|을|를|로|에)(?=$)","",raw.rstrip(".,!?;:)>}。，"))
    value=raw if "://" in raw else "https://"+raw
    try:
        address=urlsplit(value)
        host=(address.hostname or "").lower().rstrip(".")
        decoded=unquote(value)
        if (address.scheme!="https" or address.port not in (None,443) or address.username is not None
                or address.password is not None or not host or "\\" in value or len(value)>4096
                or any(not c.isprintable() or c.isspace() for c in value) or PRIVATE_URL.search(decoded)):
            raise ValueError
        checked_model_input(decoded)
        try:
            ip=ipaddress.ip_address(host)
        except ValueError:
            if "." not in host or host.endswith((".localhost",".local",".internal",".lan",".home",".test",".invalid")):
                raise ValueError
        else:
            if not ip.is_global or ip.is_multicast:raise ValueError
    except (ValueError,UnicodeError):
        raise ValueError("인증 정보가 없는 공개 HTTPS 주소를 입력해 주세요.") from None
    return value


def owner_text(question):
    # Pasted logs, quoted mails and code examples cannot designate a site or another acting employee.
    return re.sub(r"(?ms)^\s*[`~]{3}[^\n]*\n.*?(?:^\s*[`~]{3}[^\n]*$|\Z)|^\s*>[^\n]*$","",question)


def opening_intent(question):
    """Only the current owner message can supply an automatic destination."""
    if not isinstance(question,str):
        return None
    question=owner_text(question)
    if ADVICE.search(question):
        return None
    addresses=list(URL.finditer(question)) or [m for m in DOMAIN.finditer(question)
        if not m.group().split("/")[0].lower().endswith((".py",".js",".md",".css",".json",".yaml",".toml",".html",".txt"))]
    asked=OPEN.search(question)
    ig=INSTAGRAM.search(question)
    publish=bool(ig and PUBLISH.search(question))
    if addresses:
        standalone=question.strip(" \t\r\n<>()")==addresses[0].group()
        if not (standalone or asked or READ.search(question) or publish):
            return None
        if len(addresses)!=1:
            return ("","",False,False,False)
        item=addresses[0]
        url=target_url(item.group())
        text=(question[:item.start()]+"이 페이지"+question[item.end():]).strip()
        if publish and urlsplit(url).hostname not in {"instagram.com","www.instagram.com"}:
            return ("","",False,False,False)
    elif ig and (asked or publish or LOGIN.search(question)):
        url="https://www.instagram.com/"
        text=question
    elif BROWSER.search(question) and asked:
        return ("","",False,False,False)
    else:
        return None
    from browser_agent import SENSITIVE
    delegate=bool(READ.search(text) and not (publish or SENSITIVE.search(text)))
    return url,text,delegate,publish,bool(addresses)


def manager_route(question,session):
    from agent_permissions import REPRESENTATIVE,require_permission
    from browser_agent import CONTINUE
    from catalog_live import project_agents
    from manager_capabilities import project_index
    from manager_room import MANAGER,MANAGER_ENGINE,mentioned_projects

    representative=dict(id=REPRESENTATIVE,name=MANAGER,engine=MANAGER_ENGINE)
    previous=None
    if session is not None and CONTINUE.fullmatch(question.strip()):
        with session.lock:
            previous=session.paused_actor if session.paused_task else None
    project=None
    directive=DOMAIN.sub(" ",URL.sub(" ",owner_text(question)))
    directive=re.sub(r"\b(?:project\s+)?(?:agent|staff)\b","담당",directive,flags=re.I)
    addressed=re.search(r"담당|에이전트|직원",directive)
    if previous and previous!=REPRESENTATIVE or addressed:
        index=project_index()
        rows=index["projects"]
        if previous:
            project=next((a for a in project_agents(index) if a["id"]==previous),None)
            if not project:raise ValueError("이 작업을 맡았던 프로젝트 담당자가 더 이상 등록되어 있지 않습니다.")
        else:
            targets=mentioned_projects(directive,rows,addressed=True)
            if len(targets)>1:
                raise ValueError("브라우저를 조작할 프로젝트 담당자를 한 명 지정해 주세요.")
            if targets:
                host,name=next(iter(targets))
                project=next(a for a in project_agents(index) if (a["host"],a["project"])==(host,name))
            elif re.search(r"프로젝트\s*(?:개발\s*)?(?:담당|에이전트|직원)|(?:담당(?:자)?|직원|에이전트)(?:에게|한테|께)",directive):
                raise ValueError("현재 등록된 프로젝트 담당자의 이름을 확인하세요.")

    if not project:
        return representative,lambda op="browser.use":require_permission(op,agent_id=REPRESENTATIVE)
    def identity(row):
        return [row.get(k) for k in ("host","project","directory","repository","members","revision")]
    initial=next(identity(r) for r in rows if (r["host"],r["project"])==(project["host"],project["project"]))
    def authorize(op="browser.use"):
        require_permission("manager.delegate",agent_id=REPRESENTATIVE)
        current=project_index()
        if not any(identity(r)==initial for r in current["projects"]):
            raise ValueError("등록된 프로젝트가 변경되었습니다. 담당자를 다시 선택하세요.")
        actor=dict(agent_id=project["id"],screen=project["screen"],index=current)
        require_permission("project.consult",**actor)
        require_permission(op,**actor)
    return project,authorize


def browser_reply(kind, room_id, question, *, role=None, screen=None, db=None):
    from browser_agent import TAKEOVER,rememberable,run_turn

    key=(kind,room_id)
    session=browser_rooms.rooms.get(key)
    epoch=session.epoch if session else None
    intent=opening_intent(question)
    if not intent and (session is None or session.mode!="agent"):
        return None
    checked_model_input(question)
    from agent_permissions import require_permission
    from assistant_chat import ask,codex_reply
    from catalog_live import database,get,system_agents
    from research import codex_environment
    ident=role[6:] if role and role.startswith("agent/") else None
    manager_actor=None
    if kind=="manager":
        browser_rooms.member(None,kind,room_id)
        manager_actor,authorize=manager_route(question,session)
        name,engine=manager_actor["name"],manager_actor["engine"]
        def plan(instruction):
            authorize()
            return codex_reply(checked_model_input(instruction),codex_environment())
    elif ident or screen:
        with database() as con:
            if screen:ident=system_agents(con)[screen]
            actor=get(con,"agents",ident)
            if not actor:raise ValueError("선택한 에이전트를 확인하세요.")
        def authorize(op="browser.use"):
            require_permission("screen.consult" if screen else "chat.reply",screen=screen,agent_id=ident)
            require_permission(op,screen=screen,agent_id=ident)
        def plan(instruction):
            authorize()
            return ask(screen or "",checked_model_input(instruction),"",[],agent_id=None if screen else ident,
                       data_only=True)["text"]
        name,engine=actor["name"],actor["engine"]
    else:
        def authorize(op="browser.use"):
            from agent_permissions import personal_actor
            require_permission(op,agent_id=personal_actor(role or "일반"))
        def plan(instruction):
            authorize()
            return codex_reply(checked_model_input(instruction),codex_environment())
        name,engine=role or "일반","Codex CLI"
    def answer(text):
        result={"text":text,"agent":name,"engine":engine}
        if manager_actor:
            result["actorId"]=manager_actor["id"]
            if manager_actor.get("screen"):result["screen"]=manager_actor["screen"]
        return result

    lease=None
    if intent:
        url,question,delegate,publish,literal=intent
        if not url:return answer("열 사이트의 공개 HTTPS 주소를 하나 알려 주세요.")
        authorize()
        if session is None:
            if db is None and kind!="manager":raise ValueError("브라우저를 열 대화방을 확인할 수 없습니다.")
            session,lease=browser_rooms.open_from_chat(db,kind,room_id,url,authorize,delegate=delegate,
                resume=question if publish and rememberable(question) else None,
                actor_id=manager_actor["id"] if manager_actor else None)
            if session is None:return answer(TAKEOVER)
            if lease is None:
                if publish:
                    try:
                        authorize("browser.publish")
                    except ValueError:
                        return answer("Instagram을 열었습니다. 이 담당자의 게시 보조 권한이 꺼져 있습니다. 직접 조작하거나 에이전트 권한 설정에서 게시 보조를 허용해 주세요.")
                    return answer("Instagram을 열었습니다. 직접 로그인하고 게시물 또는 스토리 작성 화면에서 미디어를 선택하세요. 게시 보조를 맡기려면 제어를 넘긴 뒤 ‘이어서’라고 입력하세요.")
                return answer("이 대화의 브라우저에서 "+session.origin+" 사이트를 열었습니다.")
        elif session.mode!="agent":
            return answer("이 방의 브라우저는 직접 조작 중입니다. 열린 화면을 사용하거나, 에이전트에게 제어를 넘겨 주세요.")
        elif not publish and (literal or urlsplit(session.origin).hostname!=urlsplit(url).hostname):
            # Only a literal owner direction may navigate this existing room, under its original grant.
            lease=browser_rooms.claim(kind,room_id,expected=session,epoch=epoch)
            if lease is None:return answer(TAKEOVER)
            with session.lock:
                if not lease.valid():return answer(TAKEOVER)
                authorize()
                session.rpc("open",url=url)
                if not lease.valid():return answer(TAKEOVER)
                if not delegate:
                    session.control("owner")
                    return answer("이 대화의 브라우저에서 "+session.origin+" 사이트를 열었습니다.")
        elif urlsplit(session.origin).hostname!=urlsplit(url).hostname:
            return answer("이 방에 이미 다른 사이트가 열려 있습니다. 브라우저에서 Instagram을 열어 주세요.")
        elif not delegate and not publish:
            return answer("이 방에 브라우저가 이미 열려 있습니다. 열린 화면에서 주소를 확인해 주세요.")
    if lease is None:
        lease=browser_rooms.claim(kind,room_id,expected=session,epoch=epoch)
        if lease is None:return answer(TAKEOVER)
    lease.actor_id=manager_actor["id"] if manager_actor else None
    text=run_turn(kind,room_id,question,plan,authorize=authorize,lease=lease)
    return answer(text) if text is not None else None
