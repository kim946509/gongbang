"""Short-lived, non-networked project terminals. The gateway supplies authentication."""
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time


TTL = 900
IMAGE = "python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"
LABEL = "io.gongbang.project-terminal.v1"
MAX_SESSIONS = 4
MAX_FILES = 180
MAX_BYTES = 4 * 1024 * 1024
USER = "65534:65534"
# The container's immutable UID-0 timer owns PID 1. The UID-65534 shell
# cannot stop it. Wall time also bounds the session after a VM suspend.
CONTAINER_TIMER = """import sys,time
end = float(sys.argv[1])
limit = time.monotonic() + float(sys.argv[2])
while (remaining := min(end - time.time(), limit - time.monotonic())) > 0:
    time.sleep(min(1, remaining))
"""
_sessions = {}
_lock = threading.Lock()
_opening = threading.BoundedSemaphore(2)


def _program(name):
    custom=os.environ.get("GONGBANG_"+name.upper()+"_BIN") if name in ("herdr","ttyd") else None
    if custom:
        path=Path(custom)
        if path.is_absolute() and path.is_file() and os.access(path,os.X_OK): return str(path)
        raise ValueError("설정한 터미널 실행 파일의 경로를 확인하세요.")
    paths = [shutil.which(name), Path.home()/".local/bin"/name, Path.home()/".docker/bin"/name, Path("/opt/homebrew/bin")/name,
             Path("/usr/local/bin")/name]
    if name == "ttyd":
        paths.append(Path.home()/".local/share/gongbang/ttyd/bin/ttyd")
    for candidate in paths:
        if candidate and Path(candidate).is_file() and os.access(candidate,os.X_OK):
            return str(Path(candidate).absolute())
    raise ValueError("Mac에 프로젝트 터미널 실행기가 준비되지 않았습니다.")


def _docker():
    for path in (Path.home()/".docker/run/docker.sock",Path("/var/run/docker.sock")):
        if path.is_socket():
            return [_program("docker"),"--host","unix://"+str(path)]
    raise ValueError("Mac의 로컬 Docker 엔진을 찾을 수 없습니다.")


def _env():
    return {k:os.environ[k] for k in ("HOME","PATH","LANG","LC_ALL","TMPDIR") if k in os.environ}


def _command(docker, *args, data=None, timeout=12):
    proc=subprocess.run([*docker,*args],input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                        env=_env(),cwd="/",timeout=timeout)
    if proc.returncode:
        raise ValueError("격리 터미널의 Docker 작업을 마치지 못했습니다. 로컬 엔진과 터미널 이미지를 확인하세요.")
    return proc.stdout.decode().strip()


def _fd_identity(path):
    import files
    with files.directory_fd(path) as fd:
        return files.directory_identity(fd)


def _sources(host, name, run):
    """Return a registration identity and read-only adapters. No project program is invoked."""
    import files
    import project_groups as groups
    import projects
    import workspace_files as ws

    groups.key(name)
    if host == "mini":
        def invoke(action, **body):
            return projects.invoke(run,host,action,{"project":name,**body})
        identity=invoke("terminal-identity")["identity"]
        if not isinstance(identity,str) or not re.fullmatch("[a-f0-9]{64}",identity):
            raise ValueError("원격 프로젝트의 등록 정보를 확인할 수 없습니다.")
        return identity,lambda:invoke("files",terminalIdentity=identity),lambda p:invoke("read",path=p,terminalIdentity=identity)["text"]
    if host == "group":
        config,root=groups.physical_group(name)
        folders={m["folder"] for m in config["members"] if m["folder"]}
        paths=lambda:ws.workspace_action("GET",["files"],{},config,root)
        version=config["revision"]
    elif host == "mac":
        if groups.member_directory(name) is not None:
            raise ValueError("실제 개발 폴더가 연결된 프로젝트 그룹에서 터미널을 여세요.")
        root=groups.root()/name
        folders=set()
        paths=lambda:ws.visible_names(root)
        version=None
    else:
        raise ValueError("등록된 터미널 호스트를 선택하세요.")
    identities={folder:_fd_identity(root/folder) for folder in ("",*sorted(folders))}
    if host=="group" and config.get("mode")=="local":
        identities[""]=ws.local_identity(root,name)
    binding=hashlib.sha256(json.dumps([str(root),version,identities],sort_keys=True).encode()).hexdigest()
    def read(path):
        head,sep,rest=path.partition("/")
        folder=head if sep and head in folders else ""
        return files.source_file(root/folder,"read",{"path":rest if folder else path},permit_part=ws.allowed,
                                 permit_directory=ws.regular_dir,check_content=ws.text_check,
                                 expected_identity=identities[folder])["text"]
    return binding,paths,read


def _allowed(path, extra=()):
    import workspace_files as ws
    from project_developer import EXTENSIONS, PROTECTED
    if not isinstance(path,str) or len(path)>350:
        return False
    parts=path.split("/")
    if any(not ws.allowed(p) or p.casefold() in PROTECTED or not p.isprintable() for p in parts):
        return False
    if any(re.search(r"credential|secret|password|passwd|private.?key|access.?token|api.?key|(?:^|[-_.])auth(?:[-_.]|$)",
                     part,re.I) for part in parts):
        return False
    return Path(path).suffix.lower() in EXTENSIONS|{".md",".swift",".rs",".go",".c",".cpp",".h",".rb"}|set(extra)


def _snapshot(host, name, run):
    from files import terminal_text
    from model_input import checked_model_input
    from workspace_files import text_check
    identity,paths,read=_sources(host,name,run)
    buffer=io.BytesIO()
    count=size=0
    partial=False
    deadline=time.monotonic()+32
    with tarfile.open(fileobj=buffer,mode="w") as tar:
        for path in paths():
            if time.monotonic()>deadline or count>=MAX_FILES:
                partial=True
                break
            if not _allowed(path):
                continue
            try:
                value=read(path)
                if not isinstance(value,str) or "\0" in value:
                    continue
                text_check(value)
                checked_model_input(value)
                terminal_text(value)
            except (ValueError,OSError):
                continue
            raw=value.encode()
            if len(raw)>60000:
                continue
            if size+len(raw)>MAX_BYTES:
                partial=True
                break
            entry=tarfile.TarInfo(path)
            entry.size=len(raw)
            entry.mode=0o600
            tar.addfile(entry,io.BytesIO(raw))
            size+=len(raw)
            count+=1
    if _sources(host,name,run)[0]!=identity:
        raise ValueError("프로젝트가 변경되었습니다. 다시 열어 주세요.")
    return identity,buffer.getvalue(),count,partial


@dataclass
class _Session:
    token: str
    host: str
    name: str
    identity: str
    run: object
    docker: list
    container: str
    expires: float
    deadline: float
    stopped: threading.Event = field(default_factory=threading.Event)
    processes: set = field(default_factory=set)


def is_active(session):
    import terminal_workspace
    if terminal_workspace.active(session):
        return True
    with _lock:
        state=_sessions.get(session)
        return bool(state and not state.stopped.is_set()
                    and time.monotonic()<state.deadline and time.time()<state.expires)


def revoke_session(session):
    import terminal_workspace
    if terminal_workspace.close(session):
        return
    with _lock:
        state=_sessions.pop(session,None)
        if state is None:
            return
        state.stopped.set()
        for proc in state.processes:
            with suppress(OSError):
                proc.stdin.close()
    with suppress(OSError,ValueError,subprocess.SubprocessError):
        _command(state.docker,"rm","-f",state.container)


def _valid(state):
    if state.stopped.is_set() or time.monotonic()>=state.deadline or time.time()>=state.expires:
        return False
    try:
        return _sources(state.host,state.name,state.run)[0]==state.identity
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        return False


def _monitor(state):
    try:
        while not state.stopped.wait(max(0,min(5,state.deadline-time.monotonic()))):
            if not _valid(state):
                break
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        pass
    finally:
        revoke_session(state.token)


def session_status(session):
    import terminal_workspace
    return terminal_workspace.status(session)


def open_session(host,name,run,expires=None):
    if host in ("mac","group"):
        import terminal_workspace
        return terminal_workspace.open_session(host,name,run,expires)
    from project_ops import data_dir
    if not _opening.acquire(blocking=False):
        raise ValueError("터미널을 준비 중입니다. 잠시 후 다시 시도하세요.")
    cid=None
    try:
        _program("ttyd")
        docker=_docker()
        identity,archive,count,partial=_snapshot(host,name,run)
        folder=data_dir()
        folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        with (folder/"terminal-sandbox.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            existing=_command(docker,"ps","-aq","--filter","label="+LABEL)
            if len(existing.splitlines())>=MAX_SESSIONS:
                raise ValueError("열려 있는 격리 터미널 수가 한도에 도달했습니다.")
            duration=min(TTL,expires-time.time()) if expires is not None else TTL
            if duration<=0: raise ValueError("터미널 확인 시간이 만료되었습니다.")
            deadline=time.monotonic()+duration
            expires=time.time()+duration
            cid=_command(docker,"run","--detach","--rm","--pull=never","--label",LABEL,
                         "--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges",
                         "--pids-limit","64","--cpus","0.5","--memory","128m","--memory-swap","128m",
                         "--shm-size","4m","--ulimit","nofile=128:128","--ulimit","core=0:0","--log-driver","none",
                         "--tmpfs","/workspace:rw,nosuid,nodev,size=32m,mode=0700,uid=65534,gid=65534",
                         "--tmpfs","/tmp:rw,nosuid,nodev,size=8m,mode=1777","--user","0:0",
                         "--entrypoint","/usr/local/bin/python",IMAGE,"-I","-c",CONTAINER_TIMER,str(expires),str(TTL))
        if not re.fullmatch("[a-f0-9]{64}",cid):
            cid=None
            raise ValueError("격리 터미널 생성 결과를 확인할 수 없습니다.")
        _command(docker,"exec","-i","--user",USER,"--workdir","/workspace",cid,"/bin/tar","-xf","-",data=archive)
        token="gb-"+secrets.token_hex(12)
        state=_Session(token,host,name,identity,run,docker,cid,expires,deadline)
        if not _valid(state):
            raise ValueError("터미널을 여는 동안 프로젝트가 변경되었습니다.")
        with _lock:
            _sessions[token]=state
        threading.Thread(target=_monitor,args=(state,),daemon=True).start()
        cid=None
        return {"available":True,"active":True,"ttyd":"/terminal-stream/"+token+"/","expiresAt":int(expires),
                "files":count,"partial":partial,"copyMode":"disposable","network":"none"}
    finally:
        if cid:
            with suppress(OSError,ValueError,subprocess.SubprocessError):
                _command(docker,"rm","-f",cid)
        _opening.release()


def _watch_ttyd(deadline, expires, command):
    # EOF means the gateway closed the scope or exited. An idle ttyd also expires independently.
    proc=subprocess.Popen(command,stdin=subprocess.DEVNULL)
    try:
        while proc.poll() is None:
            remaining=min(deadline-time.monotonic(),expires-time.time())
            if remaining<=0 or select.select([sys.stdin],[],[],min(1,remaining))[0]:
                break
    finally:
        proc.terminate()
        try: proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@contextmanager
def transport(session):
    import terminal_workspace
    if terminal_workspace.status(session):
        with terminal_workspace.transport(session) as binding:
            yield binding
        return
    with _lock:
        state=_sessions.get(session)
    if not state or not _valid(state):
        if state: revoke_session(session)
        raise ValueError("터미널 세션이 만료되었거나 프로젝트가 변경되었습니다.")
    mount="/terminal-stream/"+session
    with tempfile.TemporaryDirectory(prefix="gb-sbox-",dir="/tmp") as directory:
        sock=Path(directory)/"tty.sock"
        args=[_program("ttyd"),"-i",str(sock),"-H","X-Gongbang-Owner","-O","-W","-q","-b",mount,
              "-t","titleFixed=프로젝트 터미널",*state.docker,"exec","-it","--user",USER,
              "--workdir","/workspace","--env","HOME=/tmp","--env","TERM=xterm-256color",state.container,"/bin/sh","-i"]
        with _lock:
            if state.stopped.is_set() or len(state.processes)>=6:
                raise ValueError("터미널 세션을 연결할 수 없습니다.")
            proc=subprocess.Popen([sys.executable,"-I",str(Path(__file__).resolve()),"--watch",str(state.deadline),
                                   str(state.expires),*args],
                                  stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                  cwd="/",env=_env(),start_new_session=True)
            state.processes.add(proc)
        try:
            until=min(state.deadline,time.monotonic()+5)
            while not sock.is_socket():
                if proc.poll() is not None or state.stopped.is_set() or time.monotonic()>=until:
                    raise ValueError("격리 터미널 연결을 열 수 없습니다.")
                time.sleep(.025)
            sock.chmod(0o600)
            yield mount+"/",str(sock)
        finally:
            with _lock:
                state.processes.discard(proc)
                proc.stdin.close()
            try: proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError): os.killpg(proc.pid,signal.SIGKILL)
                proc.wait()


if __name__=="__main__" and sys.argv[1:2]==["--watch"]:
    _watch_ttyd(float(sys.argv[2]),float(sys.argv[3]),sys.argv[4:])
