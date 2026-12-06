"""Owner gateway for project-scoped terminals and the legacy local Herdr adapter."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager


_open_lock = threading.Lock()
_proxied_projects = {}
_project_lock = threading.Lock()
_opening_targets = set()


def _project(name):
    if not isinstance(name, str) or not re.fullmatch(r"[\w-][\w.-]{0,63}", name):
        raise ValueError("프로젝트 이름을 확인하세요.")
    from project_groups import member_directory, root as managed_root
    if member_directory(name) is not None:
        raise ValueError("연결된 원본 폴더의 프로젝트 그룹에서 터미널을 여세요.")
    root = managed_root()
    path = root / name
    if path.resolve() != path or not path.is_dir():
        raise ValueError("로컬 프로젝트 폴더를 찾을 수 없습니다.")
    return path


def _directory(host, name):
    if host == "group":
        from project_groups import workspace_directory
        return workspace_directory(name)
    if host == "mac":
        return _project(name)
    raise ValueError("등록되지 않은 터미널 호스트입니다.")


def _session(path, group=None):
    # A replacement project at the same pathname must get its own shell.
    info = path.stat()
    identity = f"{info.st_dev}/{info.st_ino}/{getattr(info, 'st_birthtime', '')}"
    if group is not None:
        identity = f"group/{group}/{path}/{identity}"
    return "gb-" + hashlib.sha256(os.fsencode(identity)).hexdigest()[:24]


def _env():
    # The daemon must not load desktop plugins or scan other agents' private
    # integration files when launchd starts it. Restore the user's environment
    # at the shell boundary, including for panes created inside the Herdr TUI.
    env = {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}
    profile = Path.home() / ".gongbang" / "herdr"
    env.update(GONGBANG_USER_HOME=str(Path.home()),
               GONGBANG_USER_SHELL=env.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell or "/bin/zsh",
               GONGBANG_USER_XDG=env.get("XDG_CONFIG_HOME", ""),
               HOME=str(profile), XDG_CONFIG_HOME=str(profile),
               SHELL=str(Path(__file__).resolve().with_name("project_shell.sh")))
    return env


def _binary(name):
    binary = shutil.which(name)
    if binary:
        return os.path.abspath(binary)
    directories = [Path.home() / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    if name == "ttyd":
        directories.append(Path.home() / ".local/share/gongbang/ttyd/bin")
    for directory in directories:
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _cli(prefix, *args, allow_stopped=False):
    proc = subprocess.run([*prefix, *args], env=_env(), stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=5)
    if proc.returncode == 0:
        return proc.stdout.decode(errors="replace")
    try:
        code = json.loads(proc.stderr).get("error", {}).get("code")
    except (AttributeError, ValueError):
        code = None
    if allow_stopped and code == "server_not_running":
        return None
    raise ValueError("터미널 작업을 완료하지 못했습니다. 다시 연결해 보세요.")


def _panes(prefix):
    listing = _cli(prefix, "pane", "list", allow_stopped=True)
    if listing is not None:
        return json.loads(listing)["result"]["panes"]
    return None


_PREVIOUS_PROFILE = "onboarding = false\n[update]\nversion_check = false\nmanifest_check = false\n"
_TERMINAL_PROFILE = _PREVIOUS_PROFILE + (
    '[ui]\nsidebar_start_collapsed = true\nsidebar_collapsed_mode = "hidden"\n'
)


def _prepare_profile():
    # Only migrate Gongbang's own unchanged default. A customized profile belongs to its user.
    directory = Path(_env()["XDG_CONFIG_HOME"]) / "herdr"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    config = directory / "config.toml"
    if config.is_symlink():
        return
    try:
        existing = config.read_text()
    except FileNotFoundError:
        existing = None
    if existing not in (None, _PREVIOUS_PROFILE):
        return
    with tempfile.NamedTemporaryFile(dir=directory, mode="w", delete=False) as temp:
        temp.write(_TERMINAL_PROFILE)
    try:
        os.replace(temp.name, config)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _open(prefix, path):
    with _open_lock:
        _prepare_profile()
        panes = _panes(prefix)
        if panes is None:
            process = subprocess.Popen([*prefix, "server"], cwd=path, env=_env(), start_new_session=True,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            deadline = time.monotonic() + 4
            try:
                while panes is None:
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise ValueError("터미널 세션을 시작하지 못했습니다. 다시 연결해 보세요.")
                    time.sleep(0.05)
                    panes = _panes(prefix)
            except BaseException:
                _stop_process(process)
                raise
            # The named server outlives a gateway restart. Reap it if it exits here.
            threading.Thread(target=process.wait, daemon=True).start()
        if not panes:
            _cli(prefix, "workspace", "create", "--cwd", str(path), "--label", path.name, "--no-focus")
            panes = _panes(prefix)
        return panes


def _state(target, prefix, panes, selected=None):
    if not panes:
        return {"available": True, "active": False}
    pane = _select(panes, selected) if selected else panes[0]
    text = _cli(prefix, "pane", "read", pane["pane_id"], "--source", "recent-unwrapped", "--lines", "160")
    state = {
        "available": True, "active": True, "pane": pane["terminal_id"], "text": text[-65536:],
        "panes": [{"id": p["terminal_id"], "label": p.get("label") or p["pane_id"]} for p in panes],
    }
    if _binary("ttyd"):
        session = prefix[-1]
        with _project_lock:
            _proxied_projects[session] = target
        state["ttyd"] = f"/terminal-stream/{session}/"
    return state


def _select(panes, selected):
    for pane in panes or ():
        if pane["terminal_id"] == selected:
            return pane
    raise ValueError("선택한 패널이 닫혔습니다. 터미널을 다시 여세요.")


def _herdr_request(method, parts, body, run):
    if list(parts[:2]) != ["api", "terminal"]:
        return None
    if len(parts) not in (4, 5) or method not in ("POST", "GET") or (len(parts) == 5 and method != "GET"):
        raise ValueError("터미널 요청을 확인하세요.")
    host, name = parts[2:4]
    if host == "mini":
        return {"available": False, "active": False, "message": "미니 PC의 터미널 연결이 설정되지 않았습니다."}
    from project_groups import key, role_lock
    ident = key(name)
    with role_lock("workspace/" + ident if host == "group" else ident, False):
        return _local_request(method, parts, body)


def _local_request(method, parts, body):
    host, name = parts[2:4]
    target = (host, name)
    path = _directory(*target)
    binary = _binary("herdr")
    if not binary:
        return {"available": False, "active": False, "message": "Mac에 터미널 서비스가 설치되어 있지 않습니다."}
    prefix = [binary, "--session", _session(path, name if host == "group" else None)]
    if method == "GET":
        return _state(target, prefix, _panes(prefix), parts[4] if len(parts) == 5 else None)

    action = body.get("action") if isinstance(body, dict) else None
    if action == "open":
        return _state(target, prefix, _open(prefix, path))
    if action not in ("new-pane", "run", "key"):
        raise ValueError("터미널 작업을 확인하세요.")
    panes = _panes(prefix)
    pane = _select(panes, body.get("pane"))
    if action == "new-pane":
        created = json.loads(_cli(prefix, "tab", "create", "--workspace", pane["workspace_id"],
                                  "--cwd", str(path), "--no-focus"))
        return _state(target, prefix, _panes(prefix), created["result"]["root_pane"]["terminal_id"])
    if action == "run":
        command = body.get("command")
        if (not isinstance(command, str) or not command.strip() or len(command.encode()) > 1023
                or any(ord(c) < 32 or ord(c) == 127 for c in command)):
            raise ValueError("명령어는 제어 문자 없이 한 줄, 1023바이트 이하로 입력하세요.")
        _cli(prefix, "pane", "run", pane["pane_id"], command)
    else:
        key = body.get("key")
        if key not in ("ctrl+c", "enter"):
            raise ValueError("지원하지 않는 터미널 키입니다.")
        _cli(prefix, "pane", "send-keys", pane["pane_id"], key)
    return _state(target, prefix, panes, pane["terminal_id"])


@contextmanager
def _proxy_transport(session):
    with _project_lock:
        target = _proxied_projects.get(session)
    if target is None:
        raise ValueError("프로젝트 터미널 화면에서 다시 연결하세요.")
    host, name = target
    path = _directory(host, name)
    if _session(path, name if host == "group" else None) != session:
        raise ValueError("프로젝트가 변경되었습니다. 터미널을 다시 여세요.")
    with _open_lock:
        _prepare_profile()
    with _ttyd_transport(path, session) as upstream:
        yield upstream


@contextmanager
def _ttyd_transport(path, session):
    herdr, ttyd = _binary("herdr"), _binary("ttyd")
    if not herdr or not ttyd:
        raise ValueError("Mac에 대화형 터미널 서비스가 설치되어 있지 않습니다.")
    prefix = [herdr, "--session", session]
    if not _panes(prefix):
        raise ValueError("먼저 프로젝트 터미널을 여세요.")
    mount = "/terminal-stream/" + session
    # /tmp keeps the AF_UNIX pathname below macOS's sun_path limit. mkdtemp
    # creates a private 0700 directory; ttyd never binds a TCP interface.
    with tempfile.TemporaryDirectory(prefix="gb-ttyd-", dir="/tmp") as directory:
        sock = Path(directory) / "tty.sock"
        args = [ttyd, "-i", str(sock), "-H", "X-Gongbang-Owner", "-O", "-W", "-q", "-b", mount,
                "-t", "titleFixed=프로젝트 터미널",
                herdr, "session", "attach", session]
        proc = subprocess.Popen(args, env=_env(), cwd=path, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 4
            while not sock.is_socket():
                if proc.poll() is not None or time.monotonic() >= deadline:
                    raise ValueError("터미널에 연결할 수 없습니다. 다시 열어 보세요.")
                time.sleep(0.05)
            sock.chmod(0o600)
            yield mount + "/", str(sock)
        finally:
            _stop_process(proc)


def _stop_process(proc):
    proc.terminate()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def terminal_request(method, parts, body, run, *, browser=None):
    if list(parts[:2]) != ["api","terminal"]:
        return None
    import terminal_access as access
    if len(parts)!=4 or parts[2] not in ("mac","group","mini"):
        raise ValueError("프로젝트 터미널 경로를 확인하세요.")
    from project_groups import key
    host,name=parts[2:]
    key(name)
    target=(host,name)
    if method=="POST" and isinstance(body,dict) and body.get("action")=="close":
        if set(body)!={"action","session"} or not isinstance(body["session"],str):
            raise ValueError("종료할 터미널을 확인하세요.")
        from terminal_sandbox import revoke_session
        access.remove_mount(browser,target,body["session"])
        revoke_session(body["session"])
        return {"available":True,"active":False,"requiresCode":not access.authorized(browser)}
    existing=access.current(browser,target)
    if existing:
        from terminal_sandbox import is_active
        if not is_active(existing[0]):
            existing=None
    if method=="GET":
        if existing:
            session,expires=existing
            from terminal_sandbox import session_status
            return dict(session_status(session),available=True,active=True,requiresCode=False,
                        expiresAt=expires,ttyd="/terminal-stream/"+session+"/")
        return {"available":True,"active":False,"requiresCode":not access.authorized(browser)}
    if method!="POST" or not isinstance(body,dict) or body.get("action")!="open" or set(body)-{"action","code"}:
        raise ValueError("프로젝트 터미널 열기를 선택하세요.")
    if not access.authorized(browser):
        raise access.TerminalDenied("터미널을 열려면 소유자 확인이 필요합니다.")
    if existing:
        return terminal_request("GET",parts,None,run,browser=browser)
    import terminal_sandbox
    opening=(browser,target)
    with _open_lock:
        if opening in _opening_targets:
            raise ValueError("이 프로젝트의 터미널을 여는 중입니다. 잠시 후 상태를 확인하세요.")
        _opening_targets.add(opening)
    try:
        if access.current(browser,target):
            current=terminal_request("GET",parts,None,run,browser=browser)
            if current["active"]:
                return current
        state=terminal_sandbox.open_session(host,name,run,expires=access.authorized_until(browser))
        session=state["ttyd"].split("/")[2]
        try:
            state["expiresAt"]=access.remember(browser,target,session,state["expiresAt"])
        except access.TerminalDenied:
            terminal_sandbox.revoke_session(session)
            raise
        return dict(state,requiresCode=False)
    finally:
        with _open_lock:
            _opening_targets.discard(opening)
