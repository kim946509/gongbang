"""Durable personal chat submissions. A token refers to exactly one saved question."""
from contextlib import closing
import json
from itertools import groupby
import re
import threading
import uuid

from research import personal_role
from model_input import checked_model_input
from screen_chat import sending


def initialize(con):
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    con.execute("CREATE TABLE IF NOT EXISTS deleted_personal_chats(chat TEXT PRIMARY KEY)")
    con.execute("""CREATE TABLE IF NOT EXISTS personal_turns(
        token TEXT PRIMARY KEY,chat TEXT NOT NULL,question INTEGER NOT NULL,answer INTEGER,
        role TEXT NOT NULL,effective TEXT NOT NULL,address TEXT NOT NULL,status TEXT NOT NULL,error TEXT NOT NULL DEFAULT '')""")
    if "room_generation" not in {row[1] for row in con.execute("PRAGMA table_info(chats)")}:
        con.execute("ALTER TABLE chats ADD COLUMN room_generation INTEGER NOT NULL DEFAULT 0")
    columns={row[1] for row in con.execute("PRAGMA table_info(personal_turns)")}
    if "extras" not in columns:
        con.execute("ALTER TABLE personal_turns ADD COLUMN extras TEXT")
    if "reference_mode" not in columns:
        con.execute("ALTER TABLE personal_turns ADD COLUMN reference_mode INTEGER NOT NULL DEFAULT 0")
    if "generation" not in {row[1] for row in con.execute("PRAGMA table_info(personal_turns)")}:
        con.execute("ALTER TABLE personal_turns ADD COLUMN generation INTEGER NOT NULL DEFAULT 0")
        # Earlier durable turns already recorded their assigned role and actual responder.
        rows = con.execute("SELECT chat,token,role,effective FROM personal_turns ORDER BY chat,question")
        for chat, turns in groupby(rows, key=lambda row: row[0]):
            generation = 0
            previous = None
            for _, token, role, effective in turns:
                if previous and previous != (role, effective):
                    generation += 1
                previous = (role, effective)
                if generation:
                    con.execute("UPDATE personal_turns SET generation=? WHERE token=?", (generation, token))
            con.execute("UPDATE chats SET room_generation=?+(role!=?) WHERE id=?", (generation, previous[0], chat))
    con.execute("CREATE INDEX IF NOT EXISTS personal_turn_chat ON personal_turns(chat,question DESC)")
    con.execute("""CREATE INDEX IF NOT EXISTS personal_generation_history ON personal_turns(chat,generation,question DESC)
                   WHERE status='completed'""")
    con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS personal_one_pending ON personal_turns(chat)
                   WHERE status IN ('queued','running')""")


def changed_engine(con,chat,generation,effective):
    if not effective.startswith("agent/"):
        return False
    row=con.execute("""SELECT m.responder FROM personal_turns t JOIN messages m ON m.id=t.answer AND m.chat=t.chat
        WHERE t.chat=? AND t.generation=? AND t.status='completed' AND m.responder IS NOT NULL
        ORDER BY t.question DESC LIMIT 1""",(chat,generation)).fetchone()
    if not row:
        return False
    from catalog_live import database, get
    with database() as catalog:
        agent=get(catalog,"agents",effective[6:])
    return bool(agent and agent["engine"]!=json.loads(row[0]).get("engine"))


class PersonalTurns:
    def __init__(self, db, data, answer):
        self.db,self.data,self.locks,self.answer=db,data,data/"personal-sends",answer
        self.lock=threading.Lock()
        self.workers=set()

    def accept(self, chat, body, create_role=None):
        token,text=body.get("requestId"),body.get("text")
        if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",token):
            raise ValueError("메시지 식별자를 확인하세요.")
        if not isinstance(text,str) or not text.strip() or len(text)>10000:
            raise ValueError("메시지는 1~10000자로 입력하세요.")
        with closing(self.db()) as con,con:
            con.execute("BEGIN IMMEDIATE")
            prior=con.execute("""SELECT t.chat,m.body,t.status,t.question,t.extras FROM personal_turns t
                              JOIN messages m ON m.id=t.question WHERE token=?""",(token,)).fetchone()
            has_fields=any(k in body for k in ("mentions","attachmentIds"))
            if prior:
                if has_fields:
                    from chat_extras import matches
                if (chat,text)!=prior[:2] or has_fields and not matches(json.loads(prior[4] or "{}"),body):
                    raise ValueError("다른 메시지에 사용된 식별자입니다.")
                if prior[2]=="failed" and body.get("retry") is True:
                    if not con.execute("""SELECT 1 FROM chats c JOIN personal_turns t ON t.chat=c.id
                        WHERE t.token=? AND c.role=t.role AND c.room_generation=t.generation""",(token,)).fetchone():
                        raise ValueError("다른 담당으로 전환한 대화입니다. 현재 담당에게 새로 요청해 주세요.")
                    if con.execute("SELECT 1 FROM messages WHERE chat=? AND id>? LIMIT 1",(chat,prior[3])).fetchone():
                        raise ValueError("최근 질문만 다시 요청할 수 있습니다.")
                    con.execute("UPDATE personal_turns SET status='queued',error='' WHERE token=?",(token,))
                    return "queued"
                return prior[2]
            row=con.execute("SELECT role,room_generation FROM chats WHERE id=?",(chat,)).fetchone()
            if create_role is not None:
                if (not isinstance(chat,str) or not re.fullmatch(r"[0-9a-f]{32}",chat) or row
                        or con.execute("SELECT 1 FROM deleted_personal_chats WHERE chat=?",(chat,)).fetchone()):
                    raise ValueError("새 개인 대화의 식별자를 확인하세요.")
                con.execute("INSERT INTO chats(id,title,role) VALUES(?,?,?)",(chat,"새 대화",create_role))
                row=(create_role,0)
            if not row:
                raise ValueError("대화를 찾을 수 없습니다.")
            checked_model_input(text)
            extras={}
            if has_fields:
                from chat_extras import parse
                extras=parse(body)
            role,generation=row
            if body.get("expectedRole") is not None and body["expectedRole"]!=role:
                raise ValueError("다른 창에서 대화 담당이 바뀌었습니다. 새로고침 후 보내세요.")
            if con.execute("SELECT 1 FROM personal_turns WHERE chat=? AND status IN ('queued','running')",(chat,)).fetchone():
                raise ValueError("이 대화의 답변을 작성 중입니다. 잠시 후 다시 보내세요.")
            last=con.execute("""SELECT role,effective,generation,reference_mode FROM personal_turns
                                WHERE chat=? ORDER BY question DESC LIMIT 1""",(chat,)).fetchone()
            previous = last[1] if last and last[0]==role and last[2]==generation else None
            if not last and generation==0:
                legacy=con.execute("SELECT effective FROM chat_roles WHERE chat=?",(chat,)).fetchone()
                previous=legacy[0] if legacy else None
            effective=personal_role(text,previous) if role=="자동" else role
            if extras and effective.startswith("agent/"):
                from agent_permissions import require_permission
                require_permission("chat.reply",agent_id=effective[6:])
            if last and last[2]==generation and (role!=last[0] or role!="자동" and effective!=last[1] or changed_engine(con,chat,generation,effective)):
                generation+=1
                con.execute("UPDATE chats SET room_generation=? WHERE id=?",(generation,chat))
            recent=con.execute("""SELECT reference_mode FROM personal_turns WHERE chat=? AND generation=?
                    AND status='completed' ORDER BY question DESC LIMIT 1""",(chat,generation)).fetchone()
            wants_web=re.search(r"웹\s*(?:에서|으로|검색|조사)|인터넷|온라인|공개\s*(?:웹|검색|자료)|최신|시세|최저가|https?://|\b(?:web|online)\b",text,re.I)
            if not wants_web and not re.search(r"첨부|파일|문서|본문",text):
                wants_web=re.search(r"검색해|검색\s*해|검색해줘|검색\s*부탁|찾아\s*봐|출처.{0,8}(?:찾|조사)",text)
            reference=(bool(extras.get("attachments")) if extras else bool(recent and recent[0] and not wants_web))
            if extras.get("mentions") or effective.startswith("agent/"):
                reference=False
            workspace=con.execute("SELECT address FROM chat_workspace WHERE chat=?",(chat,)).fetchone()
            question=con.execute("INSERT INTO messages(chat,role,body) VALUES(?,'user',?)",(chat,text)).lastrowid
            con.execute("""INSERT INTO personal_turns(token,chat,question,role,effective,address,generation,status,extras,reference_mode)
                        VALUES(?,?,?,?,?,?,?,'queued',?,?)""",(token,chat,question,role,effective,workspace[0] if workspace else "",generation,
                        json.dumps(extras,ensure_ascii=False) if extras else None,int(reference)))
            con.execute("UPDATE chats SET title=? WHERE id=? AND title='새 대화' AND custom_title=0",(text[:40],chat))
            if extras:
                from chat_extras import bind
                bind(extras,"personal",chat)
            return "queued"

    def execute(self, chat, token):
        with sending(self.locks,uuid.uuid5(uuid.NAMESPACE_URL,chat).hex):
            with closing(self.db()) as con,con:
                con.execute("BEGIN IMMEDIATE")
                row=con.execute("""SELECT t.status,t.role,t.effective,t.address,t.question,m.body,t.generation,t.extras,t.reference_mode FROM personal_turns t
                                JOIN messages m ON m.id=t.question WHERE t.chat=? AND t.token=?""",(chat,token)).fetchone()
                if not row or row[0] in ("failed","completed"):
                    return
                if row[0]=="running":
                    # Holding the process lock proves that the previous model call lost its worker.
                    con.execute("UPDATE personal_turns SET status='failed',error=? WHERE token=?",
                                ("공방 재시작으로 답변이 중단되었습니다. 다시 요청할 수 있습니다.",token))
                    return
                _,role,effective,address,question,text,generation,extras,reference=row
                pairs=con.execute("""SELECT q.body,a.body FROM personal_turns t
                    JOIN messages q ON q.id=t.question AND q.chat=t.chat
                    JOIN messages a ON a.id=t.answer AND a.chat=t.chat
                    WHERE t.chat=? AND t.generation=? AND t.question<? AND t.status='completed'
                    ORDER BY t.question DESC LIMIT 6""",(chat,generation,question)).fetchall()
                history=[message for q,a in reversed(pairs) for message in (("user",q),("assistant",a))]
                con.execute("UPDATE personal_turns SET status='running' WHERE token=?",(token,))
            try:
                from engine_rooms import EngineRoom
                room=EngineRoom("personal",chat,token,self.data,generation=generation)
                options={"extras":json.loads(extras)} if extras else {}
                if reference and not extras:
                    options["reference_followup"]=True
                answer,responder=self.answer(text,role,effective,history,address,room,**options)
                if not isinstance(answer,str) or not answer.strip():
                    raise ValueError("빈 답변을 받았습니다. 다시 요청하세요.")
                with closing(self.db()) as con,con:
                    con.execute("BEGIN IMMEDIATE")
                    if not con.execute("SELECT 1 FROM personal_turns WHERE chat=? AND token=? AND status='running'",(chat,token)).fetchone():
                        return
                    ident=con.execute("INSERT INTO messages(chat,role,body,responder) VALUES(?,'assistant',?,?)",
                                      (chat,answer,json.dumps(responder,ensure_ascii=False))).lastrowid
                    con.execute("INSERT OR REPLACE INTO chat_roles VALUES(?,?)",(chat,effective))
                    con.execute("UPDATE personal_turns SET status='completed',answer=? WHERE token=?",(ident,token))
            except Exception as exc:
                reason=str(exc)[:500] if isinstance(exc,ValueError) else "답변을 받지 못했습니다. 다시 요청하세요."
                with closing(self.db()) as con,con:
                    con.execute("UPDATE personal_turns SET status='failed',error=? WHERE token=?",(reason,token))

    def schedule(self,chat,token):
        with self.lock:
            if token in self.workers:
                return
            self.workers.add(token)
        def work():
            owned=False
            try:
                self.execute(chat,token)
                owned=True
            except ValueError:
                pass  # Another gateway owns the same model call.
            finally:
                with self.lock:self.workers.discard(token)
            if owned:
                # A retry can commit between the worker's failure transaction and its release.
                with closing(self.db()) as con:
                    row=con.execute("SELECT status FROM personal_turns WHERE token=?",(token,)).fetchone()
                if row and row[0]=="queued":self.schedule(chat,token)
        try:
            threading.Thread(target=work,name="personal-reply",daemon=True).start()
        except RuntimeError:
            with self.lock:self.workers.discard(token)
            raise

    def resume(self):
        with closing(self.db()) as con:
            rows=con.execute("SELECT chat,token FROM personal_turns WHERE status IN ('queued','running')").fetchall()
        for chat,token in rows:self.schedule(chat,token)

    def snapshot(self,chat):
        with closing(self.db()) as con,con:
            con.execute("BEGIN")
            info=con.execute("SELECT title,role FROM chats WHERE id=?",(chat,)).fetchone()
            if not info:raise ValueError("대화를 찾을 수 없습니다.")
            messages=message_rows(con,chat)
            row=con.execute("""SELECT t.token,t.status,t.error,m.body,t.extras FROM personal_turns t
                              JOIN messages m ON m.id=t.question WHERE t.chat=? ORDER BY t.question DESC LIMIT 1""",
                            (chat,)).fetchone()
        if row and row[1] in ("queued","running"):self.schedule(chat,row[0])
        return dict(title=info[0],role=info[1],messages=messages,
                    messageExtras=[dict(index=i,**m[3]) for i,m in enumerate(messages) if len(m)>3],
                    turn={**dict(zip(("requestId","status","error","text"),row)),**json.loads(row[4] or "{}")} if row else None)


def message_rows(con,chat,with_responder=True):
    rows=con.execute("""SELECT m.role,m.body,m.responder,t.extras FROM messages m
            LEFT JOIN personal_turns t ON t.chat=m.chat AND t.question=m.id
            WHERE m.chat=? ORDER BY m.id""",(chat,))
    messages=[]
    for who,text,responder,extras in rows:
        row=(who,text,json.loads(responder) if responder else None) if with_responder else (who,text)
        messages.append((*row,json.loads(extras)) if extras else row)
    return messages
