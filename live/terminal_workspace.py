"""Mac Herdr sessions with a Seatbelt-confined work tree and checked writes to its source."""
from contextlib import contextmanager, suppress
import ctypes
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time


TTL = 4 * 3600
MAX_FILES = 1800
MAX_BYTES = 16 * 1024 * 1024
MAX_SCAN = 4200
sessions = {}
registry = threading.RLock()
opening = threading.BoundedSemaphore(2)
TEXT_FORMATS = {".json",".toml",".txt",".xml",".yaml",".yml",".gradle",".properties",".sh"}


def profile(runtime, herdr):
    q = lambda p: json.dumps(str(p),ensure_ascii=False)
    # system.sb supplies dyld/runtime support. Explicitly remove its network, XPC,
    # logging, and account-file exceptions; permit only this named server's sockets.
    shell=q(runtime.parent/"project-shell")
    cli=q(runtime.parent/"bin/herdr")
    sockets=runtime/"home/herdr/sessions/w"
    endpoints=" ".join(f"({direction} unix-socket (path-literal {q(sockets/name)}))"
                       for direction in ("local","remote") for name in ("herdr.sock","herdr-client.sock"))
    return f"""(version 1)
(deny default)
(import "system.sb")
(deny network*)
(deny mach-lookup)
(deny user-preference-read user-preference-write)
(deny file-read* (subpath "/private/etc") (subpath "/private/var/db/DarwinDirectory"))
(deny file-write* (subpath "/cores"))
(allow file-read* file-map-executable (subpath "/bin") (subpath "/usr/bin") (literal {q(herdr)}))
(allow file-read* file-map-executable process-exec* (literal {shell}) (literal {cli}))
(allow file-read-metadata (path-ancestors {cli}))
(allow file-read* (literal {q(runtime.parent/"status.txt")}))
(allow file-read-metadata (path-ancestors {q(herdr)}) (path-ancestors {q(runtime)}))
(allow file-read* file-write* (subpath {q(runtime)}))
(deny file-link)
(deny file-write-create (vnode-type SYMLINK))
(allow network* {endpoints})
(allow process-fork)
(allow process-exec* (subpath "/bin") (subpath "/usr/bin") (literal {q(herdr)}))
(allow signal (target self) (target same-sandbox))
(allow sysctl-read (sysctl-name-prefix "hw.") (sysctl-name "kern.osrelease"))
(allow pseudo-tty)
(allow file-read* file-write* file-ioctl (literal "/dev/ptmx") (literal "/dev/tty"))
(allow file-read* file-write* file-ioctl (require-all (regex "^/dev/ttys[0-9]*$") (extension "com.apple.sandbox.pty")))
"""


def environment(base):
    runtime=base/"r"
    home=runtime/"home"
    return {"HOME":str(home),"XDG_CONFIG_HOME":str(home),"TMPDIR":str(runtime/"tmp"),
            "PATH":str(base/"bin")+":/usr/bin:/bin","SHELL":str(base/"project-shell"),"LANG":"en_US.UTF-8","TERM":"xterm-256color",
            "HERDR_DISABLE_SOUND":"1","BASH_SILENCE_DEPRECATION_WARNING":"1","HISTFILE":"/dev/null"}


def prefix(base,herdr):
    return ["/usr/bin/sandbox-exec","-f",str(base/"profile.sb"),herdr,"--session","w"]


def write_shell(base,herdr):
    shell=base/"project-shell"
    shell.write_text('#!/bin/bash\nexec /bin/bash --noprofile --norc -i\n')
    shell.chmod(0o500)
    directory=base/"bin"
    directory.mkdir(mode=0o700)
    cli=directory/"herdr"
    # This directory is outside the writable tree. Never add the host's bin
    # directory or create an alias that launches a second TUI inside a pane.
    cli.write_text("""#!/bin/sh
case "$#:$1:$2:$3" in
  0:::|1:--help::|1:-h::)
    printf '%s\\n' '이 셸은 이미 프로젝트의 Herdr 패널 안에 있습니다.' \\
      'Ctrl+B를 눌렀다 놓은 뒤 ? 도움말 / v 좌우 분할 / - 상하 분할 / c 새 탭 (이름 확인 후 Enter)' \\
      '조회: herdr workspace list | tab list | pane list | pane current --current | agent list | --version'
    exit 0 ;;
  1:--version::|1:-V::|2:workspace:list:|2:tab:list:|2:pane:list:|2:agent:list:|3:pane:current:--current) ;;
  *) printf '%s\\n' '이 프로젝트의 조회 명령과 Herdr 화면 단축키를 사용하세요. herdr --help' >&2; exit 2 ;;
esac
""" + "exec "+shlex.quote(herdr)+' --session w "$@"\n')
    cli.chmod(0o500)


def attach(base,herdr):
    # ttyd allocated this PTY outside the Herdr server's sandbox. Give only
    # this frontend the character device corresponding to its inherited fd.
    device=os.ttyname(0)
    if not re.fullmatch(r"/dev/ttys[0-9]+",device): raise ValueError("Private PTY missing")
    info=os.lstat(device)
    if not stat.S_ISCHR(info.st_mode) or not os.path.samestat(info,os.fstat(0)):
        raise ValueError("Private PTY changed")
    sb=profile(base/"r",herdr)+f'\n(allow file-read* file-write-data file-ioctl (literal "{device}"))'
    args=["/usr/bin/sandbox-exec","-p",sb,herdr,"--session","w"]
    os.chdir(base/"r/work")
    os.execve(args[0],args,environment(base))


def coalition(pid):
    lib=ctypes.CDLL("/usr/lib/libproc.dylib")
    ids=(ctypes.c_uint64*5)()
    if lib.proc_pidinfo(pid,20,0,ctypes.byref(ids),ctypes.sizeof(ids))!=ctypes.sizeof(ids):
        return 0
    return ids[0]


def purge_members(group):
    """Only signal PID versions whose kernel resource coalition matches our private job."""
    lib=ctypes.CDLL("/usr/lib/libproc.dylib")
    if not group or group==coalition(os.getpid()):
        raise RuntimeError("Invalid terminal process group")
    for _ in range(12):
        count=lib.proc_listallpids(None,0)+128
        pids=(ctypes.c_int*count)()
        length=lib.proc_listallpids(pids,ctypes.sizeof(pids))
        members=0
        for pid in pids[:length]:
            if pid<=1 or coalition(pid)!=group:
                continue
            info=ctypes.create_string_buffer(56)
            if lib.proc_pidinfo(pid,17,0,info,56)!=56 or coalition(pid)!=group:
                continue
            audit=(ctypes.c_uint32*8)()
            audit[5]=pid
            audit[7]=int.from_bytes(info.raw[32:36],sys.byteorder)
            lib.proc_signal_with_audittoken(ctypes.byref(audit),signal.SIGKILL)
            members+=1
        if not members: return
        time.sleep(.08)


def over_storage_limit(directory):
    """Count allocated session data through directory FDs; ignore link targets."""
    count=used=0
    try:
        for _,dirs,names,fd in os.fwalk(directory,follow_symlinks=False):
            count+=len(names)+len(dirs)
            if count>12000: return True
            for name in names:
                try: info=os.stat(name,dir_fd=fd,follow_symlinks=False)
                except FileNotFoundError: continue
                if stat.S_ISREG(info.st_mode): used+=info.st_size
                if used>96*1024*1024: return True
        return False
    except OSError:
        return True


def supervise(base,herdr,end,duration):
    # The job is transient; no plist or installed LaunchAgent is created. The
    # external supervisor survives a gateway crash, receiving EOF on stdin.
    label="local.gongbang.terminal."+base.name
    job="gui/"+str(os.getuid())+"/"+label
    group=0
    ctl=["/bin/launchctl"]
    env=environment(base)
    try:
        subprocess.run([*ctl,"submit","-l",label,"--","/usr/bin/env","-i",
                        *(k+"="+v for k,v in env.items()),"/bin/sh","-c",
                        'umask 077; ulimit -c 0 && ulimit -f 8192 && ulimit -n 128 && ulimit -t 7200 && cd "$1" && shift && exec "$@"',
                        "terminal",str(base/"r/work"),*prefix(base,herdr),"server"],
                       stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,timeout=5,check=True)
        limit=time.monotonic()+min(6,duration)
        while time.monotonic()<limit:
            info=subprocess.run([*ctl,"print",job],capture_output=True,timeout=2)
            pid=re.search(rb"(?m)^\s*pid = (\d+)\s*$",info.stdout)
            if pid:
                group=coalition(int(pid[1]))
                if group and group!=coalition(os.getpid()): break
                group=0
            time.sleep(.05)
        if not group: return
        print("ready",flush=True)
        deadline=time.monotonic()+duration
        check_at=time.monotonic()+5
        while True:
            remaining=min(end-time.time(),deadline-time.monotonic())
            if remaining<=0 or select.select([sys.stdin],[],[],min(1,remaining))[0]:
                break
            if time.monotonic()>=check_at:
                if over_storage_limit(base/"r"): break
                check_at=time.monotonic()+5
    finally:
        subprocess.run([*ctl,"remove",label],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,timeout=4)
        if group: purge_members(group)
        shutil.rmtree(base,ignore_errors=True)


@dataclass
class Session:
    token: str
    host: str
    name: str
    base: Path
    herdr: str
    expires: float
    deadline: float
    identity: str
    root: Path
    roots: dict
    guardian: object=None
    stop: threading.Event=field(default_factory=threading.Event)
    lock: object=field(default_factory=threading.RLock)
    revisions: dict=field(default_factory=dict)
    seen: dict=field(default_factory=dict)
    stamps: dict=field(default_factory=dict)
    retained: set=field(default_factory=set)
    conflicts: set=field(default_factory=set)
    pending: dict=field(default_factory=dict)
    streams: set=field(default_factory=set)
    partial: bool=False
    saved: int=0
    verify_at: float=0
    report: str=""


def source_layout(host,name):
    import project_groups as groups
    import workspace_files as ws
    import terminal_sandbox as sandbox
    groups.key(name)
    if host=="group":
        cfg,root=groups.physical_group(name)
        folders={m["folder"] for m in cfg["members"] if m["folder"]}
        paths=lambda:ws.workspace_action("GET",["files"],{},cfg,root)
        revision=cfg["revision"]
    elif host=="mac" and groups.member_directory(name) is None:
        root=groups.root()/name
        folders=set()
        paths=lambda:ws.visible_names(root)
        revision=None
    else: raise ValueError("등록한 Mac 원본 프로젝트에서 터미널을 여세요.")
    roots={k:sandbox._fd_identity(root/k) for k in ("",*sorted(folders))}
    if host=="group" and cfg.get("mode")=="local":
        roots[""]=ws.local_identity(root,name)
    identity=hashlib.sha256(json.dumps([str(root),revision,roots],sort_keys=True).encode()).hexdigest()
    return root,roots,identity,paths


def source(s, action, path, **body):
    import files
    import workspace_files as ws
    import terminal_sandbox as sandbox
    if not sandbox._allowed(path,TEXT_FORMATS): raise ValueError("터미널에서 편집할 수 없는 파일입니다.")
    first, sep, rest=path.partition("/")
    key=first if sep and first in s.roots else ""
    root=s.root/key
    # Never modify the gateway's running Python application via its own checkout.
    import project_ops
    protected=(Path(__file__).resolve().parent,project_ops.data_dir().resolve())
    if action=="save" and any(p in (s.root/path).parents for p in protected):
        raise ValueError("실행 중인 공방 서비스 파일은 터미널에서 변경할 수 없습니다.")
    return files.source_file(root,action,dict(body,path=rest if key else path),permit_part=ws.allowed,
                             permit_directory=ws.regular_dir,check_content=checked_text,
                             expected_identity=s.roots[key])


def checked_text(value):
    from files import terminal_text
    from workspace_files import text_check
    from model_input import checked_model_input
    terminal_text(value)
    text_check(value)
    checked_model_input(value)


def seed(s,paths):
    from terminal_sandbox import _allowed
    used=0
    for path in paths():
        if not _allowed(path,TEXT_FORMATS): continue
        if len(s.revisions)>=MAX_FILES or used>=MAX_BYTES:
            s.partial=True
            break
        try: item=source(s,"read",path)
        except (ValueError,OSError): continue
        value=item["text"].encode()
        dest=s.base/"r/work"/path
        dest.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        dest.write_bytes(value)
        s.revisions[path]=s.seen[path]=item["revision"]
        used+=len(value)


def recover(s,path,value):
    from project_ops import data_dir
    recovery=data_dir()/"terminal-recovery"
    recovery.mkdir(mode=0o700,parents=True,exist_ok=True)
    directory=recovery/s.token
    directory.mkdir(mode=0o700,exist_ok=True)
    target=directory/path
    target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=target.parent,delete=False) as out:
        out.write(value)
    os.replace(out.name,target)


def synchronize(s, force=False):
    import files
    import project_groups as groups
    import workspace_files as ws
    import terminal_sandbox as sandbox
    work=s.base/"r/work"
    if time.monotonic()>=s.verify_at:
        if source_layout(s.host,s.name)[2]!=s.identity:
            raise ValueError("원본 프로젝트가 변경되었습니다.")
        s.verify_at=time.monotonic()+5
    count=0
    seen_paths=set()
    for path,stamp in ws.visible_names(work,metadata=True):
        count+=1
        if count>MAX_SCAN: raise ValueError("작업 폴더의 파일 수 한도를 초과했습니다.")
        if not sandbox._allowed(path,TEXT_FORMATS): continue
        seen_paths.add(path)
        if s.stamps.get(path)==stamp and path not in s.pending:
            continue
        try:
            item=files.source_file(work,"read",{"path":path},permit_part=ws.allowed,permit_directory=ws.regular_dir,
                                   check_content=checked_text)
        except (ValueError,OSError):
            s.conflicts.add(path)
            s.stamps[path]=stamp
            continue
        s.stamps[path]=stamp
        rev=item["revision"]
        if s.seen.get(path)==rev:
            s.pending.pop(path,None)
            continue
        if not force and s.pending.get(path)!=rev:
            s.pending[path]=rev
            continue
        s.pending.pop(path,None)
        lock=("workspace/" if s.host=="group" else "")+groups.key(s.name)
        with groups.role_lock(lock,False),ws.edit_lock(s.root,True):
            if s.stop.is_set() or time.time()>=s.expires or time.monotonic()>=s.deadline:
                return
            if source_layout(s.host,s.name)[2]!=s.identity:
                raise ValueError("원본 프로젝트가 변경되었습니다.")
            try:
                original=source(s,"save",path,text=item["text"],revision=s.revisions.get(path))
            except (ValueError,OSError):
                recover(s,path,item["text"])
                s.conflicts.add(path)
            else:
                s.revisions[path]=original["revision"]
                s.saved+=1
                s.conflicts.discard(path)
        s.seen[path]=rev
    for path in list(s.pending):
        if path not in seen_paths: s.pending.pop(path,None)
    s.retained=set(s.revisions)-seen_paths
    report=(f"원본 저장 {s.saved}개 · 대기 {len(s.pending)}개\n"
            +"".join("충돌: "+p+"\n" for p in sorted(s.conflicts)[:60])
            +"".join("원본 유지: "+p+"\n" for p in sorted(s.retained)[:60]))
    if report!=s.report:
        (s.base/"status.txt").write_text(report)
        s.report=report


def status(token):
    with registry: s=sessions.get(token)
    if not s: return {}
    with s.lock:
        sync={"saved":s.saved,"pending":len(s.pending),"conflicts":sorted(s.conflicts)[:60],
              "retainedOriginals":sorted(s.retained)[:60]}
        if s.conflicts:
            from project_ops import data_dir
            recovery=data_dir()/"terminal-recovery"/s.token
            if recovery.is_dir(): sync["recoveryPath"]=str(recovery)
        return {"copyMode":"write-through","network":"none","files":len(s.revisions),"partial":s.partial,"sync":sync}


def active(token):
    with registry: s=sessions.get(token)
    return bool(s and s.guardian and s.guardian.poll() is None and not s.stop.is_set()
                and time.time()<s.expires and time.monotonic()<s.deadline)


def close(token):
    with registry: s=sessions.pop(token,None)
    if not s: return False
    with s.lock:
        if not s.stop.is_set() and time.time()<s.expires:
            with suppress(OSError,ValueError): synchronize(s,force=True)
        s.stop.set()
        for proc in s.streams:
            with suppress(OSError): proc.stdin.close()
        if s.guardian:
            with suppress(OSError): s.guardian.stdin.close()
    if s.guardian:
        with suppress(subprocess.TimeoutExpired): s.guardian.wait(timeout=8)
        s.guardian.stdout.close()
    return True


def monitor(s):
    try:
        while not s.stop.wait(1):
            if not active(s.token): break
            with s.lock: synchronize(s)
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    finally: close(s.token)


def open_session(host,name,run,expires=None):
    import terminal_sandbox as sandbox
    if sys.platform!="darwin" or not opening.acquire(blocking=False):
        raise ValueError("Mac의 Herdr 터미널을 지금 열 수 없습니다.")
    base=None
    state=None
    try:
        herdr=str(Path(sandbox._program("herdr")).resolve())
        sandbox._program("ttyd")
        root,roots,identity,paths=source_layout(host,name)
        end=min(time.time()+TTL,expires if expires is not None else float("inf"))
        if end<=time.time(): raise ValueError("터미널 확인 시간이 만료되었습니다.")
        base=Path(tempfile.mkdtemp(prefix="gb-h-",dir="/private/tmp"))
        state=Session("gb-"+secrets.token_hex(12),host,name,base,herdr,end,time.monotonic()+end-time.time(),identity,root,roots)
        with registry:
            if len(sessions)>=4: raise ValueError("열린 터미널 수가 한도에 도달했습니다.")
            sessions[state.token]=state
        for path in ("r/work","r/tmp","r/home/herdr"):
            (base/path).mkdir(mode=0o700,parents=True)
        write_shell(base,herdr)
        (base/"status.txt").write_text("원본 연결을 확인하는 중입니다.\n")
        (base/"r/work/.gongbang-status").symlink_to(base/"status.txt")
        (base/"profile.sb").write_text(profile(base/"r",herdr))
        (base/"r/home/herdr/config.toml").write_text('onboarding = false\n[update]\nversion_check = false\nmanifest_check = false\n[ui]\nsidebar_start_collapsed = true\nsidebar_collapsed_mode = "hidden"\n')
        seed(state,paths)
        if source_layout(host,name)[2]!=identity: raise ValueError("원본 프로젝트가 바뀌었습니다.")
        guard=subprocess.Popen([sys.executable,"-I",str(Path(__file__).resolve()),"--guard",str(base),herdr,
                                str(end),str(max(0,end-time.time()))],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL,env=sandbox._env(),cwd="/",start_new_session=True)
        state.guardian=guard
        if not select.select([guard.stdout],[],[],8)[0] or guard.stdout.readline()!=b"ready\n":
            raise ValueError("Mac에서 전용 Herdr 세션을 시작하지 못했습니다.")
        limit=min(time.monotonic()+5,state.deadline)
        while time.monotonic()<limit:
            result=subprocess.run(prefix(base,herdr)+["workspace","create","--cwd",str(base/"r/work"),"--label",name],
                                  env=environment(base),cwd=base/"r/work",stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
            if not result.returncode: break
            time.sleep(.05)
        else: raise ValueError("Herdr 프로젝트 패널을 만들 수 없습니다.")
        threading.Thread(target=monitor,args=(state,),daemon=True).start()
        return dict(status(state.token),available=True,active=True,expiresAt=int(end),ttyd="/terminal-stream/"+state.token+"/")
    except BaseException:
        if state: close(state.token)
        if base: shutil.rmtree(base,ignore_errors=True)
        raise
    finally: opening.release()


@contextmanager
def transport(token):
    import terminal_sandbox as sandbox
    with registry: s=sessions.get(token)
    if not active(token) or source_layout(s.host,s.name)[2]!=s.identity:
        close(token)
        raise ValueError("등록한 터미널이 닫혔거나 원본 폴더가 바뀌었습니다.")
    mount="/terminal-stream/"+token
    with tempfile.TemporaryDirectory(prefix="gb-ui-",dir="/private/tmp") as tmp:
        sock=Path(tmp)/"t.sock"
        args=[sandbox._program("ttyd"),"-i",str(sock),"-H","X-Gongbang-Owner","-O","-W","-q","-b",mount,
              "-t","titleFixed=프로젝트 터미널",sys.executable,"-I",str(Path(__file__).resolve()),"--attach",
              str(s.base),s.herdr]
        with s.lock:
            if s.stop.is_set() or len(s.streams)>=6: raise ValueError("연결 한도를 확인하세요.")
            proc=subprocess.Popen([sys.executable,"-I",str(Path(sandbox.__file__).resolve()),"--watch",str(s.deadline),
                                  str(s.expires),*args],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                  env={"HOME":tmp,"TMPDIR":tmp,"PATH":"/usr/bin:/bin","LANG":"en_US.UTF-8"},
                                  cwd="/",start_new_session=True)
            s.streams.add(proc)
        try:
            limit=min(s.deadline,time.monotonic()+5)
            while not sock.is_socket():
                if time.monotonic()>=limit or proc.poll() is not None or s.stop.is_set():
                    raise ValueError("Herdr 화면에 연결하지 못했습니다.")
                time.sleep(.025)
            sock.chmod(0o600)
            yield mount+"/",str(sock)
        finally:
            with s.lock:
                s.streams.discard(proc)
                proc.stdin.close()
            try: proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError): os.killpg(proc.pid,signal.SIGKILL)
                proc.wait()


if __name__=="__main__":
    if sys.argv[1]=="--guard": supervise(Path(sys.argv[2]),sys.argv[3],float(sys.argv[4]),float(sys.argv[5]))
    elif sys.argv[1]=="--attach": attach(Path(sys.argv[2]),sys.argv[3])
