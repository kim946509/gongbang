"""Central catalog and host-side skill manager. The gateway supplies run(host, argv).

GET /api/catalog/{tools,agents,settings} reads a section. POST to tools or
agents creates a record; POST to /<id> edits it and /<id>/delete deletes it.
POST tools/<id>/<host> accepts action install, disable, enable or remove.
Screen assignments are fixed. POST settings updates name, or a single
provider (provider, method = cli/env/clear, ref = environment variable name).
"""
import base64
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import select
import time
import shutil
import sqlite3
import stat
import subprocess
import sys
from urllib.parse import urlsplit
import uuid

HOSTS = {"mac": "Mac", "mini": "미니 PC"}
ENGINES = ("Hermes", "Claude Code", "OpenCode", "Codex CLI")
PROVIDERS = {"OpenAI": "Codex CLI", "Anthropic": "Claude Code"}
CHAT_COMMANDS = {"Codex CLI": "codex", "Hermes": "hermes", "Claude Code": "claude"}
KINDS = ("skill", "plugin", "mcp")
SCREENS = {
    "도구": "호스트별 도구와 설치 상태를 관리합니다.", "호스트": "설치된 도구와 연결 상태를 설명합니다.",
    "ERD": "테이블 관계와 근거를 설명합니다.", "Git": "커밋과 변경 내용을 검토합니다.",
    "테스트": "테스트 결과를 설명합니다.", "배포": "배포 대상과 실행 환경을 설명합니다.",
    "소스 흐름": "요청이 소스를 통과하는 경로를 설명합니다.", "소스": "프로젝트 소스 수정을 돕습니다.",
    "개요": "장비와 서비스를 살펴봅니다.", "프로젝트": "프로젝트별 실행 상태를 정리하고, 등록 가능한 작업 폴더를 확인해 프로젝트 등록을 제안합니다. 소유자가 승인한 등록을 처리합니다.",
    "호스트 목록": "연결된 장비를 확인합니다.", "정보": "프로젝트의 소스와 자원을 설명합니다.",
    "에이전트": "사용자 대화 에이전트를 추가하고 등록된 역할을 수정합니다.", "로그": "로그의 오류와 경고를 살펴봅니다.",
    "모니터링": "서비스 상태와 측정 기록을 확인합니다.", "문서 작성": "요청에 맞는 문서를 작성합니다.",
    "웹 검색": "질문을 조사하고 출처를 정리합니다.", "쇼핑": "구매 조건과 상품을 비교합니다.",
}
ID = re.compile(r"[0-9a-f]{32}")
SKILL_ROOT = ".codex/skills"
STORE = ".codex/.gongbang-skills"
NOFOLLOW = os.O_NOFOLLOW
MAX_FILE = 2 * 1024 * 1024


def field(data, key, limit, required=False):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValueError(f"{key} 입력을 확인하세요.")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{key} 입력이 필요합니다.")
    return value


def choice(value, choices):
    if value not in tuple(choices):
        raise ValueError("지원하지 않는 선택입니다.")
    return value


def http_url(value):
    try:
        url = urlsplit(value)
        return (url.scheme in ("http", "https") and bool(url.hostname) and
                url.username is None and url.password is None and
                not re.search(r"[\s\\\x00-\x1f]", value))
    except ValueError:
        return False


def registration(kind, value):
    if not value:
        return ""
    token = r"[a-z0-9][a-z0-9_.-]{0,79}"
    if kind == "plugin":
        if not re.fullmatch(token + "@" + token, value) or ".." in value:
            raise ValueError("설정된 마켓플레이스의 플러그인@마켓플레이스 ID를 입력하세요.")
    elif kind == "mcp":
        if not http_url(value):
            raise ValueError("MCP의 HTTPS 주소를 확인하세요.")
        parsed = urlsplit(value)
        if parsed.scheme != "https" or parsed.query or parsed.fragment or parsed.port == 0:
            raise ValueError("MCP는 인증 정보와 쿼리가 없는 HTTPS 주소로 등록하세요.")
    return value


def _cli(*args, as_json=False):
    try:
        result = subprocess.run(["codex", *args], cwd=Path.home(), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Mac의 Codex CLI와 응답 상태를 확인하세요.") from exc
    if result.returncode:
        raise ValueError("Codex 등록 요청에 실패했습니다. 설치 기록과 마켓플레이스를 확인하세요.")
    return json.loads(result.stdout) if as_json else None


def _rpc(method, params):
    """Call the CLI over its local stdio protocol. Never return raw config to the API."""
    try:
        proc = subprocess.Popen(["codex", "app-server", "--listen", "stdio://"], cwd=Path.home(),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise ValueError("Mac에서 Codex CLI를 실행할 수 없습니다.") from exc
    with proc:
        buffer = bytearray()
        deadline = time.monotonic() + 15

        def send(message):
            proc.stdin.write(json.dumps(message).encode() + b"\n")
            proc.stdin.flush()

        def request(ident, op, body):
            send({"id": ident, "method": op, "params": body})
            while True:
                newline = buffer.find(b"\n")
                if newline >= 0:
                    answer = json.loads(buffer[:newline])
                    del buffer[:newline+1]
                    if answer.get("id") == ident:
                        if "error" in answer:
                            raise ValueError("Codex 설정이 변경되었거나 적용할 수 없습니다. 새로고침하세요.")
                        return answer["result"]
                    continue
                if len(buffer) > 8 * 1024 * 1024 or not select.select([proc.stdout], [], [], max(0, deadline-time.monotonic()))[0]:
                    raise ValueError("Codex 설정 응답이 지연되거나 너무 큽니다.")
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    raise ValueError("Codex 설정 연결이 종료되었습니다.")
                buffer.extend(chunk)
        try:
            request(1, "initialize", {"clientInfo": {"name": "gongbang", "version": "1"}})
            send({"method": "initialized"})
            return request(2, method, params)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()


def _profile():
    doc = _rpc("config/read", {"includeLayers": True})
    root = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).resolve()
    config_file = root / "config.toml"
    if config_file.is_symlink():
        raise ValueError("연결된 Codex 설정 파일은 관리할 수 없습니다.")
    user = next((layer for layer in doc["layers"] if layer["name"].get("type") == "user"
                 and layer["name"].get("profile") is None and Path(layer["name"]["file"]).resolve() == config_file), None)
    if user is None:
        if config_file.exists():
            raise ValueError("Codex 사용자 설정 계층을 확인하세요.")
        user = {"config": {}, "version": None}
    return root, user, [layer["config"] for layer in doc["layers"] if layer != user]


def _plugin_cache(root, selector):
    plugin, market = selector.split("@")
    folder = root / "plugins" / "cache" / market / plugin
    if folder.resolve() != folder:
        raise ValueError("다른 위치에 연결된 플러그인 캐시입니다.")
    if not folder.exists():
        return ""
    if not folder.is_dir():
        raise ValueError("플러그인 캐시의 경로를 확인하세요.")
    digest = hashlib.sha256()
    count = 0
    for base, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(dirs + files):
            path = Path(base) / name
            info = path.lstat()
            count += 1
            if count > 40000:
                raise ValueError("플러그인 캐시 파일 수 제한을 초과했습니다.")
            digest.update(json.dumps([str(path.relative_to(folder)), info.st_mode, info.st_ino,
                                      info.st_size, info.st_mtime_ns]).encode())
    return digest.hexdigest()


def _observed(tool, profile):
    root, layer, others = profile
    plugin = tool["kind"] == "plugin"
    group = "plugins" if plugin else "mcp_servers"
    name = tool["registration"] if plugin else "gongbang-" + tool["id"]
    config = layer["config"].get(group, {}).get(name)
    inherited = any(name in cfg.get(group, {}) for cfg in others)
    cache = _plugin_cache(root, name) if plugin else ""
    if inherited or (plugin and bool(cache) != (config is not None)):
        return "conflict", "", group, name
    if config is None:
        return "absent", "", group, name
    protected = dict(config)
    enabled = protected.pop("enabled", True)
    fingerprint = hashlib.sha256(json.dumps([str(root), group, name, protected, cache],
                                            sort_keys=True).encode()).hexdigest()
    return ("active" if enabled else "disabled"), fingerprint, group, name


def _manage_cli(con, tool, action):
    selector = registration(tool["kind"], tool.get("registration", ""))
    if not selector:
        raise ValueError("먼저 플러그인 ID 또는 MCP HTTPS 주소를 설정하세요.")
    copy_id = "mac/" + tool["id"]
    receipt = get(con, "copies", copy_id)
    def forget():
        con.execute("DELETE FROM placements WHERE id=? AND host='mac'", (tool["id"],))
        con.execute("DELETE FROM records WHERE section='copies' AND id=?", (copy_id,))
        return {"state": "absent"}
    if action == "forget":
        return forget()
    profile = _profile()
    state, digest, group, name = _observed(tool, profile)
    if state == "conflict" or (state != "absent" and (not receipt or digest != receipt.get("fingerprint"))):
        raise ValueError("다른 등록이거나 설치 내용이 변경되었습니다. Mac 설정을 유지했습니다.")
    if state == "absent" and action == "remove":
        return forget()
    if state == "absent":
        if action != "install":
            raise ValueError("먼저 도구를 설치하세요.")
        if tool["kind"] == "plugin":
            market = selector.split("@")[1]
            markets = _cli("plugin", "marketplace", "list", "--json", as_json=True)
            if market not in {m["name"] for m in markets["marketplaces"]}:
                raise ValueError("Mac Codex CLI에 설정된 마켓플레이스를 선택하세요.")
        # Record intent before crossing the CLI boundary. An interrupted install
        # with an unknown occupant is a conflict; never adopt it on retry.
        con.execute("INSERT OR IGNORE INTO placements VALUES(?,'mac')", (tool["id"],))
        put(con, "copies", {"id": copy_id, "definition": tool})
        con.commit()
        con.execute("BEGIN IMMEDIATE")
        if get(con, "tools", tool["id"]) != tool or not get(con, "copies", copy_id):
            raise ValueError("처리 중 도구 정의가 변경되었습니다. 새로고침하세요.")
        profile = _profile()
        if _observed(tool, profile)[0] != "absent":
            raise ValueError("처리 중 다른 등록이 생겼습니다. 새로고침하세요.")
        if tool["kind"] == "plugin":
            _cli("plugin", "add", selector, "--json", as_json=True)
        else:
            # Use a versioned local config write to register only the HTTPS
            # transport, without invoking an OAuth login or launching a server.
            _rpc("config/value/write", {"keyPath": group + "." + json.dumps(name), "value": {"url": selector},
                                       "mergeStrategy": "replace", "expectedVersion": profile[1]["version"]})
        state, digest, _, _ = _observed(tool, _profile())
        if state != "active":
            raise ValueError("설치 결과가 예상과 다릅니다. Mac 설정을 확인하세요.")
        put(con, "copies", {"id": copy_id, "definition": tool, "fingerprint": digest})
        return {"state": state}
    if action == "remove":
        if tool["kind"] == "plugin":
            _cli("plugin", "remove", selector, "--json", as_json=True)
        else:
            _cli("mcp", "remove", name)
        if _observed(tool, _profile())[0] != "absent":
            raise ValueError("Mac에서 제거 결과를 확인하세요.")
        return forget()
    desired = "disabled" if action == "disable" else "active"
    if state != desired:
        _rpc("config/value/write", {"keyPath": group + "." + json.dumps(name) + ".enabled",
                                   "value": desired == "active", "mergeStrategy": "replace",
                                   "expectedVersion": profile[1]["version"]})
        state, check, _, _ = _observed(tool, _profile())
        if state != desired or check != digest:
            raise ValueError("Mac에서 도구 설정을 다시 확인하세요.")
    return {"state": desired}


def skill_text(tool):
    # The CLI slug is stable even when the display name contains spaces or Hangul.
    slug = "gongbang-" + tool["id"]
    return ("---\nname: " + slug + "\ndescription: " +
            json.dumps(tool["description"], ensure_ascii=False) + "\n---\n\n" +
            tool["content"] + "\n").encode()


@contextlib.contextmanager
def directory(parent, name, create=False):
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def link_state(root, name, target):
    try:
        return "active" if os.readlink(name, dir_fd=root) == target else "conflict"
    except FileNotFoundError:
        return "disabled"
    except OSError:
        return "conflict"


def apply_skill(action, tool):
    """Only manage our exact bytes and symlink. Never follow a destination symlink."""
    ident = tool["id"]
    if not ID.fullmatch(ident):
        raise ValueError("잘못된 스킬 ID입니다.")
    expected = skill_text(tool)
    name = "gongbang-" + ident
    target = "../.gongbang-skills/" + ident
    with contextlib.ExitStack() as stack:
        enter = stack.enter_context
        home = enter(directory(None, Path.home()))
        try:
            codex = enter(directory(home, ".codex", action == "install"))
            store = enter(directory(codex, ".gongbang-skills", action == "install"))
        except FileNotFoundError:
            if action == "remove":
                return {"state": "absent"}
            raise
        try:
            root = enter(directory(codex, "skills", action in ("install", "enable")))
        except FileNotFoundError:
            root = None
        fcntl.flock(store, fcntl.LOCK_EX)
        state = link_state(root, name, target) if root is not None else "disabled"
        try:
            folder = enter(directory(store, ident))
        except FileNotFoundError:
            if action == "remove" and state != "active":
                return {"state": "absent"}
            if action != "install" or state != "disabled":
                raise ValueError("관리 스킬 파일을 확인하세요.")
            stage = ".install-" + uuid.uuid4().hex
            os.mkdir(stage, 0o700, dir_fd=store)
            folder = enter(directory(store, stage))
            try:
                fd = os.open("SKILL.md", os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600, dir_fd=folder)
                with os.fdopen(fd, "wb") as out:
                    out.write(expected)
                os.rename(stage, ident, src_dir_fd=store, dst_dir_fd=store)
            except BaseException:
                if "SKILL.md" in os.listdir(folder):
                    os.unlink("SKILL.md", dir_fd=folder)
                os.rmdir(stage, dir_fd=store)
                raise
        if state == "conflict":
            raise ValueError("대상 경로에 다른 도구가 있습니다.")
        if os.listdir(folder) != ["SKILL.md"]:
            raise ValueError("관리 폴더에 다른 파일이 있습니다.")
        fd = os.open("SKILL.md", os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW, dir_fd=folder)
        with os.fdopen(fd, "rb") as inp:
            if not stat.S_ISREG(os.fstat(fd).st_mode) or inp.read(len(expected) + 1) != expected:
                raise ValueError("스킬 내용이 변경되었습니다. 호스트의 파일을 확인하세요.")
        if action in ("install", "enable"):
            if state == "disabled":
                os.symlink(target, name, dir_fd=root)
            return {"state": "active"}
        if state == "active":
            os.unlink(name, dir_fd=root)
        if action == "remove":
            trash = ".remove-" + uuid.uuid4().hex
            os.rename(ident, trash, src_dir_fd=store, dst_dir_fd=store)
            os.unlink("SKILL.md", dir_fd=folder)
            os.rmdir(trash, dir_fd=store)
            return {"state": "absent"}
        return {"state": "disabled"}


def read_file(path, limit=MAX_FILE, prefix=False):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("일반 파일이 아닙니다.")
        data = stream.read(limit if prefix else limit + 1)
        if len(data) > limit:
            raise ValueError("파일 크기 제한을 초과했습니다.")
        return data.decode("utf-8", errors="replace")


def frontmatter(path):
    lines = read_file(path, 8192, prefix=True).splitlines()
    fields = {}
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            match = re.match(r"^(name|description|source|homepage|repository):\s*(.*)$", line)
            if match:
                key, val = match.groups()
                if val.startswith('"'):
                    try:
                        val = json.loads(val)
                    except ValueError:
                        pass
                if isinstance(val, str) and val not in (">", "|"):
                    fields[key] = val.strip("'")[:600]
    return fields


def discover():
    home = Path.home()
    items, warnings, managed = [], [], {}
    def add(kind, name, engine, path, metadata=None, state="configured"):
        metadata = metadata or {}
        source = next((v for k in ("homepage", "repository", "source", "websiteURL")
                       for v in [metadata.get(k)] if isinstance(v, str) and http_url(v)), "")
        items.append(dict(kind=kind, name=str(name)[:160], engine=engine,
                          path="~/" + str(path.relative_to(home)), source=source,
                          version=str(metadata.get("version") or "")[:80],
                          description=str(metadata.get("description") or "")[:600], state=state))

    def examine(path, reader):
        try:
            reader()
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            warnings.append("~/" + str(path.relative_to(home)))

    # Read names and public metadata only. Commands, arguments and credentials
    # from runner configuration are never included in the response.
    roots = [(SKILL_ROOT, "Codex CLI"), (".agents/skills", "공유"),
             (".claude/skills", "Claude Code"), (".hermes/skills", "Hermes"),
             (".config/opencode/skills", "OpenCode")]
    for relative, engine in roots:
        root = home / relative
        def skills():
            for child in sorted(root.iterdir()):
                if root == home / SKILL_ROOT and child.name.startswith("gongbang-"):
                    ident = child.name[9:]
                    if ID.fullmatch(ident) and child.is_symlink() and os.readlink(child) == "../.gongbang-skills/" + ident:
                        continue
                paths = [child / "SKILL.md"]
                if child.name == ".system" or (engine == "Hermes" and child.is_dir() and not paths[0].is_file()):
                    paths = sorted(child.glob("*/SKILL.md"))
                for path in paths:
                    def skill():
                        meta = frontmatter(path)
                        add("skill", meta.get("name") or path.parent.name, engine, path, meta, "installed")
                    if path.is_file():
                        examine(path, skill)
        examine(root, skills)
    store = home / STORE
    def copies():
        for folder in store.iterdir():
            ident = folder.name
            if not ID.fullmatch(ident):
                continue
            link = home / SKILL_ROOT / ("gongbang-" + ident)
            state = "disabled"
            if os.path.lexists(link):
                state = "active" if link.is_symlink() and os.readlink(link) == "../.gongbang-skills/" + ident else "conflict"
            digest = ""
            if not folder.is_symlink() and folder.is_dir() and [p.name for p in folder.iterdir()] == ["SKILL.md"]:
                md = folder / "SKILL.md"
                if not md.is_symlink():
                    digest = hashlib.sha256(read_file(md).encode()).hexdigest()
            managed[ident] = {"state": state, "digest": digest}
    examine(store, copies)

    path = home / ".codex/config.toml"
    def codex():
        raw = read_file(path)
        try:
            import tomllib
        except ImportError:
            # Python 3.9 system installs can read ordinary named TOML tables.
            tables = re.split(r"(?m)^[ \t]*\[", raw)[1:]
            for table in tables:
                header, _, values = table.partition("\n")
                match = re.fullmatch(r'''\s*(mcp_servers|plugins)\s*\.\s*("[^"]+"|'[^']+'|[\w-]+)\s*\]\s*(?:#.*)?''', header)
                if match:
                    group, key = match.groups()
                    disabled = re.search(r"(?m)^\s*enabled\s*=\s*false\s*(?:#.*)?$", values)
                    add("mcp" if group == "mcp_servers" else "plugin", key.strip('"\''), "Codex CLI", path,
                        state="disabled" if disabled else "configured")
            return
        data = tomllib.loads(raw)
        for group, kind in (("mcp_servers", "mcp"), ("plugins", "plugin")):
            for name, meta in data.get(group, {}).items():
                add(kind, name, "Codex CLI", path, state="disabled" if meta.get("enabled") is False else "configured")
    examine(path, codex)
    for relative, engine, key, kind in (
        (".claude.json", "Claude Code", "mcpServers", "mcp"),
        (".config/opencode/opencode.json", "OpenCode", "mcp", "mcp"),
        (".config/opencode/opencode.json", "OpenCode", "plugin", "plugin"),
        (".claude/settings.json", "Claude Code", "enabledPlugins", "plugin"),
    ):
        path = home / relative
        def config():
            entries = json.loads(read_file(path)).get(key, {})
            for name in entries:
                if isinstance(name, str):
                    settings = entries.get(name) if isinstance(entries, dict) else None
                    off = settings is False or (isinstance(settings, dict) and settings.get("enabled") is False)
                    add(kind, name, engine, path, state="disabled" if off else "configured")
        examine(path, config)
    path = home / ".hermes/config.yaml"
    def hermes_mcp():
        # Read direct keys of the server mapping. Do not deserialize YAML tags
        # or expose nested environment and transport configuration.
        block = re.search(r"(?m)^mcp_servers:[ \t]*(?:#.*)?\n((?:[ \t]+[^\n]*\n?|\n)*)", read_file(path))
        if block:
            indent = None
            for line in block[1].splitlines():
                match = re.match(r"""^( +)([\w.-]+|"[^"]+"|'[^']+')\s*:""", line)
                if match:
                    indent = len(match[1]) if indent is None else indent
                    if len(match[1]) == indent:
                        add("mcp", match[2].strip('"\''), "Hermes", path)
    examine(path, hermes_mcp)
    for relative, engine in ((".codex/plugins/cache/*/*/*/.codex-plugin/plugin.json", "Codex CLI"),
                             (".hermes/plugins/*/plugin.yaml", "Hermes")):
        for path in sorted(home.glob(relative)):
            def plugin():
                meta = json.loads(read_file(path)) if path.suffix == ".json" else {}
                if isinstance(meta.get("interface"), dict):
                    meta["websiteURL"] = meta["interface"].get("websiteURL")
                name = meta.get("name") or path.parent.name
                add("plugin", name, engine, path, meta, "installed")
            examine(path, plugin)
    return {"items": items, "managed": managed, "warnings": sorted(set(warnings))}


def host_main():
    try:
        action, arg = sys.argv[1:]
        if action == "discover":
            result = discover()
        else:
            choice(action, ("install", "remove", "disable", "enable"))
            result = apply_skill(action, json.loads(base64.b64decode(arg)))
    except (OSError, ValueError) as exc:
        result = {"error": str(exc) if isinstance(exc, ValueError) else "호스트의 경로와 접근 권한을 확인하세요."}
    print(json.dumps(result, ensure_ascii=False))


def invoke(run, host, action, body=None):
    payload = base64.b64encode(json.dumps(body, ensure_ascii=False).encode()).decode()
    result = json.loads(run(host, ["python3", "-c", Path(__file__).read_text(), action, payload]))
    if "error" in result:
        raise ValueError(result["error"])
    return result


@contextlib.contextmanager
def database():
    data = Path(os.environ.get("GONGBANG_DATA", Path.home() / "Library/Application Support/Gongbang/data"))
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(data / "catalog.sqlite", timeout=30)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS records(section TEXT, id TEXT, doc TEXT NOT NULL, PRIMARY KEY(section,id))")
        con.execute("CREATE TABLE IF NOT EXISTS placements(id TEXT, host TEXT, PRIMARY KEY(id,host))")
        con.execute("BEGIN IMMEDIATE")
        if not get(con, "settings", "account"):
            put(con, "settings", dict(id="account", name="소유자", providers={}))
            for name, duty in (("스키마 분석가", "테이블 관계와 근거 파일을 정리합니다."),
                               ("도구 조사원", "도구 후보와 출처를 조사합니다."), ("초안 작성자", "문서 초안을 작성합니다.")):
                put(con, "agents", new_agent(name, duty, "worker", "Hermes"))
        ensure_system_agents(con)
        yield con


def new_agent(name, duty, kind, engine, ident=None):
    return dict(id=ident or uuid.uuid4().hex, type=kind, engine=engine, duty=duty, name=name,
                source="", credential="", runnerProfile="", write=False)


def get(con, section, ident):
    row = con.execute("SELECT doc FROM records WHERE section=? AND id=?", (section, ident)).fetchone()
    return json.loads(row[0]) if row else None


def put(con, section, doc):
    con.execute("INSERT OR REPLACE INTO records VALUES(?,?,?)", (section, doc["id"], json.dumps(doc)))


def records(con, section):
    return [json.loads(row[0]) for row in con.execute("SELECT doc FROM records WHERE section=? ORDER BY rowid", (section,))]


def ensure_system_agents(con):
    """Freeze existing assignments once. Keep their IDs when repairing a missing row."""
    saved = get(con, "settings", "system_agents")
    fixed = dict(saved["screens"]) if saved else {}
    previous = {b["id"]: b.get("agent") for b in records(con, "bindings")}
    kinds = {a["id"]: a.get("type") for a in records(con, "agents")}
    for screen, duty in SCREENS.items():
        ident = fixed.get(screen) or previous.get(screen)
        if not isinstance(ident, str) or not ID.fullmatch(ident) or kinds.get(ident) not in (None, "dialogue"):
            ident = uuid.uuid4().hex
        if ident not in kinds:
            name = {"소스": "Codex", "에이전트": "에이전트 관리자", "문서 작성": "문서 작성가",
                    "웹 검색": "리서처", "쇼핑": "쇼핑 도우미"}.get(screen, screen + " 에이전트")
            agent = new_agent(name, duty, "dialogue", "Codex CLI" if screen == "소스" else "Hermes", ident)
            agent["write"] = screen == "도구"
            put(con, "agents", agent)
            kinds[ident] = "dialogue"
        fixed[screen] = ident
        if previous.get(screen) != ident:
            put(con, "bindings", {"id": screen, "agent": ident})
    if not saved or fixed != saved["screens"]:
        put(con, "settings", {"id": "system_agents", "screens": fixed})
    # Preserve imported custom duties and agents shared by more than one legacy screen.
    project_id = fixed["프로젝트"]
    if list(fixed.values()).count(project_id) == 1:
        project = get(con, "agents", project_id)
        if project["name"] == "프로젝트 에이전트" and project["duty"] == "프로젝트별 실행 상태를 정리합니다.":
            project["duty"] = SCREENS["프로젝트"]
            put(con, "agents", project)

    manager_id=fixed["에이전트"]
    manager=get(con,"agents",manager_id)
    if list(fixed.values()).count(manager_id)==1 and manager["duty"]=="담당 에이전트와 역할을 안내합니다.":
        manager["duty"]=SCREENS["에이전트"]
        put(con,"agents",manager)


def system_agents(con):
    return get(con, "settings", "system_agents")["screens"]


def project_agents(index):
    """Project employees use the same stable identity in the office, catalog and dispatcher."""
    result = {}
    for project in index["projects"]:
        host, name = project["host"], project["project"]
        screen = "project/"+host+"/"+name
        title = project.get("title") or name
        managed = host=="mac" and bool(project.get("framework") or any(m.get("framework") for m in project.get("members",[])))
        result[screen] = {"kind":"project","screen":screen,"id":"project-"+hashlib.sha256(screen.encode()).hexdigest()[:24],
                          "host":host,"project":name,"title":title,"name":title+" 담당","engine":"Codex CLI","managed":managed,
                          "duty":title+" 프로젝트의 소스와 운영 자료를 확인하고 질문에 답합니다."}
    return list(result.values())


def edit_settings(con, body):
    account = get(con, "settings", "account")
    if "provider" in body:
        provider = choice(body["provider"], PROVIDERS)
        method = choice(body.get("method"), ("cli", "env", "clear"))
        ref = field(body, "ref", 80) if method == "env" else ""
        if method == "env" and not re.fullmatch("[A-Z_][A-Z0-9_]*", ref):
            raise ValueError("환경 변수 이름을 입력하세요.")
        for agent in records(con, "agents"):
            if agent["credential"] == provider and (method == "clear" or (method == "cli" and agent["engine"] != PROVIDERS[provider])):
                agent["credential"] = ""
                put(con, "agents", agent)
        if method == "clear":
            account["providers"].pop(provider, None)
        else:
            account["providers"][provider] = {"method": method, "ref": ref}
    else:
        account["name"] = field(body, "name", 32, True)
    put(con, "settings", account)
    return account


def edit_record(con, section, ident, data):
    if section == "agents" and ident in system_agents(con).values():
        raise ValueError("화면에 고정된 시스템 에이전트입니다.")
    name = field(data, "name", 120, True)
    source = field(data, "source", 1200)
    if source and (section == "agents" or "://" in source) and not http_url(source):
        raise ValueError("http 또는 https 출처를 입력하세요.")
    doc = dict(id=ident, name=name, source=source)
    if section == "tools":
        kind = choice(data.get("kind"), KINDS)
        target = registration(kind, field(data, "registration", 1200)) if kind != "skill" else ""
        existing = get(con, "tools", ident)
        if "mac" in placements(con, ident) and existing and (
                existing["kind"] != kind or existing.get("registration", "") != target):
            raise ValueError("Mac에서 관리 도구를 제거한 뒤 종류나 등록 대상을 변경하세요.")
        doc.update(kind=kind, description=field(data, "description", 600, kind == "skill"),
                   content=field(data, "content", 12000, True) if kind == "skill" else "")
        if kind != "skill":
            doc["registration"] = target
        if len(doc["content"].encode()) > 24000:
            raise ValueError("스킬 본문은 24 KB 이내로 입력하세요.")
    else:
        kind = choice(data.get("type", "dialogue"), ("dialogue", "worker"))
        engine = choice(data.get("engine"), ENGINES)
        credential = field(data, "credential", 80)
        if credential:
            auth = get(con, "settings", "account")["providers"].get(credential)
            if not auth or (engine != PROVIDERS[credential] and not (engine in ("Hermes", "OpenCode") and auth["method"] == "env")):
                raise ValueError("실행기에 사용할 수 있는 인증 설정을 선택하세요.")
        profile = field(data, "runnerProfile", 80) if engine == "Hermes" else ""
        if profile and not re.fullmatch(r"[\w-]+", profile):
            raise ValueError("Hermes 프로필 이름을 확인하세요.")
        if not isinstance(data.get("write", False), bool):
            raise ValueError("권한을 확인하세요.")
        doc.update(type=kind, engine=engine, credential=credential, runnerProfile=profile,
                   duty=field(data, "duty", 6000, True), write=data.get("write", False))
        old_agent = get(con, "agents", ident)
        if old_agent and old_agent["type"] != kind:
            state = get(con, "agent_permissions", ident) or {"id":ident, "revision":0, "overrides":{}}
            state["revision"] += 1
            put(con, "agent_permissions", state)
    put(con, section, doc)
    return doc


def placements(con, ident):
    return [host for host, in con.execute("SELECT host FROM placements WHERE id=?", (ident,))]


def engine_status():
    status = dict.fromkeys(ENGINES, "대화 연결 미지원")
    for engine, command in CHAT_COMMANDS.items():
        status[engine] = "" if shutil.which(command) else "Mac에 실행기 미설치"
    return status


def chat_problem(agent, providers, engines):
    problem = engines.get(agent["engine"], "대화 연결 미지원")
    config = providers.get(agent["credential"], {})
    if not problem and config.get("method") == "env" and not os.environ.get(config["ref"]):
        return "서버 인증 환경 변수 미설정"
    return problem


def list_section(section, run):
    with database() as con:
        account = get(con, "settings", "account")
        if section == "settings":
            account["engines"] = engine_status()
            for config in account["providers"].values():
                if config["method"] == "env":
                    config["present"] = bool(os.environ.get(config["ref"]))
            return account
        entries = records(con, section)
        if section == "agents":
            from agent_permissions import has_permission
            engines = engine_status()
            fixed = system_agents(con)
            for agent in entries:
                agent["chatProblem"] = chat_problem(agent, account["providers"], engines)
                agent["system"] = agent["id"] in fixed.values()
                if (not agent["system"] and
                        not has_permission("chat.reply", agent_id=agent["id"], con=con)):
                    agent["chatProblem"] = "개인 대화 응답 권한이 꺼져 있습니다."
            return dict(agents=entries, bindings=fixed,
                        screens=list(SCREENS), providers=account["providers"], engines=engines)
        for tool in entries:
            tool["placements"] = placements(con, tool["id"])
        copies = {row["id"]: row for row in records(con, "copies")}
    def inspect(host):
        info = dict(id=host, name=HOSTS[host], items=[], managed={}, warnings=[], online=False)
        try:
            found = invoke(run, host, "discover")
            info.update(found, online=True)
            profile = None
            owned_names, owned_caches = set(), set()
            for tool in entries:
                receipt = copies.get(host + "/" + tool["id"])
                if tool["kind"] != "skill":
                    if receipt and tool.get("registration"):
                        try:
                            if profile is None:
                                profile = _profile()
                            state, digest, _, name = _observed(tool, profile)
                            if state == "absent":
                                state = "pending"
                            elif digest != receipt.get("fingerprint"):
                                state = "conflict"
                            elif state in ("active", "disabled") and profile[0] == (Path.home() / ".codex").resolve():
                                owned_names.add((tool["kind"], name))
                                if tool["kind"] == "plugin":
                                    plugin, market = name.split("@")
                                    owned_caches.add(f"~/.codex/plugins/cache/{market}/{plugin}/")
                            info["managed"][tool["id"]] = {"state": state}
                        except (OSError, ValueError, subprocess.SubprocessError):
                            info["managed"][tool["id"]] = {"state": "conflict"}
                            info["warnings"].append("Codex · " + tool["name"])
                    continue
                copy = info["managed"].get(tool["id"])
                if copy:
                    installed = receipt["definition"] if receipt else tool
                    if copy.pop("digest") != hashlib.sha256(skill_text(installed)).hexdigest():
                        copy["state"] = "conflict"
                    copy["updateAvailable"] = skill_text(installed) != skill_text(tool)
            info["items"] = [item for item in info["items"] if item["engine"] != "Codex CLI" or not (
                (item["path"] == "~/.codex/config.toml" and (item["kind"], item["name"]) in owned_names)
                or any(item["path"].startswith(prefix) for prefix in owned_caches))]
            import native_tools
            info["items"] = native_tools.list_items(info["items"])
        except (OSError, ValueError, subprocess.SubprocessError):
            info["error"] = "도구 목록을 조회할 수 없습니다."
        return info
    return dict(tools=entries, hosts=[inspect("mac")])


def catalog_request(method, parts, body, run):
    if list(parts[:2]) != ["api", "catalog"] or len(parts) < 3:
        return None
    section, *route = parts[2:]
    if section == "operational-agents" and not route and method == "GET":
        import agent_permissions
        return agent_permissions.operational_agents()
    if section not in ("tools", "agents", "settings"):
        return None
    if method == "GET" and not route:
        return list_section(section, run)
    if section == "agents" and len(route) == 2 and route[1] == "permissions" and method in ("GET","POST"):
        import agent_permissions
        if method == "POST" and not isinstance(body,dict):
            raise ValueError("변경할 권한을 입력하세요.")
        return agent_permissions.permission_request(route[0], body if method == "POST" else None)
    if section == "tools" and method == "POST" and route == ["marketplace"] and isinstance(body,dict):
        import native_tools
        return native_tools.plugin_store(body)
    if method != "POST" or not isinstance(body, dict):
        raise ValueError("카탈로그 요청을 확인하세요.")
    with database() as con:
        if section == "tools" and route == ["native"]:
            import native_tools
            return native_tools.manage(con,body)
        if section == "settings" and not route:
            return edit_settings(con, body)
        if section not in ("agents", "tools"):
            raise ValueError("카탈로그 요청을 확인하세요.")
        if not route:
            return edit_record(con, section, uuid.uuid4().hex, body)
        ident, *tail = route
        doc = get(con, section, ident)
        if not doc:
            raise ValueError("목록에서 항목을 찾을 수 없습니다.")
        if section == "tools" and len(tail) == 1 and tail[0] in HOSTS:
            host = tail[0]
            if host != "mac":
                raise ValueError("도구 설치와 관리는 Mac에서 실행합니다.")
            action = choice(body.get("action"), ("install", "remove", "disable", "enable", "forget"))
            if doc["kind"] != "skill":
                try:
                    return _manage_cli(con, doc, action)
                finally:
                    if doc["kind"]=="plugin":
                        import native_tools
                        native_tools.invalidate_market()
            if action == "forget":
                raise ValueError("스킬은 호스트에서 제거한 뒤 삭제하세요.")
            copy_id = host + "/" + ident
            if action == "install":
                # Commit intent before running SSH. Even a lost reply must leave
                # the definition available to retry or verify removal.
                con.execute("INSERT OR IGNORE INTO placements VALUES(?,?)", (ident, host))
                if not get(con, "copies", copy_id):
                    put(con, "copies", {"id": copy_id, "definition": doc})
                con.commit()
                con.execute("BEGIN IMMEDIATE")
            if host not in placements(con, ident):
                if action == "remove":
                    return {"state": "absent"}
                raise ValueError("이 호스트에 등록한 설치 기록이 없습니다.")
            snapshot = get(con, "copies", copy_id)
            result = invoke(run, host, action, snapshot["definition"] if snapshot else doc)
            if action == "remove":
                con.execute("DELETE FROM placements WHERE id=? AND host=?", (ident, host))
                con.execute("DELETE FROM records WHERE section='copies' AND id=?", (copy_id,))
            return result
        if tail not in ([], ["delete"]):
            raise ValueError("카탈로그 요청을 확인하세요.")
        if section == "tools" and tail and "mac" in placements(con, ident):
            raise ValueError("Mac에서 관리 도구를 제거하거나 관리 기록을 해제한 뒤 삭제하세요.")
        if tail and section == "agents" and ident in system_agents(con).values():
            raise ValueError("화면에 고정된 시스템 에이전트입니다.")
        if tail:
            con.execute("DELETE FROM records WHERE section=? AND id=?", (section, ident))
            if section == "agents":
                con.execute("DELETE FROM records WHERE section='agent_permissions' AND id=?", (ident,))
            if section == "tools":
                con.execute("DELETE FROM placements WHERE id=?", (ident,))
                for host in HOSTS:
                    con.execute("DELETE FROM records WHERE section='copies' AND id=?", (host + "/" + ident,))
            return {"id": ident}
        return edit_record(con, section, ident, {**doc, **body})


if __name__ == "__main__":
    host_main()
