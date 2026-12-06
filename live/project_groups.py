"""Persistent links between independent Mac checkouts. Each keeps its own Git history."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import quote

import project_ops as ops

NAME = re.compile(r"[\w-][\w.-]{0,63}")
ORIGIN = re.compile(r"(?:https://github\.com(?::443)?/|git@github\.com:|ssh://git@github\.com(?::22)?/)([^/]+/[^/]+)/?", re.I)
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
RUN_FIELDS = "databaseId,number,attempt,url,displayTitle,workflowName,headSha,headBranch,status,conclusion,createdAt,updatedAt"


def key(name):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("프로젝트 폴더 이름을 확인하세요.")
    return unicodedata.normalize("NFC", name).casefold()


def root():
    from installation_settings import project_root
    return project_root()


def repository(path):
    if not path.is_dir() or path.is_symlink() or not (path / ".git").exists() or (path / ".git").is_symlink():
        return None
    git_root = ops.git(path, "rev-parse", "--show-toplevel", allow_failure=True)
    if git_root.returncode or Path(git_root.stdout.strip()) != path:
        return None
    # Require an origin declared by this checkout and resolve Git's insteadOf rules.
    declared = ops.git(path, "config", "--local", "--get", "remote.origin.url", allow_failure=True)
    if declared.returncode:
        return None
    origin = ops.git(path, "remote", "get-url", "--all", "origin", allow_failure=True)
    if origin.returncode or len(origin.stdout.splitlines()) != 1:
        return None
    match = ORIGIN.fullmatch(origin.stdout.strip())
    if match:
        repo = match[1].removesuffix(".git")
        if REPOSITORY.fullmatch(repo) and repo.split("/")[1] not in (".", ".."):
            return repo
    return None


def candidates():
    directory = root()
    if directory.resolve() != directory:
        raise ValueError("프로젝트 경로를 확인하세요.")
    if not directory.is_dir():
        return {}
    return {path.name: repo for path in sorted(directory.iterdir())
            if NAME.fullmatch(path.name) and (repo := repository(path))}


@contextlib.contextmanager
def database():
    directory = ops.data_dir()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(directory / "project-groups.sqlite", timeout=6)) as con, con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("CREATE TABLE IF NOT EXISTS groups(primary_name TEXT PRIMARY KEY, title TEXT NOT NULL, revision INTEGER NOT NULL)")
        con.execute("""CREATE TABLE IF NOT EXISTS members(
            member_key TEXT PRIMARY KEY, group_name TEXT NOT NULL REFERENCES groups(primary_name) ON DELETE CASCADE,
            position INTEGER NOT NULL, name TEXT NOT NULL, label TEXT NOT NULL, kind TEXT NOT NULL,
            repository TEXT NOT NULL, workflow TEXT NOT NULL, branch TEXT NOT NULL)""")
        # Keep a monotonic revision across delete/re-create cycles.
        con.execute("CREATE TABLE IF NOT EXISTS clock(id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL)")
        con.execute("""CREATE TABLE IF NOT EXISTS workspaces(primary_name TEXT PRIMARY KEY
                    REFERENCES groups(primary_name) ON DELETE CASCADE,directory TEXT NOT NULL,folders TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS local_roots(primary_name TEXT PRIMARY KEY
                    REFERENCES groups(primary_name) ON DELETE CASCADE,device TEXT NOT NULL,inode TEXT NOT NULL)""")
        yield con


def group(con, primary):
    row = con.execute("SELECT title,revision FROM groups WHERE primary_name=?", (primary,)).fetchone()
    if row is None:
        return None
    members = con.execute("""SELECT name,label,kind,repository,workflow,branch FROM members
                            WHERE group_name=? ORDER BY position""", (primary,))
    record = con.execute("SELECT directory,folders FROM workspaces WHERE primary_name=?", (primary,)).fetchone()
    folders = json.loads(record["folders"]) if record else {}
    items=[dict(m,folder=folders.get(m["name"],"")) for m in members]
    config={"primary": primary, **dict(row), "directory":record["directory"] if record else "", "members":items}
    if len(items)==1 and items[0]["kind"]=="local":
        config["mode"]="local"
    return config


def allowed_directory(value):
    from folder_import import roots
    if not isinstance(value,str) or not value or len(value)>2048 or "\x00" in value:
        raise ValueError("개발 폴더의 절대 경로를 확인하세요.")
    path=Path(value)
    allowed=roots()
    if (not path.is_absolute() or path.resolve()!=path or not path.is_dir()
            or path in (Path("/"), Path.home().resolve()) or any(p.startswith(".") for p in path.parts)
            or not any(parent in path.parents for parent in allowed) or path in allowed):
        raise ValueError("허용된 개발 경로 아래의 실제 작업 폴더를 선택하세요.")
    return path


def folder_name(value):
    if (not isinstance(value,str) or not 0<len(value)<=255 or value.startswith(".")
            or any(c in "/\\" or unicodedata.category(c)=="Cc" for c in value)):
        raise ValueError("구성 요소의 실제 하위 폴더 이름을 확인하세요.")
    return value


def discover(value):
    path=allowed_directory(value)
    folders=[{"folder":p.name,"repository":repo} for p in sorted(path.iterdir())
             if not p.name.startswith(".") and (repo:=repository(p))]
    return {"directory":str(path),"folders":folders}


def physical_group(primary):
    key(primary)
    with database() as con:
        con.execute("BEGIN")
        config=group(con,primary)
        identity=con.execute("SELECT device,inode FROM local_roots WHERE primary_name=?", (primary,)).fetchone()
    if not config or not config["directory"]:
        raise ValueError("이 그룹에 실제 개발 폴더가 연결되어 있지 않습니다.")
    path=allowed_directory(config["directory"])
    # macOS may allow stat on a removable volume while denying directory access.
    with os.scandir(path) as entries:
        next(entries, None)
    if config.get("mode")=="local":
        info=path.stat()
        if not identity or tuple(identity)!=(str(info.st_dev),str(info.st_ino)):
            raise ValueError("등록한 원본 폴더가 바뀌었습니다. 작업 경로를 다시 연결하세요.")
        return config,path
    for member in config["members"]:
        child=path/folder_name(member["folder"])
        if child.resolve()!=child or (repository(child) or "").casefold()!=member["repository"].casefold():
            raise ValueError("그룹의 실제 하위 폴더와 Git 원본 저장소를 확인하세요.")
    return config,path


def workspace_directory(primary):
    return physical_group(primary)[1]


def member_directory(name):
    with database() as con:
        row=con.execute("""SELECT group_name FROM members JOIN workspaces
                ON members.group_name=workspaces.primary_name WHERE member_key=?""",(key(name),)).fetchone()
    if not row:
        return None
    config,path=physical_group(row[0])
    for member in config["members"]:
        if key(member["name"])==key(name):
            return path/member["folder"]
    raise ValueError("그룹의 구성 요소가 변경되었습니다. 다시 조회하세요.")


def inventory():
    available = candidates()
    with database() as con:
        con.execute("BEGIN")
        groups = [group(con, row[0]) for row in con.execute("SELECT primary_name FROM groups ORDER BY primary_name")]
    return {"groups": groups, "candidates": [{"name": name, "repository": repo} for name, repo in available.items()]}


def text(value, limit, label):
    if (not isinstance(value, str) or not value.strip() or len(value.strip()) > limit
            or any(unicodedata.category(c) == "Cc" for c in value)):
        raise ValueError(label + "을 확인하세요.")
    return value.strip()


def workflow_fields(kind, item):
    workflow, branch = item.get("workflow", ""), item.get("branch", "")
    if not isinstance(workflow, str) or not isinstance(branch, str) or ((workflow or branch) and kind != "ios"):
        raise ValueError("iOS 구성 요소에만 GitHub Actions 워크플로와 브랜치를 지정하세요.")
    if workflow and not re.fullmatch(r"[\w][\w .-]{0,145}\.ya?ml", workflow):
        raise ValueError("워크플로 파일 이름을 입력하세요.")
    if branch and (len(branch) > 255 or branch.startswith("-") or any(unicodedata.category(c) == "Cc" for c in branch)
                   or ops.git(None, "check-ref-format", "refs/heads/" + branch, allow_failure=True).returncode):
        raise ValueError("워크플로 브랜치 이름을 확인하세요.")
    return workflow, branch


def members_for(primary, rows, previous, directory=None):
    if not isinstance(rows, list):
        raise ValueError("전체 연결 저장소 목록이 필요합니다.")
    if not rows:
        return []
    available = candidates()
    result, used, repos = [], set(), set()
    for item in rows:
        if not isinstance(item, dict):
            raise ValueError("연결 저장소 정보를 확인하세요.")
        name = item.get("name")
        ident = key(name)
        repo = available.get(name)
        folder=""
        if directory:
            folder=folder_name(item.get("folder",previous.get(name,{}).get("folder")))
            real=repository(directory/folder)
            if not real or (repo and real.casefold()!=repo.casefold()):
                raise ValueError("선택한 하위 폴더의 Git 원본 저장소를 확인하세요.")
            repo=real
        if not repo or ident in used or repo.casefold() in repos:
            raise ValueError("서로 다른 GitHub 저장소의 Mac 작업 폴더를 선택하세요.")
        expected = item.get("repository", previous.get(name, {}).get("repository", repo))
        if not isinstance(expected, str) or repo.casefold() != expected.casefold():
            raise ValueError("작업 폴더의 원본 저장소가 변경되었습니다. 후보 목록을 다시 확인하세요.")
        used.add(ident)
        repos.add(repo.casefold())
        kind = item.get("kind")
        if kind not in ("server", "ios", "docs"):
            raise ValueError("구성 요소의 종류를 선택하세요.")
        workflow, branch = workflow_fields(kind, item)
        result.append({"name": name, "label": text(item.get("label", name), 80, "구성 요소 이름"), "kind": kind,
                       "repository": repo, "workflow": workflow, "branch": branch,"folder":folder})
    if len(result) < (1 if directory else 2) or not any(r["name"] == primary for r in result):
        raise ValueError("대표 작업 폴더와 연결할 다른 저장소를 함께 선택하세요.")
    return result


@contextlib.contextmanager
def role_lock(member_key, exclusive):
    folder = ops.data_dir() / "project-group-locks"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / hashlib.sha256(member_key.encode()).hexdigest()
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("이 작업 폴더에서 서버 실행 또는 그룹 변경이 진행 중입니다.") from None
        yield


def server_allowed(host, name):
    if host != "mac":
        return True
    with database() as con:
        row = con.execute("SELECT kind FROM members WHERE member_key=?", (key(name),)).fetchone()
    return row is None or row[0] == "server"


def require_server(host, name):
    if not server_allowed(host, name):
        raise ValueError("iOS와 문서 구성 요소에서는 서버 실행 및 배포 작업을 사용할 수 없습니다.")


@contextlib.contextmanager
def server_mutation(host, name):
    if host == "mac":
        with role_lock(key(name), False):
            require_server(host, name)
            yield
    else:
        yield


def save(primary, body, *, local=False, expected_identity=None, creation_preview="", creation_services=None):
    key(primary)
    if not isinstance(body, dict) or type(body.get("revision")) is not int:
        raise ValueError("그룹의 현재 버전을 확인하세요.")
    with database() as con:
        old = group(con, primary)
    expected = old["revision"] if old else 0
    if body["revision"] != expected:
        raise ValueError("다른 창에서 그룹이 변경되었습니다. 다시 불러오세요.")
    if old and old.get("mode")=="local" and not local and body.get("members")!=[]:
        raise ValueError("단일 원본 프로젝트 설정에서 변경하세요.")
    if local and old and old.get("mode")!="local":
        raise ValueError("기존 그룹과 다른 프로젝트 이름을 입력하세요.")
    previous = {r["name"]: r for r in old["members"]} if old else {}
    raw_directory=body.get("directory",old["directory"] if old else "")
    if local:
        directory=allowed_directory(raw_directory)
        if os.path.lexists(root()/primary) or ops.get(primary):
            raise ValueError("기존 Mac 프로젝트와 다른 이름을 입력하세요.")
        info=directory.stat()
        if expected_identity is not None and (str(info.st_dev),str(info.st_ino)) != expected_identity:
            raise ValueError("확인한 원본 폴더가 바뀌었습니다. 다시 찾아 주세요.")
        members=[dict(name=primary, label=text(body.get("title"),100,"프로젝트 이름"), kind="local",
                      folder="", repository=repository(directory) or "", workflow="", branch="")]
    else:
        directory=allowed_directory(raw_directory) if body.get("members") and raw_directory!="" else None
        members=members_for(primary,body.get("members"),previous,directory)
    if "devServices" in body and creation_services is None:
        from dev_service_config import validate
        if old or not directory:
            raise ValueError("실제 원본 그룹을 생성할 때 지정하거나 프로젝트의 개발 서비스 설정에서 편집하세요.")
        creation_services=validate(body["devServices"],primary,{m["name"] for m in members})
    title = text(body.get("title"), 100, "프로젝트 그룹 이름") if members else ""
    prior_restricted = {key(m["name"]) for m in previous.values() if m["kind"] != "server"}
    new_restricted = {key(m["name"]) for m in members if m["kind"] != "server"}
    before={key(m["name"]):Path(old["directory"])/m["folder"] for m in previous.values() if old["directory"]}
    after={key(m["name"]):directory/m["folder"] for m in members if directory}
    remapped={ident for ident in before.keys()|after.keys() if before.get(ident)!=after.get(ident)}
    with contextlib.ExitStack() as locks, database() as con:
        for ident in sorted((prior_restricted ^ new_restricted)|remapped):
            locks.enter_context(role_lock(ident, True))
        locks.enter_context(role_lock("workspace/"+key(primary),True))
        con.execute("BEGIN IMMEDIATE")
        current = con.execute("SELECT revision FROM groups WHERE primary_name=?", (primary,)).fetchone()
        if (current[0] if current else 0) != expected:
            raise ValueError("다른 창에서 그룹이 변경되었습니다. 다시 불러오세요.")
        if not members:
            if old and old["directory"]:
                from project_views import discard_services
                discard_services(con,primary)
            con.execute("DELETE FROM groups WHERE primary_name=?", (primary,))
            return {"group": None, "revision": 0}
        if directory:
            bound=set(after.values())
            for row in con.execute("SELECT directory,folders FROM workspaces WHERE primary_name != ?",(primary,)):
                folders=json.loads(row["folders"]).values()
                same_local_root=(local or "" in folders) and Path(row["directory"])==directory
                if same_local_root or any(Path(row["directory"])/folder in bound for folder in folders):
                    raise ValueError("이 실제 Git 폴더는 이미 다른 그룹에 연결되어 있습니다.")
        con.execute("INSERT INTO clock VALUES(1,1) ON CONFLICT(id) DO UPDATE SET value=value+1")
        revision = con.execute("SELECT value FROM clock WHERE id=1").fetchone()[0]
        con.execute("""INSERT INTO groups VALUES(?,?,?) ON CONFLICT(primary_name)
                       DO UPDATE SET title=excluded.title,revision=excluded.revision""", (primary,title,revision))
        con.execute("DELETE FROM members WHERE group_name=?", (primary,))
        try:
            con.executemany("""INSERT INTO members VALUES(?,?,?,?,?,?,?,?,?)""",
                [(key(m["name"]),primary,i,m["name"],m["label"],m["kind"],m["repository"],m["workflow"],m["branch"])
                 for i,m in enumerate(members)])
        except sqlite3.IntegrityError:
            raise ValueError("이미 다른 그룹에 연결된 작업 폴더가 있습니다.") from None
        con.execute("DELETE FROM workspaces WHERE primary_name=?", (primary,))
        if directory:
            con.execute("INSERT INTO workspaces VALUES(?,?,?)",(primary,str(directory),json.dumps({m["name"]:m["folder"] for m in members})))
        if local:
            con.execute("INSERT OR REPLACE INTO local_roots VALUES(?,?,?)",(primary,str(info.st_dev),str(info.st_ino)))
        if old and old["directory"] and remapped:
            from project_views import discard_services
            discard_services(con,primary)
        if not old and creation_services:
            from dev_service_config import group_binding
            from project_views import initial_preview
            initial_preview(con,primary,creation_preview,services=creation_services,
                            binding=group_binding(primary,directory,members))
        elif creation_preview and not old:
            from project_views import initial_preview
            initial_preview(con,primary,creation_preview)
        return {"group": group(con, primary), "revision": revision}


def runs(primary, name):
    key(primary)
    key(name)
    with database() as con:
        member = con.execute("SELECT * FROM members WHERE group_name=? AND name=? AND kind='ios'", (primary,name)).fetchone()
    if not member:
        raise ValueError("해당 그룹에 연결한 iOS 저장소를 선택하세요.")
    directory = member_directory(name) or root() / name
    if directory.resolve() != directory or (repository(directory) or "").casefold() != member["repository"].casefold():
        raise ValueError("연결한 작업 폴더와 원본 저장소를 다시 확인하세요.")
    repo, workflow, branch = member["repository"], member["workflow"], member["branch"]
    args = ["run","list","--repo","github.com/"+repo,"--limit","20","--json",RUN_FIELDS]
    if workflow:
        args.extend(["--workflow", workflow, "--all"])
    if branch:
        args.extend(["--branch", branch])
    result = json.loads(ops.gh(*args))
    url = "https://github.com/" + repo + "/actions"
    if workflow:
        url += "/workflows/" + quote(workflow)
    return {"repository":repo,"workflow":workflow,"branch":branch,"workflowUrl":url,"runs":result}


def request(method, parts, body):
    if parts[:2] != ["api","project-groups"]:
        return None
    if method == "GET" and len(parts) == 2:
        return inventory()
    if method=="POST" and len(parts)==3 and parts[2] in ("folder-choice","folder-choice-status") and "directory" in body and "revision" not in body:
        from folder_consent import folder_status, request_folder
        from folder_import import roots
        value=body["directory"]
        if not isinstance(value,str) or not value or len(value)>2048 or any(unicodedata.category(c)=="Cc" for c in value):
            raise ValueError("프로젝트 폴더의 절대 경로를 입력하세요.")
        path=Path(value)
        bases=roots()
        if (not path.is_absolute() or not any(base in path.parents for base in bases) or path in bases
                or any(part.startswith(".") for part in path.parts) or str(path)!=value or path.resolve()!=path):
            raise ValueError("허용된 개발 경로 아래의 프로젝트 폴더를 선택하세요.")
        return request_folder(value,setup=True) if parts[2]=="folder-choice" else folder_status(value)
    if method == "POST" and parts[2:] == ["prepare","workspace"]:
        from workspace_create import create_workspace
        return create_workspace(body)
    if method=="POST" and parts[2:]==["discover-root"] and "members" not in body:
        return discover(body.get("directory"))
    if method=="POST" and len(parts)==4 and parts[3]=="local":
        if not isinstance(body,dict) or set(body)-{"revision","directory","title","previewUrl","devServices"}:
            raise ValueError("단일 원본 프로젝트의 이름과 경로를 확인하세요.")
        if "previewUrl" in body or "devServices" in body:
            from project_views import preview_url
            if type(body.get("revision")) is not int or body["revision"]!=0:
                raise ValueError("기존 프로젝트의 미리보기 주소는 프로젝트 탭 설정에서 변경하세요.")
            from dev_service_config import validate
            rows=validate(body.get("devServices",[]),parts[2],[parts[2]])
            address=preview_url(body.get("previewUrl",""))
            primary=parts[2]
            with role_lock("prepare/name/"+key(primary),True):
                with database() as con:
                    existing=group(con,primary)
                if (existing and existing.get("mode")=="local" and existing["title"]==body.get("title")
                        and existing["directory"]==body.get("directory")):
                    physical_group(primary)
                    return {"group":existing,"revision":existing["revision"]}
                return save(primary,body,local=True,creation_preview=address,creation_services=rows)
        return save(parts[2],body,local=True)
    if len(parts)==4 and (method, parts[3]) in (("POST","authorize-root"),("GET","folder-access")):
        from folder_consent import folder_status, request_folder
        with role_lock("workspace/"+key(parts[2]),False):
            with database() as con:
                config=group(con,parts[2])
            if not config or not config["directory"]:
                raise ValueError("공통 작업 폴더가 등록되어 있지 않습니다.")
            # Use only the administrator-registered root, never a path from the request.
            if body:
                raise ValueError("등록된 작업 폴더만 선택할 수 있습니다.")
            directory=config["directory"]
            return request_folder(directory) if method=="POST" else folder_status(directory)
    if len(parts) in (5,6) and parts[3]=="workspace":
        from workspace_files import workspace_action
        with role_lock("workspace/"+key(parts[2]),False):
            config,path=physical_group(parts[2])
            return workspace_action(method,parts[4:],body,config,path)
    if method == "POST" and len(parts) == 3:
        return save(parts[2], body)
    if method == "GET" and len(parts) == 5 and parts[3] == "runs":
        return runs(parts[2], parts[4])
    raise ValueError("프로젝트 그룹 요청을 확인하세요.")
