"""Authenticate a browser opened by the Mac account that owns this installation."""
from contextlib import closing
import ctypes
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit


COOKIE = 'gongbang-local-session'
LOGIN_SECONDS = 120
SESSION_SECONDS = 12*60*60
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
LOGIN_PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>공방 열기</title>
<main><h1>공방 열기</h1><p id="status">Mac에서 gongbang-open을 실행해 공방을 여세요.</p></main>
<script>
(async()=>{const token=location.hash.slice(1);history.replaceState(null,'',location.pathname);
if(!/^[A-Za-z0-9_-]{43}$/.test(token))return;
try{const resp=await fetch('/local-login/redeem',{method:'POST',credentials:'same-origin',
headers:{'Content-Type':'application/json'},body:JSON.stringify({token})});
if(!resp.ok)throw Error();location.replace('/');}
catch{document.getElementById('status').textContent='로그인 링크가 만료되었습니다. Mac에서 gongbang-open을 다시 실행하세요.';}})();
</script></html>""".encode()


def database(data):
    directory=Path(data)/"local-login"
    directory.mkdir(parents=True,mode=0o700,exist_ok=True)
    info=directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
        raise PermissionError("소유자 전용 로그인 폴더를 확인하세요.")
    path=directory/"login.sqlite"
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o077:
            raise PermissionError("소유자 전용 로그인 파일을 확인하세요.")
    finally: os.close(fd)
    con=sqlite3.connect(path,timeout=4)
    con.execute("CREATE TABLE IF NOT EXISTS tickets (digest TEXT PRIMARY KEY, probe TEXT UNIQUE NOT NULL, proof TEXT NOT NULL, expires REAL NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, expires REAL NOT NULL)")
    return con


def digest(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()


def issue(data):
    token,probe,proof=(secrets.token_urlsafe(32) for _ in range(3))
    now=time.time()
    with closing(database(data)) as con,con:
        con.execute("DELETE FROM tickets WHERE expires<=?",(now,))
        con.execute("DELETE FROM sessions WHERE expires<=?",(now,))
        con.execute("INSERT INTO tickets VALUES(?,?,?,?)",(digest(token),digest(probe),proof,now+LOGIN_SECONDS))
    return token,probe,proof


def preflight(data,probe):
    if not isinstance(probe,str) or not TOKEN.fullmatch(probe): return None
    with closing(database(data)) as con:
        row=con.execute("SELECT proof FROM tickets WHERE probe=? AND expires>?",(digest(probe),time.time())).fetchone()
    return row[0] if row else None


def redeem(data,token):
    if not isinstance(token,str) or not TOKEN.fullmatch(token): return None
    now=time.time()
    with closing(database(data)) as con,con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("DELETE FROM tickets WHERE digest=? AND expires>?",(digest(token),now)).rowcount!=1:
            return None
        session=secrets.token_urlsafe(32)
        con.execute("INSERT INTO sessions VALUES(?,?)",(digest(session),now+SESSION_SECONDS))
    return session


def session_deadline(data,headers):
    cookies=[c.strip().partition('=')[2] for raw in headers.get_all('Cookie',[]) for c in raw.split(';')
             if c.strip().partition('=')[0]==COOKIE]
    if len(cookies)!=1 or not TOKEN.fullmatch(cookies[0]): return 0
    with closing(database(data)) as con:
        row=con.execute("SELECT expires FROM sessions WHERE digest=? AND expires>?",(digest(cookies[0]),time.time())).fetchone()
        return row[0] if row else 0


def valid_headers(headers,origin):
    if headers.get_all('Host',[])!=[urlsplit(origin).netloc]: return False
    if headers.get_all('Origin',[]) not in ([],[origin]): return False
    return not any(k.lower().startswith(('tailscale-','x-forwarded-','x-gongbang-'))
                   or k.lower() in ('forwarded','x-real-ip') for k in headers.keys())


def owner_connection(sock,peer):
    # Cookies are host-scoped across ports. Even a cookie captured by a different
    # Mac user's loopback listener must not be usable to reach this gateway.
    local=sock.getsockname()
    if peer[0]!='127.0.0.1' or local[0]!='127.0.0.1': return False
    expected=f'n{peer[0]}:{peer[1]}->{local[0]}:{local[1]}'
    try:
        proc=subprocess.run(['/usr/sbin/lsof','-nP','-a','-u',str(os.getuid()),
                '-iTCP@127.0.0.1:'+str(local[1]),'-sTCP:ESTABLISHED','-Fn'],
            capture_output=True,text=True,timeout=3)
        if proc.returncode: return False
        pid=None
        for line in proc.stdout.splitlines():
            if line.startswith('p') and line[1:].isdigit(): pid=int(line[1:])
            if line==expected and pid:
                binary=ctypes.create_string_buffer(4096)
                lib=ctypes.CDLL('/usr/lib/libproc.dylib')
                if lib.proc_pidpath(pid,binary,len(binary))<=0: return False
                path=Path(os.fsdecode(binary.value))
                # A stale Serve mapping can connect from the owner's Network
                # Extension UID; it is never a local browser connection.
                return (path.name.casefold() not in ('ipnextension','tailscaled','tailscale')
                        and 'Tailscale.app' not in path.parts
                        and str(path)!=os.environ.get('GONGBANG_TAILSCALE_BIN'))
        return False
    except (OSError,subprocess.SubprocessError):
        return False


def open_browser(url):
    # Avoid putting the one-time fragment in a command's argument list or shell history.
    script=("ObjC.import('AppKit'); if (!$.NSWorkspace.sharedWorkspace.openURL($.NSURL.URLWithString("
            +json.dumps(url)+"))) throw Error('browser');")
    result=subprocess.run(['/usr/bin/osascript','-l','JavaScript','-'],input=script,text=True,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8)
    if result.returncode: raise ValueError("Mac 기본 브라우저를 열 수 없습니다.")


def installed_env():
    plist=Path.home()/'Library/LaunchAgents/local.gongbang.studio.plist'
    return plistlib.loads(plist.read_bytes())['EnvironmentVariables']


def open_installation():
    env=installed_env()
    origin=env['GONGBANG_ORIGIN']
    if env.get('GONGBANG_ACCESS','tailscale')=='tailscale':
        if urlsplit(origin).scheme!='https': raise ValueError("공방 HTTPS 주소를 확인하세요.")
        open_browser(origin+'/')
        return
    port=int(env.get('GONGBANG_PORT','18741'))
    if env.get('GONGBANG_ACCESS')!='local' or origin!=f'http://127.0.0.1:{port}':
        raise ValueError("로컬 공방 주소를 확인하세요.")
    data=env.get('GONGBANG_DATA',Path.home()/'Library/Application Support/Gongbang/data')
    token,probe,expected=issue(data)
    with closing(http.client.HTTPConnection('127.0.0.1',port,timeout=5)) as con:
        con.request('POST','/local-login/probe',json.dumps({'probe':probe}),{'Content-Type':'application/json','Origin':origin})
        response=con.getresponse()
        if response.status!=200 or not hmac.compare_digest(json.loads(response.read(4096)).get('proof',''),expected):
            raise ValueError("소유자의 공방 게이트웨이를 확인할 수 없습니다.")
    open_browser(origin+'/local-login#'+token)


if __name__=='__main__':
    try:
        if sys.argv[1:]==['--terminal-code']:
            env=installed_env()
            if env.get('GONGBANG_DATA'): os.environ['GONGBANG_DATA']=env['GONGBANG_DATA']
            else: os.environ.pop('GONGBANG_DATA',None)
            sys.path.insert(0,str(Path(__file__).resolve().parent))
            from terminal_access import issue as terminal_code
            print("공방 터미널 확인 코드 (2분간 유효):",terminal_code())
        elif not sys.argv[1:]: open_installation()
        else: raise ValueError("지원되지 않는 인자입니다.")
    except (ValueError,OSError,KeyError,sqlite3.Error,http.client.HTTPException,subprocess.SubprocessError):
        sys.exit("Mac에서 실행 중인 공방과 설치 설정을 확인한 뒤 다시 열어 주세요.")
