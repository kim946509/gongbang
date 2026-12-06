"""Create a Mac source workspace from existing, cloned, or new private repositories."""
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import uuid

import folder_import
import files
import project_groups as groups
import project_ops as ops


def destination(value):
    if not isinstance(value, str) or not 0 < len(value) <= 2048 or "\0" in value:
        raise ValueError("공통 작업 폴더의 절대 경로를 입력하세요.")
    path = Path(value)
    if path.is_dir():
        return groups.allowed_directory(value)
    if (os.path.lexists(path) or not path.is_absolute() or path.resolve() != path
            or any(part.startswith(".") for part in path.parts) or not path.parent.is_dir()
            or not any(root in path.parents for root in folder_import.roots())):
        raise ValueError("허용된 개발 경로에서 기존 폴더 또는 바로 만들 새 폴더를 지정하세요.")
    return path


def alias(primary, folder):
    name = re.sub(r"[^\w.-]+", "-", folder).strip(".-") or "repo"
    value = primary + "-" + name
    if len(value) > 64:
        value = value[:51] + "-" + hashlib.sha256(value.encode()).hexdigest()[:12]
    return value


def components(body, path, primary):
    rows, layout = body.get("members"), body.get("layout")
    if (not isinstance(rows, list) or layout not in ("single", "multi")
            or (layout == "single" and len(rows) != 1) or (layout == "multi" and len(rows) < 2)):
        raise ValueError("단일 프로젝트에는 저장소 하나, 여러 저장소 프로젝트에는 두 개 이상을 추가하세요.")
    members, modes, names, dirs, repos = [], [], set(), set(), set()
    for row in rows:
        if not isinstance(row, dict) or row.get("mode") not in ("existing", "new", "import"):
            raise ValueError("각 저장소의 시작 방식을 선택하세요.")
        mode = row["mode"]
        folder = groups.folder_name(row.get("folder"))
        repo = row.get("repository", "")
        if mode == "existing":
            actual = groups.repository(path / folder)
            if not actual or not isinstance(repo, str) or (repo and actual.casefold() != repo.casefold()):
                raise ValueError(folder + " 폴더의 GitHub 원본 저장소를 다시 확인하세요.")
            repo = actual
        if not isinstance(repo, str) or not ops.REPO.fullmatch(repo) or repo.endswith((".git", ".")):
            raise ValueError("GitHub 저장소는 소유자/저장소 형식으로 입력하세요.")
        name = primary if not members else alias(primary, folder)
        kind = row.get("kind", "server")
        if kind not in ("server", "ios", "docs"):
            raise ValueError("저장소의 역할을 선택하세요.")
        workflow, branch = groups.workflow_fields(kind, row)
        if groups.key(name) in names or folder.casefold() in dirs or repo.casefold() in repos:
            raise ValueError("같은 작업 폴더 또는 원본 저장소를 두 번 추가할 수 없습니다.")
        names.add(groups.key(name))
        dirs.add(folder.casefold())
        repos.add(repo.casefold())
        members.append(dict(name=name, label=groups.text(row.get("label") or folder, 80, "저장소 표시 이름"),
                            kind=kind, folder=folder, repository=repo, workflow=workflow, branch=branch))
        modes.append(mode)
    return members, modes


def claim(path, repository, mode):
    # Persist ownership across gateway restarts, including a lost response after a remote create.
    identity = json.dumps([str(path), repository.casefold(), mode])
    with groups.database() as con:
        con.execute("CREATE TABLE IF NOT EXISTS source_claims (target TEXT PRIMARY KEY, token TEXT NOT NULL)")
        con.execute("INSERT OR IGNORE INTO source_claims VALUES(?,?)", (identity, uuid.uuid4().hex))
        return con.execute("SELECT token FROM source_claims WHERE target=?", (identity,)).fetchone()[0]


def remote_info(repository):
    result = ops.command(["gh", "api", "repos/" + repository], allow_failure=True)
    if result.returncode:
        if "HTTP 404" in result.stderr:
            return None
        raise ValueError(repository + " 저장소를 확인할 수 없습니다. GitHub 연결과 권한을 확인하세요.")
    return json.loads(result.stdout)


def check_remote(repository, mode, token):
    info = remote_info(repository)
    if info is None:
        if mode == "import":
            raise ValueError(repository + " 저장소를 찾을 수 없습니다.")
        return False
    if info.get("full_name", "").casefold() != repository.casefold():
        raise ValueError(repository + " 저장소의 현재 소유자와 이름을 확인하세요.")
    if mode == "new" and not (info.get("private") and info.get("description") == "Gongbang workspace " + token):
        raise ValueError(repository + " 저장소가 이미 존재합니다. 기존 저장소 가져오기를 선택하세요.")
    return True


def owned_checkout(path, repository, token):
    return (groups.repository(path) or "").casefold() == repository.casefold() and (
        ops.git(path, "config", "--local", "--get", "gongbang.workspace-create",
                allow_failure=True).stdout.strip() == token)


def publish(root_fd, source, folder):
    # Both names are relative to our open workspace. An exclusive rename never
    # replaces a folder created by Finder or another process during the clone.
    libc = ctypes.CDLL(None, use_errno=True)
    call, flag = (libc.renameatx_np, 4) if sys.platform == "darwin" else (libc.renameat2, 1)
    if call(root_fd, os.fsencode(source), root_fd, os.fsencode(folder), flag):
        error = ctypes.get_errno()
        if error in (errno.EEXIST, errno.ENOTEMPTY):
            raise ValueError(folder + " 폴더가 이미 사용 중입니다.")
        raise OSError(error, os.strerror(error))


def checkout(path, root_fd, member, mode, token, remote_exists):
    repo, target = member["repository"], path / member["folder"]
    if os.path.lexists(target):
        if remote_exists and owned_checkout(target, repo, token):
            return
        raise ValueError(member["folder"] + " 폴더와 원본 저장소를 다시 확인하세요.")
    if mode == "new" and not remote_exists:
        ops.gh("repo", "create", repo, "--private", "--add-readme", "--description", "Gongbang workspace " + token)
        if not check_remote(repo, mode, token):
            raise ValueError(repo + " 저장소 생성 결과를 다시 확인하세요.")
    with tempfile.TemporaryDirectory(dir=path, prefix=".gongbang-") as tmp:
        tree = Path(tmp) / "checkout"
        ops.git(None, "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
                "clone", "--no-tags", "--", ops.remote_url(member), str(tree))
        if (groups.repository(tree) or "").casefold() != repo.casefold():
            raise ValueError(repo + " 체크아웃의 원본을 확인하지 못했습니다.")
        ops.git(tree, "config", "--local", "gongbang.workspace-create", token)
        publish(root_fd, tree.relative_to(path), member["folder"])


def create_workspace(body):
    import project_views
    if not isinstance(body, dict):
        raise ValueError("프로젝트 생성 정보를 확인하세요.")
    address=project_views.preview_url(body.get("previewUrl",""))
    primary = body.get("name")
    if not isinstance(primary, str) or not ops.SLUG.fullmatch(primary) or primary.endswith("-"):
        raise ValueError("프로젝트 이름을 영문 소문자, 숫자, 하이픈 1~40자로 입력하세요.")
    title = groups.text(body.get("title") or primary, 100, "프로젝트 이름")
    path = destination(body.get("directory"))
    with groups.role_lock("prepare/name/" + primary, True), groups.role_lock("prepare/directory/" + str(path), True):
        members, modes = components(body, path, primary)
        from dev_service_config import validate
        rows=validate(body.get("devServices",[]),primary,{m["name"] for m in members},
                      folders={m["folder"]:m["name"] for m in members})
        inventory = groups.inventory()
        for group in inventory["groups"]:
            if group["primary"] == primary:
                if group["title"] == title and group["directory"] == str(path) and group["members"] == members:
                    groups.workspace_directory(primary)
                    return {"group": group}
                raise ValueError("같은 이름의 프로젝트가 있습니다.")
            if group["directory"] and Path(group["directory"]) == path:
                raise ValueError("이미 등록한 작업 폴더입니다. 해당 프로젝트에서 구성을 편집하세요.")
        used = {groups.key(m["name"]) for g in inventory["groups"] for m in g["members"]}
        prepared = []
        for member, mode in zip(members, modes):
            name, repo = member["name"], member["repository"]
            if groups.key(name) in used or os.path.lexists(groups.root() / name) or ops.get(name):
                raise ValueError(name + " 이름은 기존 프로젝트에서 사용 중입니다.")
            if mode != "existing":
                target = path / member["folder"]
                token = claim(target, repo, mode)
                if os.path.lexists(target) and not owned_checkout(target, repo, token):
                    raise ValueError(member["folder"] + " 폴더가 이미 있습니다. 기존 하위 폴더를 선택하세요.")
                prepared.append((member, mode, token, check_remote(repo, mode, token)))
        path.mkdir(mode=0o700, exist_ok=True)
        groups.allowed_directory(str(path))
        with files.directory_fd(path) as root_fd:
            for member, mode, token, exists in prepared:
                checkout(path, root_fd, member, mode, token, exists)
            if not os.path.samestat(path.stat(), os.fstat(root_fd)):
                raise ValueError("공통 작업 폴더가 변경되었습니다. 경로를 다시 확인하세요.")
            return groups.save(primary, dict(title=title, directory=str(path), revision=0, members=members),
                               creation_preview=address, creation_services=rows)
