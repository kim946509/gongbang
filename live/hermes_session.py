"""One native, tool-free Hermes SDK turn. Only the room's own SQLite transcript persists."""
import base64
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile


_NATIVE_ID = re.compile(r"[0-9]{8}_[0-9]{6}_[0-9a-f]{6,32}")


def _worker_command(executable, env):
    path = shutil.which(executable, path=env.get("PATH"))
    if not path:
        raise ValueError("Hermes 실행기를 찾지 못했습니다.")
    python = Path(path).resolve().with_name("python")
    if python.is_file() and (python.parent.parent / "pyvenv.cfg").is_file():
        return [str(python), "-I", str(Path(__file__).resolve())]
    # Native source installations own their Python and dependency bootstrap. Keep
    # it verbatim and replace only its terminal module dispatch with our script.
    out = subprocess.run([path, "--print-runtime-command", "--module", "site"], capture_output=True,
                         env=env, text=True, timeout=15, check=True)
    cmd = json.loads(out.stdout)
    entry = "runpy.run_module('site', run_name='__main__', alter_sys=True)"
    if not (isinstance(cmd, list) and len(cmd) == 4 and cmd[1:3] == ["-I", "-c"] and cmd[3].endswith(entry)):
        raise ValueError("이 Hermes 설치의 SDK 실행 방식을 확인하지 못했습니다.")
    discover = ("from pathlib import Path; from pm.environments import committed_venv; "
                "import json; root=Path(hermes_bootstrap.__file__).parent; "
                "print(json.dumps([str(root), str(committed_venv(root) / 'bin' / 'python')]))")
    # Discover the already-installed dependency generation under its installation
    # owner, independently of the selected credential profile or private room.
    install_env = {k: v for k, v in env.items() if k in ("HOME", "PATH", "LANG", "LC_ALL", "TMPDIR")}
    install_env["HERMES_DISABLE_LAZY_INSTALLS"] = "1"
    found = subprocess.run([*cmd[:3], cmd[3][:-len(entry)] + discover], env=install_env,
                           text=True, capture_output=True, timeout=15, check=True)
    root, python = map(Path, json.loads(found.stdout))
    if not python.is_file() or not (root / "run_agent.py").is_file():
        raise ValueError("설치된 Hermes SDK 환경을 확인하세요.")
    entry = ("import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); "
             "runpy.run_path(sys.argv.pop(1),run_name='__main__')")
    return [str(python), "-I", "-c", entry, str(root), str(Path(__file__).resolve())]


def _call(command, mode, payload, env, cwd):
    with subprocess.Popen([*command, mode], cwd=cwd, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                          start_new_session=True, umask=0o077) as proc:
        try:
            output, _ = proc.communicate(json.dumps(payload), timeout=180)
        except BaseException:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise
        if proc.returncode:
            raise ValueError("Hermes 인증 또는 대화 실행에 실패했습니다. 프로필과 모델을 확인하세요.")
    return json.loads(output)


def _jwt_identity(token):
    # Claims are used only to partition a model's own issued credential, never
    # to authenticate a user. Expiration, issue time and token IDs rotate.
    if not isinstance(token, str) or token.count(".") != 2:
        return None
    try:
        segment = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
    except (ValueError, UnicodeError):
        return None
    if not isinstance(claims, dict):
        return None
    auth = claims.get("https://api.openai.com/auth")
    account = auth if isinstance(auth, dict) else {}
    parts = [claims.get("iss"), claims.get("sub"), account.get("chatgpt_account_id"), account.get("chatgpt_user_id")]
    if any(isinstance(value, str) and value for value in parts[1:]):
        return ["claims", *parts]
    return None


def _account_identity(runtime, state=None):
    key = runtime["api_key"]
    principal = _jwt_identity(key)
    if principal:
        return principal
    # Some providers issue opaque access tokens and put identity in their
    # ID token or credential metadata. Match the actual selected credential.
    if isinstance(state, dict):
        tokens = state.get("tokens")
        records = [tokens, state] if isinstance(tokens, dict) else [state]
        if any(key and key in (r.get("access_token"), r.get("agent_key")) for r in records):
            for record in records:
                principal = _jwt_identity(record.get("id_token"))
                if principal:
                    return principal
                for field in ("account_id", "user_id", "email"):
                    if isinstance(record.get(field), str) and record[field]:
                        return [field, record[field]]
    # Static keys and opaque grants without any verifiable owner stay bound to
    # the exact key. A changed unidentifiable grant starts a new conversation.
    return ["credential", hashlib.sha256(key.encode()).hexdigest()]


def _route_digest(profile, model, runtime, state=None):
    identity = [str(Path(profile).resolve()), model, runtime["provider"], runtime["api_mode"],
                runtime.get("base_url"), _account_identity(runtime, state)]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def _credentials(request):
    from hermes_constants import get_default_hermes_root
    from hermes_cli.profiles import resolve_profile_env
    profile = request["profile"]
    selected = Path(os.environ.get("HERMES_HOME") or get_default_hermes_root())
    if not profile and selected.parent.name != "profiles":
        sticky = get_default_hermes_root() / "active_profile"
        if sticky.is_file():
            profile = sticky.read_text(encoding="utf-8-sig").strip()
            if profile == "default":
                profile = ""
    if profile:
        os.environ["HERMES_HOME"] = resolve_profile_env(profile)
    from hermes_cli.config import load_config_readonly
    from hermes_cli.env_loader import load_hermes_dotenv
    from hermes_cli.left_core_migration import installs_held
    from hermes_cli.runtime_provider import resolve_runtime_provider
    from hermes_constants import parse_reasoning_effort
    explicit_key = os.environ.get(request["key"]) if request["key"] else None
    if request["key"] and not explicit_key:
        raise ValueError("프로필 인증 키가 없습니다.")
    load_hermes_dotenv(load_external_secrets=False)
    config = load_config_readonly()
    model_config = config.get("model") or {}
    model = request["model"] or model_config.get("default")
    provider = request["provider"] or model_config.get("provider")
    if not model:
        raise ValueError("Hermes 모델을 확인하세요.")
    with installs_held():
        runtime = resolve_runtime_provider(requested=provider, explicit_api_key=explicit_key, target_model=model)
    # Process-backed transports could start an unsandboxed tool runtime.
    if runtime.get("api_mode") not in ("codex_responses", "chat_completions", "anthropic_messages"):
        raise ValueError("이 Hermes 공급자 전송은 지원되지 않습니다.")
    profile = os.environ.get("HERMES_HOME") or get_default_hermes_root()
    state = None
    if not explicit_key and not _jwt_identity(runtime["api_key"]):
        pool = runtime.get("credential_pool")
        if pool:
            entry = next((e for e in pool.entries() if e.runtime_api_key == runtime["api_key"]), None)
            if entry is not None:
                state = entry.to_dict()
        elif runtime["provider"] == "openai-codex" or "oauth" in runtime["provider"] or runtime["provider"] == "nous":
            from hermes_cli.auth import _load_auth_store, _load_provider_state
            state = _load_provider_state(_load_auth_store(), runtime["provider"])
    credentials = dict(model=model, provider=runtime["provider"], api_mode=runtime["api_mode"],
                       base_url=runtime.get("base_url"), api_key=runtime["api_key"],
                       reasoning_config=parse_reasoning_effort((config.get("agent") or {}).get("reasoning_effort")))
    return {"binding": _route_digest(profile, model, runtime, state), "credentials": credentials}


def _turn(request):
    from agent.safe_worker_policy import _bind_safe_worker_policy
    _bind_safe_worker_policy(safe_mode=True, ignore_user_config=True, config={})
    from hermes_state import SessionDB
    from hermes_state_ids import new_session_id
    from run_agent import AIAgent
    ident = request["session"] or new_session_id()
    with SessionDB(Path(request["database"])) as db:
        history = db.get_messages_as_conversation(ident) if request["session"] and db.get_session(ident) else []
        if request["session"] and not history:
            raise ValueError("방의 Hermes 기록을 찾을 수 없습니다.")
        delta_count = 0

        def receive_delta(text):
            nonlocal delta_count
            if text:
                delta_count += 1
        worker = AIAgent(**request["credentials"], session_db=db, session_id=ident,
                         enabled_toolsets=[], skip_memory=True, skip_context_files=True,
                         skip_background_review=True, quiet_mode=True, platform="cli",
                         cwd=os.getcwd(), stream_delta_callback=receive_delta)
        try:
            if worker.tools or worker.valid_tool_names:
                raise ValueError("도구가 비활성화되지 않았습니다.")
            result = worker.run_conversation(request["prompt"], conversation_history=history)
            answer = result.get("final_response")
            if (result.get("failed") or result.get("error") or not isinstance(answer, str) or not answer.strip()
                    or len(answer) > 200000 or worker.session_id != ident):
                raise ValueError("Hermes가 답변을 완료하지 못했습니다.")
        finally:
            worker.close()
        transcript = db.get_messages_as_conversation(ident)
        if (not transcript or transcript[-1].get("role") != "assistant" or
                any(m.get("role") == "tool" or m.get("tool_calls") for m in transcript)):
            raise ValueError("Hermes 일반 대화 기록을 확인하지 못했습니다.")
        return {"answer": answer.strip(), "session": ident, "deltaCount": delta_count}


def _room(directory, session_id):
    room = Path(directory)
    room.mkdir(mode=0o700, exist_ok=True)
    info = room.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Hermes 대화 폴더의 권한을 확인하세요.")
    room = room.resolve()
    binding = room / "thread-id"
    database = room / "state.db"
    if binding.is_symlink() or any(entry.is_symlink() for entry in room.glob("state.db*")):
        raise ValueError("이 대화방에 연결된 Hermes 세션을 확인하세요.")
    if session_id is None:
        valid = not binding.exists() and not database.exists()
    else:
        valid = (isinstance(session_id, str) and _NATIVE_ID.fullmatch(session_id) and database.is_file()
                 and binding.is_file() and binding.read_text() == session_id)
    if not valid:
        raise ValueError("이 대화방에 연결된 Hermes 세션을 확인하세요.")
    return room


def prepare_session(env, *, agent, screen_route, provider, auth):
    """Resolve one exact credential for both the room binding and the subsequent turn."""
    route = screen_route or {}
    owner = {key: env[key] for key in ("HOME", "PATH", "TMPDIR", "LANG", "LC_ALL", "HERMES_HOME") if key in env}
    if route.get("home"):
        owner["HERMES_HOME"] = route["home"]
    owner["HERMES_DISABLE_LAZY_INSTALLS"] = "1"
    key = ""
    chosen = route.get("provider")
    if auth.get("method") == "env":
        chosen, key = {"OpenAI": ("openai-api", "OPENAI_API_KEY"),
                       "Anthropic": ("anthropic", "ANTHROPIC_API_KEY")}[provider]
        if key in env:
            owner[key] = env[key]
    with tempfile.TemporaryDirectory(prefix="gongbang-hermes-") as scratch:
        command = _worker_command(route.get("executable") or "hermes", owner)
        resolved = _call(command, "credentials", {"profile": agent.get("runnerProfile"), "provider": chosen,
                         "model": route.get("model"), "key": key}, owner, scratch)
    def invoke(prompt, directory, session_id):
        from model_input import checked_model_input
        return _complete(checked_model_input(prompt), _room(directory, session_id), session_id,
                         command, owner, resolved["credentials"])
    return resolved["binding"], invoke


def _complete(prompt, room, session_id, command, owner, credentials):
    with tempfile.TemporaryDirectory(prefix="gongbang-hermes-") as scratch:
        child = {key: owner[key] for key in ("PATH", "LANG", "LC_ALL") if key in owner}
        child.update(HOME=scratch, TMPDIR=scratch, HERMES_HOME=str(Path(scratch) / "hermes"),
                     HERMES_DISABLE_LAZY_INSTALLS="1", HERMES_SAFE_MODE="1", HERMES_IGNORE_USER_CONFIG="1", HERMES_IGNORE_RULES="1")
        result = _call(command, "turn", {"credentials": credentials, "prompt": prompt, "session": session_id,
                       "database": str(room / "state.db")}, child, scratch)
    ident = result["session"]
    if not _NATIVE_ID.fullmatch(ident) or session_id is not None and ident != session_id:
        raise ValueError("Hermes가 대화방의 세션을 확인하지 못했습니다.")
    if session_id is None:
        with (room / "thread-id").open("x") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(ident)
    return result["answer"], ident


def run_session(prompt, env, directory, session_id, *, agent, screen_route, provider, auth):
    from model_input import checked_model_input
    # The standalone entry refuses a foreign room or sensitive input before login.
    checked_model_input(prompt)
    _room(directory, session_id)
    _, invoke = prepare_session(env, agent=agent, screen_route=screen_route, provider=provider, auth=auth)
    return invoke(prompt, directory, session_id)


if __name__ == "__main__":
    # An anonymous pipe carries the resolved access credential to the next short-lived
    # process. No credential file or shared owner transcript is created for the turn.
    request = json.load(sys.stdin)
    execute = {"credentials": _credentials, "turn": _turn}[sys.argv[1]]
    with contextlib.redirect_stdout(sys.stderr):
        response = execute(request)
    print(json.dumps(response))
