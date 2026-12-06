"""Create independent local working copies inside the Mac's managed workspace."""
import fcntl
import io
import os
from pathlib import Path
import tarfile
import tempfile

import project_ops as ops
from runtime_live import snapshot


def roots():
    from installation_settings import validated
    default = str(Path.home().resolve() / "Developer")
    configured = validated("GONGBANG_IMPORT_ROOTS", os.environ.get("GONGBANG_IMPORT_ROOTS", default))
    result = []
    for value in configured.split(os.pathsep):
        if not value:
            continue
        path = Path(value)
        if path.is_dir() and not path.is_symlink():
            real = path.resolve()
            validated("GONGBANG_IMPORT_ROOTS", str(real))
            if real not in result:
                result.append(real)
    return result


def copy_sources(source, tree):
    if (source/".git").exists():
        if ops.git(source,"rev-parse","--show-toplevel").stdout.strip() != str(source):
            raise ValueError("Git 저장소의 최상위 폴더를 선택하세요.")
        if ops.git(source,"status","--porcelain").stdout.strip():
            raise ValueError("아직 커밋되지 않은 변경이 있습니다. 현재 파일을 커밋한 뒤 가져오세요.")
        before = ops.git(source,"rev-parse","HEAD").stdout.strip()
        ops.git(None,"-c","protocol.allow=never","-c","protocol.file.allow=always",
                "clone","--no-local","--no-tags","--single-branch","--",str(source),str(tree))
        if ops.git(tree,"rev-parse","HEAD").stdout.strip()!=before:
            raise ValueError("가져오는 동안 소스 브랜치가 바뀌었습니다. 다시 시도하세요.")
        ops.git(tree,"remote","remove","origin")
        return
    archive,_=snapshot(source)
    tree.mkdir()
    with tarfile.open(fileobj=io.BytesIO(archive)) as packed:
        for item in packed:
            if not item.isfile():
                continue
            path=tree/item.name
            if path.suffix.lower() in (".pem",".key",".p12",".jks") or path.name.lower() in ("credentials.json","secrets.json","auth.json"):
                continue
            path.parent.mkdir(parents=True,exist_ok=True)
            with packed.extractfile(item) as src:
                path.write_bytes(src.read())
            path.chmod(0o700 if item.mode&0o111 else 0o600)
    ops.git(tree,"init","-q","-b","main")


def create(body):
    import project_groups
    with project_groups.role_lock(project_groups.key(body.get("name")), False):
        return _create(body)


def _create(body):
    name=body.get("name")
    mode=body.get("mode")
    if not isinstance(name,str) or not ops.SLUG.fullmatch(name) or name.endswith("-") or mode not in ("blank","copy","github"):
        raise ValueError("작업 폴더의 이름과 시작 방식을 확인하세요.")
    from dev_service_config import validate, publish_folder
    rows=validate(body.get("devServices",[]),name,[name])
    folder = ops.workspace({"name":name},False)
    folder.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if os.path.lexists(folder) or ops.get(name):
        raise ValueError("이름이 같은 프로젝트가 있습니다.")
    with tempfile.TemporaryDirectory(dir=folder.parent.parent) as temp:
        tree=Path(temp)/"checkout"
        if mode=="github":
            repository = body.get("repository")
            if not isinstance(repository,str) or not ops.REPO.fullmatch(repository) or repository.endswith((".git",".")):
                raise ValueError("GitHub 저장소는 소유자/저장소 형식으로 입력하세요.")
            branch = body.get("branch", "")
            if not isinstance(branch,str) or (branch and (len(branch)>100 or branch.startswith("-") or
                    ops.git(None,"check-ref-format","refs/heads/"+branch,allow_failure=True).returncode)):
                raise ValueError("가져올 브랜치 이름을 확인하세요.")
            options = ["--branch",branch] if branch else []
            ops.git(None,"-c","protocol.allow=never","-c","protocol.https.allow=always",
                    "clone","--no-tags",*options,"--",ops.remote_url({"repository":repository}),str(tree))
        elif mode=="copy":
            value=body.get("directory")
            if not isinstance(value,str) or not 0<len(value)<2048:
                raise ValueError("가져올 Mac 개발 폴더의 경로를 입력하세요.")
            source=Path(value).expanduser()
            if (not source.is_absolute() or source.resolve()!=source or not source.is_dir() or
                    not any(root in source.parents and all(not part.startswith(".") for part in source.relative_to(root).parts)
                            for root in roots())):
                raise ValueError("등록된 개발 경로 안의 실제 프로젝트 폴더를 선택하세요.")
            copy_sources(source,tree)
        else:
            tree.mkdir()
            ops.git(tree,"init","-q","-b","main")
            (tree/"README.md").write_text("# "+name+"\n")
        with (folder.parent.parent/".create.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if os.path.lexists(folder) or ops.get(name):
                raise ValueError("이름이 같은 프로젝트가 있습니다.")
            publish_folder(tree,folder,rows)
    return {"name":name,"host":"mac",**({"repository":repository} if mode=="github" else {})}
