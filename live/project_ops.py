"""Owner-only project setup. GitHub owns history; the Mac owns all editing workspaces."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import uuid
from urllib.parse import urlsplit

SLUG = re.compile(r"[a-z][a-z0-9-]{0,39}")
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
FRAMEWORKS = {"spring": "Spring Boot · Java", "node": "Node.js", "python": "Python", "web": "웹 프런트엔드"}
WORK_BRANCH = "work/gongbang"
DEFAULT_ROLE = {"spring": "backend", "node": "fullstack", "python": "backend", "web": "frontend"}
ROLES = {"backend": "백엔드", "frontend": "프런트엔드", "fullstack": "풀스택"}


def data_dir():
    return Path(os.environ.get("GONGBANG_DATA", Path.home() / "Library/Application Support/Gongbang/data"))


@contextlib.contextmanager
def database():
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.closing(sqlite3.connect(directory / "operations.sqlite", timeout=10)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS projects(name TEXT PRIMARY KEY, doc TEXT NOT NULL)")
        yield con


def get(name):
    with database() as con:
        row = con.execute("SELECT doc FROM projects WHERE name=?", (name,)).fetchone()
    return json.loads(row[0]) if row else None


def records():
    with database() as con:
        return [json.loads(row[0]) for row in con.execute("SELECT doc FROM projects ORDER BY name")]


def save(spec, **changes):
    spec.update(changes)
    with database() as con:
        con.execute("UPDATE projects SET doc=? WHERE name=?", (json.dumps(spec), spec["name"]))


def public(spec):
    from installation_settings import host_names
    result = {k:v for k,v in spec.items() if k not in ("claim","repoId","creationId","creationHash")}
    result["availableHosts"] = host_names()
    role = result.setdefault("role", DEFAULT_ROLE[spec["framework"]])
    result["agent"] = "프로젝트 개발 에이전트 · " + ROLES[role]
    return result


@contextlib.contextmanager
def lock(spec):
    folder = data_dir() / "project-locks"
    folder.mkdir(exist_ok=True, mode=0o700)
    with (folder / spec["claim"]).open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("이 프로젝트에서 다른 작업이 진행 중입니다.")
        yield


def command(args, cwd=None, timeout=90, allow_failure=False):
    env = dict(os.environ, GH_PROMPT_DISABLED="1", GIT_TERMINAL_PROMPT="0", GH_NO_UPDATE_NOTIFIER="1")
    proc = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=timeout, text=True, errors="replace")
    if proc.returncode and not allow_failure:
        # Do not put git/gh stderr (URLs, hooks, credential-provider output) in the API.
        raise ValueError(f"{Path(args[0]).name} 작업에 실패했습니다 ({proc.returncode}). 저장소 권한과 브랜치 상태를 확인하세요.")
    return proc


def gh(*args):
    return command(["gh", *args]).stdout.strip()


def git(path, *args, allow_failure=False):
    return command(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false",
                    "-c", "user.name=Gongbang", "-c", "user.email=gongbang@localhost",
                    "-c", "credential.helper=", "-c", "credential.https://github.com.helper=!gh auth git-credential",
                    *args], cwd=path, allow_failure=allow_failure)


def workspace(spec, check=True):
    import project_groups
    member = project_groups.member_directory(spec["name"])
    if member is not None:
        if check and (project_groups.repository(member) or "").casefold() != spec["repository"].casefold():
            raise ValueError("실제 작업 폴더의 origin이 등록된 저장소와 다릅니다.")
        return member
    path = project_groups.root() / spec["name"]
    if path.resolve() != path:
        raise ValueError("작업 폴더 경로를 확인하세요.")
    if check:
        if not path.is_dir() or git(path, "config", "--local", "--get", "gongbang.project",
                                    allow_failure=True).stdout.strip() != spec["claim"]:
            raise ValueError("등록된 공방 작업 폴더를 찾을 수 없습니다.")
        if git(path, "remote", "get-url", "origin").stdout.strip() != remote_url(spec):
            raise ValueError("작업 폴더의 origin이 등록된 저장소와 다릅니다.")
    return path


def workspace_info(spec):
    try:
        path = workspace(spec)
        branch = git(path, "branch", "--show-current").stdout.strip()
        from installation_settings import project_root
        managed = project_root() / spec["name"]
        return {"workspacePath":str(path), "workspaceBranch":branch,
                "workspaceKind":"managed" if path == managed else "member",
                "canDevelop":branch == spec["workBranch"] and spec["phase"] == "ready"}
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        return {"workspaceError":str(exc) if isinstance(exc,ValueError) else "작업 폴더를 확인할 수 없습니다.",
                "canDevelop":False}


def require_setup_checkout(spec):
    import project_groups
    if project_groups.member_directory(spec["name"]) is not None:
        raise ValueError("연결한 원본 작업 폴더에는 프로젝트 초기 설정을 다시 실행할 수 없습니다.")


def local_state(spec):
    import project_groups
    from project_templates import local_status
    with project_groups.role_lock(project_groups.key(spec["name"]), False):
        return local_status(workspace(spec), spec)


def remote_url(spec):
    return "https://github.com/" + spec["repository"] + ".git"


def validate(body):
    name = body.get("name")
    if not isinstance(name, str) or not SLUG.fullmatch(name) or name.endswith("-"):
        raise ValueError("프로젝트 이름은 영문 소문자로 시작하는 1~40자의 소문자·숫자·하이픈을 사용하세요.")
    mode, framework, host = (body.get(k) for k in ("mode", "framework", "target"))
    resource, branch, brief = body.get("resource", "none"), body.get("branch", "dev"), body.get("brief", "")
    if mode not in ("new", "import") or framework not in tuple(FRAMEWORKS) or host not in ("mac", "mini"):
        raise ValueError("프로젝트 종류, 프레임워크 및 배포 호스트를 선택하세요.")
    from installation_settings import host_names
    if host not in host_names():
        raise ValueError("원격 호스트의 SSH 별칭을 설정하세요.")
    if resource not in ("none", "postgres") or (mode == "import" and resource != "none"):
        raise ValueError("기존 프로젝트는 연결된 배포 자원을 그대로 사용합니다.")
    cache = body.get("cache","none")
    if cache not in ("none","redis") or (cache != "none" and (mode == "import" or framework == "web")):
        raise ValueError("신규 서버 프로젝트에서 Redis 캐시를 선택하세요.")
    if framework == "web" and resource != "none":
        raise ValueError("브라우저에서 실행하는 웹 프로젝트의 DB는 서버 API를 통해 연결하세요.")
    if not isinstance(branch, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}", branch):
        raise ValueError("배포 브랜치 이름을 확인하세요.")
    if branch == WORK_BRANCH or branch.startswith(("gongbang-delivery", "gongbang-rules/")) or git(None, "check-ref-format", "--branch", branch, allow_failure=True).returncode:
        raise ValueError("작업·배포 브랜치를 분리하고 유효한 브랜치를 선택하세요.")
    if not isinstance(brief, str) or len(brief) > 4000:
        raise ValueError("기능 설명은 4000자 이내로 입력하세요.")
    repository = body.get("repository") or ""
    if not repository and mode == "new":
        repository = gh("api", "user", "--jq", ".login") + "/" + name
    if not isinstance(repository, str) or not REPO.fullmatch(repository) or repository.endswith((".git", ".")):
        raise ValueError("GitHub 저장소는 소유자/저장소 형식으로 입력하세요.")
    role = body.get("role") or DEFAULT_ROLE[framework]
    if role not in tuple(ROLES):
        raise ValueError("개발 에이전트의 역할을 확인하세요.")
    local_resource = body.get("localResource", resource) if mode == "import" else resource
    if local_resource not in ("none", "postgres") or (framework == "web" and local_resource != "none"):
        raise ValueError("Mac 개발용 데이터베이스 설정을 확인하세요.")
    container, address = body.get("container", ""), body.get("serviceUrl", "")
    if not isinstance(container, str) or (container and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", container)):
        raise ValueError("기존 배포 컨테이너 이름을 확인하세요.")
    if not isinstance(address,str) or len(address)>2048:
        raise ValueError("서비스 주소를 확인하세요.")
    if address:
        url = urlsplit(address)
        if url.scheme not in ("http","https") or not url.hostname or url.username or url.password:
            raise ValueError("유효한 HTTP 또는 HTTPS 서비스 주소를 입력하세요.")
    schema_container = body.get("schemaContainer","")
    if (not isinstance(schema_container,str) or (schema_container and
        (mode != "import" or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}",schema_container)))):
        raise ValueError("기존 PostgreSQL 컨테이너 이름을 확인하세요.")
    return dict(name=name, mode=mode, framework=framework, target=host, branch=branch, resource=resource, cache=cache,
                container=container, serviceUrl=address, localResource=local_resource, schemaContainer=schema_container,
                brief=brief.strip(), repository=repository, role=role, agent="프로젝트 개발 에이전트 · " + ROLES[role],
                workBranch=WORK_BRANCH, phase="queued", error="", steps=[], claim=uuid.uuid4().hex,
                prUrl="", actionsUrl="https://github.com/" + repository + "/actions")


def repository_step(spec):
    repo = spec["repository"]
    marker = "Gongbang project " + spec["claim"]
    args = ["gh", "api", "repos/" + repo]
    result = command(args, allow_failure=True)
    if result.returncode:
        if spec["mode"] == "import" or "404" not in result.stderr + result.stdout:
            raise ValueError("GitHub 저장소 조회에 실패했습니다. 이름과 접근 권한을 확인하세요.")
        gh("repo", "create", repo, "--private", "--description", marker)
        result = command(args)
    info = json.loads(result.stdout)
    if info["full_name"].lower() != repo.lower():
        raise ValueError("GitHub 저장소의 실제 이름을 사용하세요.")
    if spec["mode"] == "new" and (info["description"] != marker or not info["private"]):
        raise ValueError("같은 이름의 저장소가 이미 있습니다. 기존 프로젝트 연결을 사용하세요.")
    save(spec, repoId=info["id"])


def checkout_step(spec):
    require_setup_checkout(spec)
    path = workspace(spec, False)
    if os.path.lexists(path):
        workspace(spec)
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=path.parent.parent) as temp:
        tree = Path(temp) / "source"
        if spec["mode"] == "import":
            git(None, "clone", "--no-tags", "--branch", spec["branch"], "--", remote_url(spec), str(tree))
            exists = git(tree, "show-ref", "--verify", "--quiet", "refs/remotes/origin/" + WORK_BRANCH, allow_failure=True)
            start = WORK_BRANCH if not exists.returncode else spec["branch"]
            git(tree, "switch", "-c", WORK_BRANCH, "--no-track", "origin/" + start)
        else:
            tree.mkdir()
            git(tree, "init", "-q", "-b", spec["branch"])
            git(tree, "remote", "add", "origin", remote_url(spec))
            (tree / "README.md").write_text("# " + spec["name"] + "\n")
            git(tree, "add", "--", "README.md")
            git(tree, "commit", "-qm", "Initialize project")
            git(tree, "switch", "-c", WORK_BRANCH)
        git(tree, "config", "--local", "gongbang.project", spec["claim"])
        with (path.parent.parent / ".create.lock").open("a") as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            if os.path.lexists(path):
                raise ValueError("작업 폴더가 이미 있습니다.")
            tree.rename(path)


def checked_branch(path, spec):
    if git(path, "branch", "--show-current").stdout.strip() != spec["workBranch"]:
        raise ValueError("프로젝트 작업 브랜치를 선택하세요.")


def push(spec):
    path = workspace(spec)
    checked_branch(path, spec)
    import project_groups
    urls = git(path, "remote", "get-url", "--push", "--all", "origin").stdout.splitlines()
    match = project_groups.ORIGIN.fullmatch(urls[0]) if len(urls)==1 else None
    if not match or match[1].removesuffix(".git").casefold() != spec["repository"].casefold():
        raise ValueError("origin 푸시 대상이 등록한 GitHub 저장소와 다릅니다.")
    track = [] if project_groups.member_directory(spec["name"]) is not None else ["--set-upstream"]
    ref = "refs/heads/" + spec["workBranch"]
    git(path, "push", *track, "origin", ref + ":" + ref)


def pull_request(spec):
    repo, head, base = spec["repository"], spec["workBranch"], spec["branch"]
    prior = json.loads(gh("pr", "list", "--repo", repo, "--head", head, "--base", base, "--state", "open", "--json", "url,headRepositoryOwner"))
    owner = repo.split("/")[0].lower()
    match = next((p for p in prior if (p.get("headRepositoryOwner") or {}).get("login","").lower() == owner), None)
    if match:
        url = match["url"]
    else:
        url = gh("pr", "create", "--repo", repo, "--head", head, "--base", base,
                 "--title", spec["name"] + " 프로젝트 변경", "--body",
                 "공방에서 준비한 작업 브랜치입니다. 변경 사항과 검사 결과를 확인한 뒤 병합하세요.")
    save(spec, prUrl=url)


def finish_step(spec, key, fn):
    if key not in spec["steps"]:
        save(spec, current=key)
        fn()
        save(spec, steps=[*spec["steps"], key])


def setup(spec):
    require_setup_checkout(spec)
    finish_step(spec, "GitHub 저장소", lambda: repository_step(spec))
    finish_step(spec, "Mac 작업 폴더", lambda: checkout_step(spec))
    path = workspace(spec)
    if spec["mode"] == "new":
        from delivery import prepare, workflow
        from project_templates import scaffold
        from project_developer import develop
        def baseline():
            git(path, "push", "origin", "refs/heads/" + spec["branch"] + ":refs/heads/" + spec["branch"])
            gh("api", "-X", "PATCH", "repos/" + spec["repository"], "-f", "default_branch=" + spec["branch"], "--silent")
        finish_step(spec, "기본 브랜치", baseline)
        finish_step(spec, "프레임워크", lambda: scaffold(path, spec))
        if spec["brief"]:
            finish_step(spec, "개발 에이전트", lambda: develop(path, spec, spec["brief"]))
        def prepare_delivery():
            prepare(spec, path)
            folder = path / ".github/workflows"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "delivery.yml").write_text(workflow(spec))
        finish_step(spec, "배포 호스트·자원", prepare_delivery)
        def publish():
            checked_branch(path, spec)
            git(path, "add", "-A")
            if git(path, "diff", "--cached", "--quiet", allow_failure=True).returncode == 1:
                git(path, "commit", "-qm", "Set up application, checks and deployment")
            push(spec)
        finish_step(spec, "작업 브랜치 푸시", publish)
        finish_step(spec, "첫 PR", lambda: pull_request(spec))
    elif spec["brief"]:
        from project_developer import develop
        finish_step(spec, "개발 에이전트", lambda: develop(path, spec, spec["brief"]))
    save(spec, phase="ready", current="", error="")


def work(name):
    import project_groups
    spec = get(name)
    try:
        with lock(spec):
            spec = get(name)
            if spec["phase"] not in ("queued", "running"):
                return
            save(spec, phase="running")
            try:
                with project_groups.role_lock(project_groups.key(name), False):
                    setup(spec)
            except Exception as exc:
                msg = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
                save(spec, phase="failed", error=msg[:500])
    except ValueError:
        return


def submit(name):
    threading.Thread(target=work, args=(name,), daemon=True).start()


def resume():
    for spec in records():
        if spec["phase"] in ("queued", "running"):
            submit(spec["name"])
        elif spec["phase"] == "ready" and spec.get("environments"):
            from deployment_rules import resume as resume_environments
            resume_environments(spec)


def create(body):
    import project_groups
    import project_views
    if not isinstance(body,dict):
        raise ValueError("프로젝트 생성 정보를 확인하세요.")
    address=project_views.preview_url(body.get("previewUrl",""))
    import dev_service_config as services
    rows=services.validate(body.get("devServices",[]),body.get("name"),[body.get("name")])
    request_id=body.get("creationId")
    if request_id is not None and (not isinstance(request_id,str) or not re.fullmatch(r"[a-f0-9]{32}",request_id)):
        raise ValueError("프로젝트 생성 요청을 다시 시작하세요.")
    fingerprint=hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest() if request_id else None
    def replay(existing):
        if not existing or not request_id or existing.get("creationId")!=request_id:
            return None
        if existing.get("creationHash")!=fingerprint:
            raise ValueError("이 요청으로 이미 등록한 프로젝트입니다. 상세 화면에서 설정을 변경하세요.")
        return public(existing)
    if request_id and isinstance(body.get("name"),str):
        existing=replay(get(body["name"]))
        if existing:
            return existing
    spec = validate(body)
    if request_id:
        spec.update(creationId=request_id,creationHash=fingerprint)
    with project_groups.role_lock(project_groups.key(spec["name"]), False):
        try:
            with database() as con:
                con.execute("BEGIN IMMEDIATE")
                row=con.execute("SELECT doc FROM projects WHERE name=?",(spec["name"],)).fetchone()
                if row:
                    existing=replay(json.loads(row[0]))
                    if existing: return existing
                    raise ValueError("이미 등록된 프로젝트입니다. 진행 상태를 확인하세요.")
                if os.path.lexists(workspace(spec, False)):
                    raise ValueError("같은 이름의 Mac 작업 폴더가 이미 있습니다.")
                con.execute("INSERT INTO projects VALUES(?,?)", (spec["name"], json.dumps(spec)))
                if rows:
                    bound=services.managed_binding(spec,project_groups.root()/spec["name"])
                    project_views.initial_preview(con,spec["name"],address,services=rows,binding=bound)
                else:
                    project_views.initial_preview(con,spec["name"],address)
        except sqlite3.IntegrityError:
            raise ValueError("이미 등록된 프로젝트입니다. 진행 상태를 확인하세요.") from None
    submit(spec["name"])
    return public(spec)


def operation_request(method, parts, body, host_run=None):
    if parts[:2] != ["api", "operations"]:
        return None
    if len(parts) == 2:
        if method == "POST":
            return create(body)
        if method == "GET":
            from delivery import resources
            from installation_settings import host_names
            def target(h, label):
                try:
                    inventory = resources(h)
                    return {"id": h, "label": label, "inventory": inventory, "resources": [
                        {"id": "none", "label": "사용 안 함"},
                        {"id": "postgres", "label": "공유 PostgreSQL · 프로젝트 전용 DB"},
                        {"id": "redis", "label": "프로젝트 전용 Redis 캐시"}]}
                except (OSError, ValueError, subprocess.SubprocessError):
                    return {"id":h,"label":label,"resources":[{"id":"none","label":"사용 안 함"}],
                            "error":"배포 자원 조회 실패"}
            return {"projects": [public(s) for s in records()], "frameworks": [
                {"id": k, "label": v} for k, v in FRAMEWORKS.items()], "hosts": [
                    target(h, label) for h, label in host_names().items()]}
    if method == "GET" and len(parts) == 4 and parts[-1] == "lookup":
        spec = get(parts[2])
        return {**public(spec), **workspace_info(spec)} if spec else None
    if len(parts) not in (3,4) or not (spec := get(parts[2])):
        raise ValueError("등록된 프로젝트를 찾을 수 없습니다.")
    if method == "GET" and len(parts) == 3:
        return {**public(spec), **workspace_info(spec)}
    if method == "GET" and parts[-1] == "local-status" and spec["phase"] == "ready":
        return local_state(spec)
    if method != "POST" or len(parts) != 4:
        raise ValueError("프로젝트 작업 경로를 확인하세요.")
    action = parts[-1]
    if action == "schema" and spec["phase"] == "ready" and host_run:
        from project_schema import schema
        return schema(spec,host_run)
    if action == "status":
        result = {**public(spec), **workspace_info(spec)}
        result["runs"] = json.loads(gh("run", "list", "--repo", spec["repository"], "--branch", spec["branch"],
                                      "--limit", "8", "--json", "url,status,conclusion,headSha,displayTitle"))
        if spec["mode"] == "new" and spec["phase"] == "ready":
            from delivery import status
            result["delivery"] = status(spec)
        elif spec["mode"] == "import" and spec.get("container") and host_run:
            try:
                container = spec["container"]
                state = host_run(spec["target"],["docker","inspect","--type","container","--format",
                            "{{.State.Status}} {{.Image}}",container]).strip().split()
                revision = host_run(spec["target"],["docker","image","inspect","--format",
                                '{{index .Config.Labels "org.opencontainers.image.revision"}}',state[1]]).strip()
                result["delivery"] = {"health":state[0],"revision":revision,"url":spec.get("serviceUrl","")}
            except (OSError, ValueError, subprocess.SubprocessError, IndexError):
                result["delivery"] = {"health":"조회 실패","url":spec.get("serviceUrl","")}
        if spec["phase"] == "ready":
            try:
                result["local"] = local_state(spec)
            except (ValueError, OSError, subprocess.SubprocessError):
                result["localError"] = "Mac 로컬 실행 상태를 조회할 수 없습니다."
        if spec.get("prUrl"):
            result["pr"] = json.loads(gh("pr", "view", spec["prUrl"], "--json", "url,state,mergeStateStatus,statusCheckRollup"))
        return result
    import project_groups
    with project_groups.role_lock(project_groups.key(spec["name"]), False), lock(spec):
        spec = get(parts[2])
        if action == "retry" and spec["phase"] == "failed":
            require_setup_checkout(spec)
            save(spec, phase="queued", error="")
        else:
            if spec["phase"] != "ready":
                raise ValueError("프로젝트 준비 상태를 확인하세요.")
            path = workspace(spec)
            if action in ("save-environment", "release-environment", "environment-status", "environment-probe"):
                import deployment_rules
                return deployment_rules.handle(action, spec, body)
            if action == "push":
                push(spec)
            elif action == "pr":
                checked_branch(path, spec)
                push(spec)
                pull_request(spec)
            elif action == "agent":
                from project_developer import develop
                checked_branch(path, spec)
                if body.get("attachmentIds") or body.get("mentions"):
                    import chat_extras
                    return develop(path,spec,body.get("brief",""),extras=chat_extras.parse(body))
                return develop(path, spec, body.get("brief", ""))
            elif action in ("local-test", "local-run", "local-stop", "local-probe"):
                from project_templates import local_test, local_run, local_stop, local_preview
                fn = {"local-test":local_test,"local-run":local_run,"local-stop":local_stop,"local-probe":local_preview}[action]
                return fn(path, dict(spec, resource=spec.get("localResource", spec["resource"])))
            elif action == "probe" and spec["mode"] == "new":
                from delivery import preview
                return preview(spec)
            else:
                raise ValueError("지원하지 않는 프로젝트 작업입니다.")
    if action == "retry":
        submit(spec["name"])
    return public(spec)
