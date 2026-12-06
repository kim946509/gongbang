"""Run one Codex turn in a room's private native thread store."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import tempfile
import uuid

from assistant_chat import codex_tool_limits
from model_input import checked_model_input


def _uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Codex 대화 저장 폴더의 소유자와 접근 권한을 확인하세요.")
    return path.resolve()


def _execute(args, prompt, env, cwd):
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          cwd=cwd, env=env, text=True, errors="replace", start_new_session=True, umask=0o077) as proc:
        try:
            output, _ = proc.communicate(prompt, timeout=180)
        except BaseException:
            # The npm launcher can supervise a separate native binary and tool host.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise
        if proc.returncode:
            raise ValueError("Codex 대화에 연결하지 못했습니다. 실행기 로그인과 세션 상태를 확인하세요.")
    return output


@contextlib.contextmanager
def _native_home(room):
    # The thread index stores absolute rollout paths. CODEX_HOME must keep the same name across turns.
    home = _private_directory(room / "native")
    try:
        yield home
    finally:
        for entry in home.iterdir():
            if entry.name in ("sessions", "session_index.jsonl"):
                continue
            if entry.is_symlink() or not entry.is_dir():
                entry.unlink()
            else:
                shutil.rmtree(entry)


def run_session(prompt, env, directory, session_id, *, web=False, schema=None, require_search=True):
    """Return (answer, native UUID). Caller serializes turns and rolls back rejected turns."""
    prompt = checked_model_input(prompt)
    room = _private_directory(Path(directory))
    binding = room / "thread-id"
    if binding.is_symlink() or (session_id is None and binding.exists()) or (session_id is not None and
            (not _uuid(session_id) or not binding.is_file() or binding.read_text() != session_id)):
        raise ValueError("이 대화방에 연결된 Codex 세션을 확인하세요.")
    state = _private_directory(room / "state")
    work = _private_directory(room / "work")
    with tempfile.TemporaryDirectory(prefix="gongbang-codex-") as temp, _native_home(room) as home:
        scratch = Path(temp)
        # Only rollouts and the room index survive the turn. CLI caches, logs and socket paths are temporary.
        _private_directory(home / "sessions")
        child_env = {key: env[key] for key in ("HOME","PATH","TMPDIR","LANG","LC_ALL","CODEX_API_KEY") if key in env}
        child_env["CODEX_HOME"] = str(home)
        if not child_env.get("CODEX_API_KEY"):
            owner = Path(env.get("CODEX_HOME") or Path(env.get("HOME") or Path.home()) / ".codex").resolve()
            if not (owner / "auth.json").is_file():
                raise ValueError("Codex 대화용 CLI 로그인 또는 API 키 설정을 확인하세요.")
            # Codex resolves auth.json before atomic token refresh. Use the owner's matching locks as well.
            for name in ("auth.json","auth.lock","auth.json.lock"):
                (home / name).symlink_to(owner / name)
        args = ["codex","exec"]
        if session_id is not None:
            args.append("resume")
        args.extend(["--ignore-user-config","--ignore-rules","--skip-git-repo-check",*codex_tool_limits(web=web),
                     "-c","sqlite_home="+json.dumps(str(state)), "-c","log_dir="+json.dumps(str(scratch / "log")),
                     "--json","-o",str(scratch / "answer")])
        if schema is not None:
            definition = scratch / "schema.json"
            definition.write_text(json.dumps(schema))
            args.extend(["--output-schema",str(definition)])
        if session_id is not None:
            args.append(session_id)
        args.append("-")
        events = [json.loads(line) for line in _execute(args,prompt,child_env,work).splitlines() if line.strip()]
        ids = [e.get("thread_id") for e in events if e.get("type")=="thread.started"]
        if (len(ids)!=1 or not _uuid(ids[0]) or session_id is not None and ids[0]!=session_id
                or not any(e.get("type")=="turn.completed" for e in events)):
            raise ValueError("Codex가 이 대화방의 응답을 완료하지 못했습니다.")
        if web and require_search and not any(e.get("type")=="item.completed" and e.get("item",{}).get("type")=="web_search" for e in events):
            raise ValueError("이번 응답에서 실제 웹 검색을 확인하지 못했습니다. 다시 요청하세요.")
        output = scratch / "answer"
        if not output.is_file() or output.stat().st_size>200000 or not (answer:=output.read_text().strip()):
            raise ValueError("Codex 대화 응답을 확인할 수 없습니다.")
        if session_id is None:
            with binding.open("x") as handle:
                os.fchmod(handle.fileno(),0o600)
                handle.write(ids[0])
        return answer, ids[0]
