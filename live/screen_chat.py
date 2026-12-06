"""Persistent conversations for each project/screen. The model process can be ephemeral."""
from contextlib import ExitStack, closing, contextmanager
from functools import partial
import fcntl
import hashlib
import json
from pathlib import Path
import re
from threading import Thread
import time
import uuid

from model_input import checked_model_input


def initialize(con):
    con.execute("""CREATE TABLE IF NOT EXISTS screen_sessions(
        id TEXT PRIMARY KEY, scope TEXT NOT NULL, title TEXT NOT NULL, updated INTEGER NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS screen_session_list ON screen_sessions(scope,updated DESC)")
    con.execute("CREATE TABLE IF NOT EXISTS screen_current(scope TEXT PRIMARY KEY, session TEXT NOT NULL)")
    con.execute("""CREATE TABLE IF NOT EXISTS screen_requests(
        scope TEXT NOT NULL, token TEXT NOT NULL, session TEXT NOT NULL, digest TEXT NOT NULL,
        answer_id INTEGER, agent TEXT, PRIMARY KEY(scope,token))""")
    columns = {row[1] for row in con.execute("PRAGMA table_info(screen_requests)")}
    for column, kind in (("user_id", "INTEGER"), ("context", "TEXT"), ("error", "TEXT"), ("engine", "TEXT"), ("extras", "TEXT")):
        if column not in columns:
            con.execute(f"ALTER TABLE screen_requests ADD COLUMN {column} {kind}")
    con.execute("CREATE INDEX IF NOT EXISTS screen_request_turn ON screen_requests(session,user_id DESC)")
    con.execute("CREATE INDEX IF NOT EXISTS screen_request_answer ON screen_requests(session,answer_id)")
    con.execute("CREATE INDEX IF NOT EXISTS messages_chat_id ON messages(chat,id)")


def select_current(con, scope, session):
    con.execute("INSERT OR REPLACE INTO screen_current(scope,session) VALUES(?,?)",(scope,session))


def start(con, scope, session=None, title="새 대화"):
    session = session or "screen-" + uuid.uuid4().hex
    con.execute("INSERT INTO screen_sessions VALUES(?,?,?,?)",(session,scope,title,time.time_ns()))
    select_current(con,scope,session)
    return session


def active_session(con, scope):
    row = con.execute("SELECT session FROM screen_current WHERE scope=?", (scope,)).fetchone()
    if row:
        return row[0]
    # Older gateways used the scope hash itself as the messages.chat key. Adopt it in place.
    old = con.execute("SELECT body FROM messages WHERE chat=? ORDER BY id LIMIT 1",(scope,)).fetchone()
    if old:
        return start(con,scope,scope,old[0][:45].strip() or "이전 대화")
    return None


def session_list(con, scope, active):
    rows = con.execute("SELECT id,title FROM screen_sessions WHERE scope=? ORDER BY updated DESC,id",(scope,))
    return {"active":active,"sessions":[{"id":session,"title":title} for session,title in rows]}


def check_member(con, scope, session):
    if not isinstance(session,str) or not con.execute(
        "SELECT 1 FROM screen_sessions WHERE scope=? AND id=?", (scope,session)
    ).fetchone():
        raise ValueError("이 화면의 대화 목록에서 다시 선택하세요.")


def acquire(directory, session):
    # The descriptor can be transferred from the HTTP request to its worker.
    directory.mkdir(mode=0o700, exist_ok=True)
    lock = (directory / session).open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        lock.close()
        raise
    return lock


@contextmanager
def sending(directory, session):
    try:
        lock = acquire(directory, session)
    except BlockingIOError as exc:
        raise ValueError("이 대화의 답변을 작성 중입니다. 잠시 후 다시 보내세요.") from exc
    with lock:
        yield


INTERRUPTED = "공방이 재시작되어 답변 작성이 중단되었습니다. 다시 시도해 주세요."


def latest(con, directory, session):
    row = con.execute("""SELECT r.token, m.body, r.answer_id, r.error,r.extras FROM screen_requests r
        JOIN messages m ON m.id=r.user_id AND m.chat=r.session
        WHERE r.session=? ORDER BY r.user_id DESC LIMIT 1""", (session,)).fetchone()
    if not row or row[2] is not None:
        return None, None
    token, question, _, error, raw = row
    extras=json.loads(raw or "{}")
    if error is None:
        try:
            lock = acquire(directory, session)
        except BlockingIOError:
            return {"requestId":token, "text":question,**extras}, None
        # All acceptance and recovery decisions hold the database writer lock. An
        # unfinished turn without its OS lock has no worker that can complete it.
        with lock:
            error = INTERRUPTED
            con.execute("UPDATE screen_requests SET error=? WHERE session=? AND token=?", (error, session, token))
    return None, {"requestId":token, "text":question, "error":error,**extras}


def message_rows(con,session):
    rows = con.execute("""SELECT m.role,m.body,r.token,q.extras FROM messages m LEFT JOIN screen_requests r
        ON r.session=m.chat AND r.answer_id=m.id LEFT JOIN screen_requests q
        ON q.session=m.chat AND q.user_id=m.id WHERE m.chat=? ORDER BY m.id""", (session,))
    messages, answers = [], []
    for role, text, token, raw in rows:
        if token is not None:
            answers.append({"requestId":token, "index":len(messages)})
        messages.append((role,text,json.loads(raw)) if raw else (role,text))
    return messages,answers


def snapshot(con, directory, session):
    pending, failure = latest(con, directory, session)
    messages,answers=message_rows(con,session)
    result={"session":session,"messages":messages,"answers":answers,"pending":pending,"failure":failure}
    extras=[dict(index=i,**m[2]) for i,m in enumerate(messages) if len(m)>2]
    if extras:
        result["messageExtras"]=extras
    return result


def mark_failed(db, lease, key, token, error):
    with closing(db()) as con, con:
        con.execute("UPDATE screen_requests SET error=? WHERE scope=? AND token=? AND answer_id IS NULL",
                    (error, key, token))
        lease.close()


def finish(db, ask, lease, key, token, session, screen, question, context, history, extras=None,project=None):
    with lease:
        try:
            if extras:
                import chat_extras
                from catalog_live import database,get,system_agents
                from agent_permissions import require_permission
                with database() as catalog:
                    ident=system_agents(catalog)[screen]
                    require_permission("screen.consult",screen=screen,agent_id=ident,con=catalog)
                    actor=get(catalog,"agents",ident)
                def assigned(q,material):
                    evidence=material[:39000]
                    current=context[:max(0,40000-len(evidence)-2)]
                    return ask(screen,q,"\n\n".join(filter(None,[current,evidence])),history)
                result=chat_extras.answer("screen",session,token,question,extras,assigned,
                        default_actor=dict(id=ident,name=actor["name"],engine=actor["engine"],kind="screen",screen=screen))
                if not isinstance(result,dict) or not result.get("text"):
                    raise ValueError("태그·첨부 요청의 답변을 받지 못했습니다.")
            else:
                from file_chat import handle as file_operation
                result=file_operation("screen",session,question,history,screen=screen,project=project)
            from directory_chat import handle as directory_operation, intent as directory_intent
            registration_checked=False
            if result is None and directory_intent(question):
                if screen=="프로젝트":
                    from project_registration import handle as register
                    registration_checked=True
                    result=register("screen",session,token,question,history=history)
                if result is None:
                    result=directory_operation("screen",question,history,screen=screen)
            if result is None:
                from browser_dispatch import browser_reply
                result = browser_reply('screen',session,question,screen=screen,db=db)
            if result is None and screen in ('도구','프로젝트','테스트'):
                from screen_operations import handle as operation
                result=operation(screen,session,question,history,project)
            if result is None and screen == '에이전트':
                from agent_manager_turn import handle
                result=handle(session,question,history)
            elif result is None and screen == '프로젝트' and not registration_checked:
                from project_registration import handle
                result = handle('screen', session, token, question, history=history)
            elif result is None and screen == '도구':
                from tool_assistant import candidate_turn
                result = candidate_turn(question)
            if result is None:
                result = ask(screen, question, context, history)
            if not isinstance(result.get("text"), str) or not result["text"].strip():
                raise ValueError("에이전트가 빈 응답을 반환했습니다.")
            agent = result["agent"]
        except Exception as exc:
            # Only the runner's user-facing validation errors are safe to persist.
            error = str(exc)[:1000] if isinstance(exc, ValueError) and str(exc) else "답변 작성에 실패했습니다. 다시 시도해 주세요."
            mark_failed(db, lease, key, token, error)
            return None, error
        with closing(db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            answer = con.execute("INSERT INTO messages(chat,role,body) VALUES(?,'assistant',?)",
                                 (session, result["text"]))
            con.execute("UPDATE screen_requests SET answer_id=?,agent=?,engine=?,context=NULL WHERE scope=? AND token=?",
                        (answer.lastrowid, agent, result.get("engine"), key, token))
            con.execute("UPDATE screen_sessions SET updated=? WHERE id=?", (time.time_ns(), session))
            # Once completion is visible to a subsequent sender, its lease must be free.
            lease.close()
        return dict(result, session=session), None


def accept(con, leases, directory, body, key, active, session):
    question, context = body.get("text"), body.get("context","")
    if not isinstance(question,str) or not question.strip() or len(question)>10000:
        raise ValueError("질문은 1~10000자로 입력하세요.")
    if not isinstance(context,str) or len(context)>40000:
        raise ValueError("화면 자료의 크기를 줄여주세요.")
    token = body.get("requestId",uuid.uuid4().hex)
    if not isinstance(token,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",token):
        raise ValueError("메시지 식별자를 확인하세요.")
    digest = hashlib.sha256(question.encode()).hexdigest()
    prior = con.execute("""SELECT session,digest,user_id,answer_id,agent,engine,context,extras FROM screen_requests
        WHERE scope=? AND token=?""",(key,token)).fetchone()
    has_fields=any(k in body for k in ("mentions","attachmentIds"))
    extras=json.loads(prior[7] or "{}") if prior else {}
    if prior:
        if has_fields:
            from chat_extras import matches
        if prior[1]!=digest or (session and session!=prior[0]) or (has_fields and not matches(extras,body)):
            raise ValueError("이미 다른 메시지에 사용된 식별자입니다.")
        session = prior[0]
    elif session is None:
        # An explicit null denotes a new topic opened by a tab with no session yet.
        session = (active if "session" not in body else None) or start(con,key)

    sync = body.get("action", "send") == "send"
    receipt = {"session":session,"status":"pending","requestId":token}
    if prior and prior[3] is not None:
        if sync:
            answer = con.execute("SELECT body FROM messages WHERE chat=? AND id=?", (session,prior[3])).fetchone()
            result = {"session":session,"text":answer[0],"agent":prior[4]}
            if prior[5] is not None:
                result["engine"] = prior[5]
            return result, None
        return dict(receipt,status="completed"), None

    pending, failure = latest(con, directory, session)
    user_id = prior[2] if prior else None
    if pending and token == pending["requestId"] and not sync:
        return receipt, None
    if user_id is not None and not sync and body.get("retry") is not True:
        return dict(receipt,status="error"), None
    if pending:
        raise ValueError("이 대화의 답변을 작성 중입니다. 잠시 후 다시 보내세요.")
    if user_id is not None:
        if not failure or failure["requestId"] != token:
            raise ValueError("가장 최근에 실패한 질문만 다시 시도할 수 있습니다.")
        context = prior[6]
    checked_model_input(question)
    checked_model_input(context or "")
    if has_fields and not prior:
        from chat_extras import parse
        extras=parse(body)
        if extras:
            from agent_permissions import require_permission
            require_permission("screen.consult",screen=body["screen"])
    leases.enter_context(sending(directory, session))
    if user_id is None:
        first = not con.execute("SELECT 1 FROM messages WHERE chat=? LIMIT 1", (session,)).fetchone()
        user_id = con.execute("INSERT INTO messages(chat,role,body) VALUES(?,'user',?)",
                              (session, question)).lastrowid
        if first:
            con.execute("UPDATE screen_sessions SET title=? WHERE id=?", (" ".join(question.split())[:45],session))
    if prior:
        con.execute("UPDATE screen_requests SET user_id=?,context=?,error=NULL WHERE scope=? AND token=?",
                    (user_id, context, key, token))
    else:
        con.execute("INSERT INTO screen_requests(scope,token,session,digest,user_id,context,extras) VALUES(?,?,?,?,?,?,?)",
                    (key,token,session,digest,user_id,context,json.dumps(extras,ensure_ascii=False) if extras else None))
    con.execute("UPDATE screen_sessions SET updated=? WHERE id=?", (time.time_ns(), session))
    history = con.execute("SELECT role,body FROM messages WHERE chat=? AND id<? ORDER BY id DESC LIMIT 8",
                          (session, user_id)).fetchall()[::-1]
    if extras and not prior:
        from chat_extras import bind
        bind(extras,"screen",session)
    return receipt, (key, token, session, body["screen"], question, context, history, extras)


PROJECT_TABS = {"소스":{"files","preview","readme"},"Git":{"git"},"정보":{"info","manage"},"ERD":{"erd","insights"},
                "소스 흐름":{"flow"},"테스트":{"tests"},"배포":{"deploy","runtime"},
                "로그":{"logs"},"모니터링":{"monitor","monitoring"}}


def scoped_project(screen, scope):
    if screen not in PROJECT_TABS:
        return None
    parts = scope.split("/")
    if (len(parts)!=3 or parts[0] not in ("mac","mini") or parts[2] not in PROJECT_TABS[screen]
            or not re.fullmatch(r"[\w-][\w.-]{0,63}",parts[1])):
        raise ValueError("담당 화면의 프로젝트를 다시 열어 주세요.")
    return parts[0]+"/"+parts[1]


def request(body, db, ask=None):
    from catalog_live import SCREENS
    screen, scope = body.get("screen"), body.get("scope")
    if not isinstance(screen,str) or screen not in SCREENS or not isinstance(scope,str) or len(scope)>500:
        raise ValueError("대화를 열 화면을 확인하세요.")
    key = "screen-"+hashlib.sha256(json.dumps([screen,scope]).encode()).hexdigest()
    action = body.get("action","send")
    if action not in ("sessions","new","open","history","snapshot","send","submit"):
        raise ValueError("대화 작업을 확인하세요.")
    session = body.get("session")
    with ExitStack() as leases:
        with closing(db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            active = active_session(con,key)
            if session is not None:
                check_member(con,key,session)
            directory = Path(con.execute("PRAGMA database_list").fetchone()[2]).parent / "screen-chat-locks"
            if action=="history":
                return message_rows(con,session or active)[0]
            if action=="snapshot":
                return snapshot(con, directory, session or active)
            if action=="new":
                if not active or con.execute("SELECT 1 FROM screen_requests WHERE session=? LIMIT 1",
                                             (active,)).fetchone() or con.execute(
                    "SELECT 1 FROM messages WHERE chat=? LIMIT 1",(active,)
                ).fetchone():
                    active = start(con,key)
            if action=="open":
                check_member(con,key,session)
                select_current(con,key,session)
                active = session
            if action not in ("submit","send"):
                return session_list(con,key,active)
            project = scoped_project(screen,scope)
            response, work = accept(con, leases, directory, body, key, active, session)
        if work is None:
            return response
        if ask is None:
            from assistant_chat import ask as assigned_answer
            from engine_rooms import EngineRoom
            _, token, assigned_session, *_ = work
            room = EngineRoom("screen", assigned_session, token, directory.parent)
            ask = partial(assigned_answer,project=project,room=room)
        lease = leases.pop_all()
    if action=="send":
        result, error = finish(db, ask, lease, *work,project=project)
        if error:
            raise ValueError(error)
        return result
    try:
        Thread(target=finish, args=(db, ask, lease, *work), kwargs={"project":project}, daemon=True).start()
    except RuntimeError:
        with lease:
            mark_failed(db, lease, key, response["requestId"], "답변 작성을 시작할 수 없습니다. 다시 시도해 주세요.")
        response["status"] = "error"
    return response
