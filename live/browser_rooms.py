"""One ephemeral Chrome per chat. Only the authenticated owner can grant control."""
import atexit
import contextlib
import json
import math
import os
from pathlib import Path
import secrets
import select
import shutil
import signal
import subprocess
import tempfile
import threading
import time

rooms = {}
registry = threading.RLock()
TTL = 3600
MAX_MEDIA = 30*1024*1024
MEDIA = {"image/jpeg":".jpg","image/png":".png","video/mp4":".mp4"}
WORKER = Path(__file__).with_name("browser_worker.js")


class Session:
    def __init__(self):
        node = shutil.which("node")
        if not node:
            raise ValueError("Mac에 Node.js를 설치해 주세요.")
        self.media = tempfile.TemporaryDirectory(prefix="gongbang-browser-media-")
        env = {k:v for k,v in os.environ.items() if k in ("LANG","TMPDIR","PATH","GONGBANG_CHROME_BIN")}
        env["GONGBANG_BROWSER_MEDIA_DIR"] = str(Path(self.media.name).resolve())
        self.lock = threading.RLock()
        self.instance_id = secrets.token_hex(16)
        self.opened_by = "owner"
        self.mode = "owner"
        self.epoch = 0
        self.turn = None
        self.origin = self.notice = ""
        self.pending = None
        self.paused_task = None
        self.paused_actor = None
        self.last = time.monotonic()
        try:
            self.proc = subprocess.Popen([node,str(WORKER)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL,bufsize=0,start_new_session=True,env=env)
        except BaseException:
            self.media.cleanup()
            raise

    def stop(self):
        with self.lock:
            self.epoch += 1
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(self.proc.pid,signal.SIGKILL)
                self.proc.wait()
            self.proc.stdout.close()
            self.media.cleanup()

    def rpc(self, op, **params):
        rid = secrets.token_hex(8)
        data = json.dumps(dict(params,id=rid,op=op),ensure_ascii=False).encode()+b"\n"
        try:
            self.proc.stdin.write(data)
            line=bytearray()
            deadline=time.monotonic()+25
            while not line.endswith(b"\n"):
                if len(line)>6*1024*1024 or not select.select([self.proc.stdout],[],[],max(0,deadline-time.monotonic()))[0]:
                    raise OSError()
                block=os.read(self.proc.stdout.fileno(),65536)
                if not block: raise OSError()
                line.extend(block)
            result=json.loads(line)
            if result["id"]!=rid or type(result.get("ok"))!=bool:
                raise OSError()
        except (OSError,ValueError,KeyError):
            self.stop()
            raise ValueError("브라우저 연결이 종료되었습니다. 다시 열어 주세요.") from None
        if not result["ok"]:
            # The worker uses fixed, user-facing errors. Never echo navigation URLs or form values.
            raise ValueError(str(result.get("error") or "브라우저 작업을 완료하지 못했습니다.")[:200])
        out=result["result"]
        if isinstance(out,dict) and "origin" in out: self.origin=out["origin"]
        self.last=time.monotonic()
        return out

    def status(self):
        return dict(active=True,instanceId=self.instance_id,openedBy=self.opened_by,mode=self.mode,origin=self.origin,notice=self.notice,
                    pendingShare=bool(self.pending),shareTicket=self.pending[0] if self.pending else None)

    def control(self,mode,notice=""):
        self.mode=mode
        self.epoch+=1
        self.pending=None
        self.turn=None
        self.notice=notice


def discard(key):
    with registry:
        session=rooms.pop(key,None)
    if session: session.stop()


def reap():
    while True:
        time.sleep(30)
        with registry:
            stale=[key for key,s in rooms.items() if time.monotonic()-s.last>TTL or s.proc.poll() is not None]
            for key in stale: discard(key)


threading.Thread(target=reap,daemon=True).start()


@atexit.register
def shutdown():
    for key in list(rooms): discard(key)


def member(db,kind,room_id):
    if kind not in ("personal","screen","manager") or not isinstance(room_id,str) or not 0<len(room_id)<=160:
        raise ValueError("대화방을 선택하세요.")
    if kind=="manager":
        from manager_room import database
        connection,table=database(),"sessions"
    else:
        connection=contextlib.closing(db())
        table="chats" if kind=="personal" else "screen_sessions"
    with connection as con:
        if not con.execute(f"SELECT 1 FROM {table} WHERE id=?",(room_id,)).fetchone():
            raise ValueError("현재 대화방에서 브라우저를 열어 주세요.")


def open_from_chat(db, kind, room_id, url, authorize, *, delegate=False, resume=None, actor_id=None):
    """Allocate only a new browser. An owner open/takeover always wins against a late chat turn."""
    key=(kind,room_id)
    with registry:
        member(db,kind,room_id)
        if key in rooms:
            return None,None
        if len(rooms)>=4:
            raise ValueError("사용하지 않는 브라우저를 먼저 닫아 주세요.")
        authorize()
        s=Session()
        s.opened_by="chat"
        s.lock.acquire()
        rooms[key]=s
    try:
        try:
            if rooms.get(key) is not s:
                return None,None
            s.rpc("open",url=url,**({"publicReading":True} if delegate else {}))
            if rooms.get(key) is not s:
                return None,None
            authorize()
            s.paused_task=resume
            s.paused_actor=actor_id if resume else None
            if delegate:
                s.control("agent")
                return s,Lease(key,s)
            return s,None
        finally:
            s.lock.release()
    except BaseException:
        with registry:
            owned=rooms.get(key) is s
            if owned:
                rooms.pop(key)
        if owned:s.stop()
        raise


def request(db,kind,room_id,body):
    member(db,kind,room_id)
    key=(kind,room_id)
    action=body.get("action")
    created=False
    with registry:
        s=rooms.get(key)
        if s and s.proc.poll() is not None:
            discard(key)
            s=None
        if action=="open" and (not isinstance(body.get("url"),str) or len(body["url"])>4096 or not body["url"].startswith("https://")):
            raise ValueError("공개 HTTPS 주소를 입력하세요.")
        if action=="close":
            discard(key)
            return {"active":False}
        if not s:
            if action=="state":return {"active":False}
            if action!="open":raise ValueError("이 방의 브라우저를 먼저 열어 주세요.")
            if len(rooms)>=4:raise ValueError("사용하지 않는 브라우저를 먼저 닫아 주세요.")
            rooms[key]=s=Session()
            created=True
    with s.lock:
        if rooms.get(key) is not s:
            if action=="state":return {"active":False}
            raise ValueError("이 방의 브라우저가 닫혔습니다.")
        if action=="state":return s.status()
        if action=="frame":return dict(s.rpc("frame"),**{"mode":s.mode})
        if action=="control":
            mode=body.get("mode")
            if mode not in ("agent","owner"):raise ValueError("조작할 사용자를 선택하세요.")
            s.control(mode)
        elif action=="open":
            url=body.get("url")
            s.control("owner")
            s.paused_task=s.paused_actor=None
            try:
                s.rpc("open",url=url)
            except ValueError:
                if created:s.stop()
                raise
        elif s.mode!="owner":
            raise ValueError("직접 조작으로 전환해 주세요.")
        elif action=="confirmShare":
            if not s.pending or body.get("ticket")!=s.pending[0] or time.monotonic()>s.pending[2]:
                raise ValueError("게시 미리보기를 다시 확인하세요.")
            _,token,_,check=s.pending
            s.control("owner")
            if check: check("browser.publish")
            s.rpc("share",composeToken=token)
            s.notice="게시 버튼을 눌렀습니다. 서비스 화면에서 결과를 확인하세요."
        elif action in ("click","scroll","key","text"):
            fields={"click":("x","y"),"scroll":("dy",),"key":("key",),"text":("text",)}[action]
            args={k:body.get(k) for k in fields}
            if action in ("click","scroll") and any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>10000 for v in args.values()):
                raise ValueError("화면 위치를 확인하세요.")
            if action in ("key","text") and (not isinstance(args[fields[0]],str) or len(args[fields[0]])>8000):
                raise ValueError("입력 길이를 확인하세요.")
            if body.get("secret") and not body.get("expectedOrigin"):raise ValueError("로그인 사이트를 다시 확인하세요.")
            if body.get("expectedOrigin"):args["expectedOrigin"]=body["expectedOrigin"]
            s.pending=None
            s.rpc(action,**args)
        else:raise ValueError("브라우저 작업을 확인하세요.")
        return s.status()


def upload(db,kind,room_id,stream,mime,size,origin):
    member(db,kind,room_id)
    if mime not in MEDIA or not 0<size<=MAX_MEDIA:raise ValueError("30MB 이하의 JPEG, PNG, MP4를 선택하세요.")
    s=rooms.get((kind,room_id))
    if not s:raise ValueError("브라우저를 먼저 열어 주세요.")
    with s.lock:
        if s.mode!="owner" or origin not in ("https://instagram.com","https://www.instagram.com"):
            raise ValueError("Instagram 화면의 직접 조작 모드에서 파일을 선택하세요.")
        s.pending=None
        path=None
        try:
            with tempfile.NamedTemporaryFile(dir=s.media.name,suffix=MEDIA[mime],delete=False) as tmp:
                path=Path(tmp.name)
                left=size
                while left:
                    block=stream.read(min(left,65536))
                    if not block:raise ValueError("파일 전송이 중단되었습니다.")
                    tmp.write(block)
                    left-=len(block)
            with path.open("rb") as f: head=f.read(12)
            if not {"image/jpeg":head.startswith(b"\xff\xd8\xff"),"image/png":head.startswith(b"\x89PNG\r\n\x1a\n"),"video/mp4":head[4:8]==b"ftyp"}[mime]:
                raise ValueError("선택한 파일 형식이 일치하지 않습니다.")
            s.rpc("chooseMedia",path=str(path.resolve()),expectedOrigin=origin)
            # Chrome reads selected files asynchronously. Keep only the latest selection.
            for other in path.parent.iterdir():
                if other!=path:other.unlink(missing_ok=True)
            path=None
        finally:
            if path:path.unlink(missing_ok=True)
        return s.status()


class Lease:
    def __init__(self,key,s):
        self.key,self.session,self.epoch=key,s,s.epoch
        self.token=s.turn=secrets.token_hex(8)
        self.check=None
        self.actor_id=None

    def valid(self):
        s=self.session
        return rooms.get(self.key) is s and s.mode=="agent" and s.epoch==self.epoch and s.turn==self.token and s.proc.poll() is None

    def command(self,op,**kw):
        with self.session.lock:
            if not self.valid():raise ValueError("브라우저 조작권이 변경되었습니다.")
            if self.check:self.check("browser.publish" if op in ("composeState","caption","next") else "browser.use")
            if op not in ("links","follow","composeState","caption","next"):raise ValueError("지원하지 않는 에이전트 작업입니다.")
            return self.session.rpc(op,**kw)

    def handoff(self,notice="직접 조작한 뒤 에이전트에게 다시 넘겨 주세요."):
        with self.session.lock:
            if self.valid():self.session.control("owner",notice)

    def remember(self,question):
        with self.session.lock:
            if self.valid():
                self.session.paused_task=question if isinstance(question,str) and len(question)<=1500 else None
                self.session.paused_actor=self.actor_id if self.session.paused_task else None

    def resume(self,question):
        with self.session.lock:
            if self.valid() and self.actor_id==self.session.paused_actor:
                return self.session.paused_task
        return None

    def request_share(self,*,expected_token):
        s=self.session
        with s.lock:
            state=self.command("composeState")
            if not expected_token or not state.get("canShare") or expected_token!=state.get("composeToken"):raise ValueError("게시 미리보기를 확인할 수 없습니다.")
            s.control("owner","계정, 미디어와 문구를 확인한 뒤 게시를 승인하세요.")
            s.pending=(secrets.token_urlsafe(20),state["composeToken"],time.monotonic()+120,self.check)


def claim(kind,room_id,*,expected=None,epoch=None):
    key=(kind,room_id)
    s=rooms.get(key)
    if s:
        with s.lock:
            if (rooms.get(key) is s and (expected is None or expected is s) and (epoch is None or epoch==s.epoch)
                    and s.mode=="agent" and s.proc.poll() is None):return Lease(key,s)
    return None
