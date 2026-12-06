"""Short-lived owner proof for project terminals. Run locally to issue a one-time code."""
from contextlib import closing
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Lock
import time

COOKIE = "__Host-gongbang-terminal"
REQUEST_COOKIE = "__Host-gongbang-terminal-request"
SECONDS = 4*60*60
EMAIL_SECONDS = 10*60
_lock = Lock()
_browsers = {}


class TerminalDenied(ValueError):
    pass


def database():
    root = Path(os.environ.get("GONGBANG_DATA",Path.home()/"Library/Application Support/Gongbang/data"))
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    path = root/"terminal-unlock.sqlite"
    fd = os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    os.close(fd)
    con = sqlite3.connect(path,timeout=5)
    con.execute("CREATE TABLE IF NOT EXISTS challenge(id INTEGER PRIMARY KEY, digest TEXT, expires REAL, attempts INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS mail_challenges(browser TEXT PRIMARY KEY, digest TEXT, issued REAL, attempts INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS grants(digest TEXT PRIMARY KEY, expires REAL)")
    return con


def issue(lifetime=120):
    code = f"{secrets.randbelow(1000000):06d}"
    with closing(database()) as con, con:
        con.execute("INSERT OR REPLACE INTO challenge VALUES(1,?,?,0)",
                    (hashlib.sha256(code.encode()).hexdigest(),time.time()+lifetime))
    return code


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def email_code(previous=None):
    from terminal_mail import send_code
    issued=time.time()
    challenge=secrets.token_urlsafe(32)
    code=f"{secrets.randbelow(1000000):06d}"
    with closing(database()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("DELETE FROM mail_challenges WHERE issued<=?",(issued-3600,))
        if previous:
            pending=con.execute("SELECT issued,digest FROM mail_challenges WHERE browser=?",(fingerprint(previous),)).fetchone()
            if pending and pending[1] and pending[0]+60>issued:
                return previous,max(1,int(pending[0]+61-issued))
        count,last=con.execute("SELECT count(*),max(issued) FROM mail_challenges").fetchone()
        if count>=6 or (last and last+60>issued):
            raise ValueError("인증 메일 요청이 많습니다. 잠시 후 다시 시도하세요.")
        con.execute("INSERT INTO mail_challenges VALUES(?,?,?,0)",(fingerprint(challenge),fingerprint(challenge+code),issued))
    try:
        send_code(code)
    except Exception:
        with closing(database()) as con, con:
            con.execute("UPDATE mail_challenges SET digest='' WHERE browser=?",(fingerprint(challenge),))
        raise
    return challenge,60


def unlock(code, challenge=None):
    if not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code):
        raise TerminalDenied("여섯 자리 소유자 확인 코드를 입력하세요.")
    with closing(database()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        ok=False
        if challenge:
            browser=fingerprint(challenge)
            row=con.execute("SELECT digest,issued,attempts FROM mail_challenges WHERE browser=?",(browser,)).fetchone()
            ok=bool(row and row[1]+EMAIL_SECONDS>time.time() and row[2]<5 and
                    hmac.compare_digest(row[0],fingerprint(challenge+code)))
            con.execute("UPDATE mail_challenges SET attempts=attempts+1,digest=CASE WHEN ? THEN '' ELSE digest END WHERE browser=?",(ok,browser))
        if not ok:
            row = con.execute("SELECT digest,expires,attempts FROM challenge WHERE id=1").fetchone()
            ok = bool(row and row[1]>time.time() and row[2]<5 and hmac.compare_digest(row[0],fingerprint(code)))
            if ok:
                con.execute("DELETE FROM challenge WHERE id=1")
            else:
                con.execute("UPDATE challenge SET attempts=attempts+1 WHERE id=1")
        if ok:
            token=secrets.token_urlsafe(32)
            now=time.time()
            con.execute("DELETE FROM grants WHERE expires<=?",(now,))
            con.execute("INSERT INTO grants VALUES(?,?)",(fingerprint(token),now+SECONDS))
    if not ok:
        raise TerminalDenied("코드가 틀렸거나 만료되었습니다. 인증 메일을 다시 요청하세요.")
    with _lock:
        now = time.time()
        for key in list(_browsers):
            if _browsers[key]["expires"]<=now:
                del _browsers[key]
        _browsers[token] = {"expires":now+SECONDS,"mounts":{}}
    return token


def browser_token(headers, name=COOKIE, *, local=None):
    if local is None: local=os.environ.get("GONGBANG_ACCESS")=="local"
    if local:
        name=name.removeprefix("__Host-")
    cookies = [part.strip().partition("=")[2] for line in headers.get_all("Cookie",[])
               for part in line.split(";") if part.strip().partition("=")[0]==name]
    return cookies[0] if len(cookies)==1 and re.fullmatch(r"[\w-]{43}",cookies[0]) else None


def _browser(token):
    if not token:
        return None
    entry = _browsers.get(token)
    if entry is None:
        with closing(database()) as con:
            row=con.execute("SELECT expires FROM grants WHERE digest=? AND expires>?",(fingerprint(token),time.time())).fetchone()
        if row:
            entry=_browsers[token]={"expires":row[0],"mounts":{}}
    if entry and entry["expires"]>time.time():
        return entry
    _browsers.pop(token,None)
    return None


def authorized(token):
    with _lock:
        return _browser(token) is not None


def authorized_until(token):
    with _lock:
        entry = _browser(token)
        if not entry:
            raise TerminalDenied("소유자 확인 시간이 만료되었습니다.")
        return entry["expires"]


def remember(token, target, session, expires):
    with _lock:
        entry = _browser(token)
        if not entry:
            raise TerminalDenied("터미널 확인 시간이 만료되었습니다.")
        deadline = min(entry["expires"],expires)
        entry["mounts"][session]=(target,deadline)
        return deadline


def current(token, target):
    with _lock:
        entry = _browser(token)
        if entry:
            for session,(project,deadline) in reversed(list(entry["mounts"].items())):
                if project==target and deadline>time.time():
                    return session,deadline
    return None


def remove_mount(token, target, session):
    with _lock:
        entry = _browser(token)
        binding = entry and entry["mounts"].get(session)
        if not binding or binding[0] != target:
            raise TerminalDenied("이 브라우저에서 연 프로젝트 터미널을 선택하세요.")
        del entry["mounts"][session]


def stream_deadline(token, session):
    with _lock:
        entry = _browser(token)
        match = entry and entry["mounts"].get(session)
        if not match or match[1]<=time.time():
            raise TerminalDenied("이 브라우저에서 프로젝트 터미널을 다시 여세요.")
        return match[1]


if __name__=="__main__":
    print("공방 터미널 확인 코드 (2분간 유효):",issue())
