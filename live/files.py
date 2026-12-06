"""Executed using a fixed project root on the target machine."""
import base64
import contextlib
import secrets
import stat
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def host_project_root():
    home = Path.home().resolve()
    path = Path(os.environ.get("GONGBANG_PROJECT_ROOT") or home / ".gongbang" / "projects").expanduser()
    if not path.is_absolute() or path.resolve() != path or path in (home, *home.parents):
        raise ValueError("프로젝트 루트의 실제 하위 폴더를 지정하세요.")
    return path


def terminal_directory(fd):
    for marker in (".git","ci-key-location","Upload.plist"):
        try: os.stat(marker,dir_fd=fd,follow_symlinks=False)
        except FileNotFoundError: continue
        return False
    return True


# This module also runs standalone on the mini PC. Remove recognizable secret
# values on that host before an eligible text file travels back to the gateway.
TERMINAL_CREDENTIAL = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:github_pat_|gh[pousr]_|sk-(?:proj-|ant-)?)[\w-]{16,}"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bxox[baprs]-[A-Za-z0-9-]{20,}"
    r"|\bBearer\s+[a-zA-Z0-9._~+/=-]{20,}"
    r"|(?:https?|postgres(?:ql)?|rediss?)://[^/\s@:]*:[^/\s@]+@"
    r"""|\b(?:api[_-]?key|secret(?:[_-]?key)?|password|(?:access[_-]?)?token)\s*["']?\s*[:=]\s*["'][^"'\n]{5,}["']"""
    r"|^\s*(?:export\s+)?[\w-]*(?:secret|password|token|api[_-]?key)[\w-]*\s*[:=]\s*[^\s]{5,}", re.I|re.M)


def terminal_text(value):
    if TERMINAL_CREDENTIAL.search(value):
        raise ValueError("인증 정보가 포함될 수 있는 파일은 터미널에 복사하지 않습니다.")

def github_origin(project):
    if not (project / ".git").is_dir() or (project / ".git").is_symlink():
        return ""
    remote = subprocess.run(["git", "-C", str(project), "config", "--local", "--get", "remote.origin.url"],
                            capture_output=True, text=True, timeout=5)
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)/?", remote.stdout.strip(), re.I)
    return match[1].removesuffix(".git") if match else ""


DOCUMENT_TYPES = {".md", ".markdown", ".txt", ".py", ".js", ".jsx", ".ts", ".tsx", ".css", ".html",
                  ".java", ".kt", ".swift", ".go", ".rs", ".c", ".cpp", ".h", ".rb", ".sql", ".sh", ".toml"}


def project_chapter(project, path, *, permit_part=None, check_content=None):
    if not isinstance(path, str) or (Path(path).name.casefold() != "readme" and
                                    Path(path).suffix.casefold() not in DOCUMENT_TYPES):
        raise ValueError("Markdown 문서 또는 지원되는 소스 파일을 선택하세요.")

    def visible(part):
        lower = part.casefold()
        return (lower not in {"node_modules", "__pycache__", "logs", "secrets", "credentials", "private_keys"}
                and not lower.startswith(("secrets.", "credentials.", "service-account", "service_account"))
                and (not permit_part or permit_part(part)))

    def safe_text(text):
        if TERMINAL_CREDENTIAL.search(text):
            raise ValueError("인증 정보가 포함될 수 있는 문서는 열 수 없습니다.")
        if check_content:
            check_content(text)

    result = source_file(project, "read", {"path": path}, permit_part=visible,
                         permit_directory=terminal_directory, check_content=safe_text)
    markdown = Path(path).suffix.casefold() in (".md", ".markdown") or Path(path).name.casefold() == "readme"
    return {"path": path, "text": result["text"], "format": "markdown" if markdown else "text",
            "repository": github_origin(project)}


def project_readme(project, **checks):
    with directory_fd(project) as fd:
        names = sorted(n for n in os.listdir(fd) if n.casefold() in ("readme.md", "readme.markdown", "readme"))
    if not names:
        return {"path": None}
    name = min(names, key=lambda n: (("readme.md", "readme.markdown", "readme").index(n.casefold()), n != "README.md"))
    return project_chapter(project, name, **checks)


def execute(action, data, publish_folder=None):
    root = host_project_root()
    if action!="terminal-identity" and "terminalIdentity" not in data:
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if action == "list":
        return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.is_symlink())
    name = data.get("project","")
    if not isinstance(name,str) or not re.fullmatch(r"[\w-][\w.-]{0,63}",name):
        raise ValueError("프로젝트 이름은 문자, 숫자, 점, 밑줄, 하이픈으로 입력하세요.")
    project = root / name
    if project.is_symlink():
        raise ValueError("연결된 폴더는 열 수 없습니다.")
    if action == "create":
        repo=data.get("repository","")
        if repo and (not isinstance(repo,str) or not re.fullmatch(r"https://github\.com/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+",repo)):
            raise ValueError("공개 GitHub 저장소 HTTPS 주소를 입력하세요.")
        if project.exists():
            raise FileExistsError
        # Publish only a fully initialized project. A failed Git command leaves the
        # name available to retry, and concurrent creates cannot overwrite a winner.
        with tempfile.TemporaryDirectory(dir=root.parent) as temp:
            checkout=Path(temp)/"source"
            if repo:
                env=dict(os.environ,GIT_TERMINAL_PROMPT="0",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull)
                subprocess.run(["git","-c","credential.helper=","-c","http.followRedirects=false","-c","core.hooksPath=/dev/null","clone","--depth","1","--",repo,str(checkout)],env=env,check=True,timeout=90)
            else:
                checkout.mkdir(mode=0o700)
                (checkout/"README.md").write_text("# "+name+"\n")
                subprocess.run(["git","init","-q",str(checkout)],check=True)
            with (root.parent/".create.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                if os.path.lexists(project):
                    raise FileExistsError
                if publish_folder is None:
                    checkout.rename(project)
                else:
                    publish_folder(checkout,project)
        return {"name":name}
    if not project.is_dir():
        raise ValueError("프로젝트를 찾을 수 없습니다.")
    if action == "terminal-identity" or "terminalIdentity" in data:
        with directory_fd(project) as fd:
            identity=directory_identity(fd)
        if action == "terminal-identity":
            return {"identity":identity}
        if data["terminalIdentity"] != identity or action not in ("files","read"):
            raise ValueError("프로젝트 작업 폴더가 변경되었습니다.")
        if action=="files":
            with directory_fd(project) as fd:
                if directory_identity(fd)!=identity:
                    raise ValueError("프로젝트 작업 폴더가 변경되었습니다.")
                paths=[]
                for parent,dirs,names,leaf in os.fwalk(".",dir_fd=fd,follow_symlinks=False):
                    if parent!="." and not terminal_directory(leaf):
                        dirs[:]=[]
                        continue
                    dirs[:]=sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules","__pycache__"))
                    for name in sorted(names):
                        if name.startswith("."): continue
                        try: entry=os.stat(name,dir_fd=leaf,follow_symlinks=False)
                        except FileNotFoundError: continue
                        if stat.S_ISREG(entry.st_mode) and entry.st_nlink==1 and entry.st_size<=LIMIT:
                            paths.append((Path(parent)/name).as_posix())
                        if len(paths)>=2000: return paths
                return paths
        return source_file(project,action,data,permit_directory=terminal_directory,check_content=terminal_text,
                           expected_identity=identity)
    if action == "origin":
        return github_origin(project)
    if action == "readme":
        return project_readme(project)
    if action == "chapter":
        return project_chapter(project, data.get("path"))
    if action in ("revision","git","diff","history","commit"):
        return git_action(action,data,project)
    if action == "files":
        paths=[]
        for directory, dirs, files in os.walk(project):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules","__pycache__") and not (Path(directory)/d).is_symlink())
            for f in sorted(files):
                p=Path(directory)/f
                if not f.startswith(".") and p.is_file() and not p.is_symlink():
                    paths.append(str(p.relative_to(project)))
                    if len(paths)>=2000:
                        return paths
        return paths
    with (root.parent/("."+name+".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return source_file(project,action,data)


def git_action(action,data,project):
    if action == "revision":
        git=["git","-C",str(project)]
        return {"head":subprocess.check_output(git+["rev-parse","--short","HEAD"],text=True).strip(),
                "clean":not subprocess.check_output(git+["status","--porcelain"])}
    if action == "diff":
        diff=subprocess.run(["git","-C",str(project),"diff","--no-ext-diff","--no-textconv","HEAD"],capture_output=True)
        if diff.returncode:
            diff=subprocess.run(["git","-C",str(project),"diff","--no-ext-diff","--no-textconv"],capture_output=True)
        return {"text":diff.stdout[:60000].decode(errors="replace")}
    if action == "commit":
        message=data.get("message","")
        if not isinstance(message,str) or not 0<len(message.strip())<=500:
            raise ValueError("커밋 메시지를 입력하세요.")
        git=["git","-C",str(project),"-c","core.hooksPath=/dev/null","-c","user.name=Gongbang","-c","user.email=gongbang@localhost","-c","commit.gpgSign=false"]
        subprocess.run(git+["add","-A","--",".",":(exclude).gongbang-lock"],check=True)
        proc=subprocess.run(git+["commit","-m",message],capture_output=True)
        if proc.returncode:
            raise ValueError("커밋할 변경이 있는지 확인하세요.")
        return {"text":subprocess.check_output(git+["rev-parse","--short","HEAD"],text=True).strip()}
    if action == "history":
        proc = subprocess.run(["git","-C",str(project),"log","-30","--format=%h%x1f%as%x1f%s"],
                              capture_output=True, text=True, errors="replace")
        if proc.returncode and subprocess.run(["git","-C",str(project),"rev-parse","--verify","HEAD"],
                                              capture_output=True).returncode == 0:
            raise ValueError("커밋 이력을 조회할 수 없습니다.")
        return [dict(zip(("sha","date","subject"), line.split("\x1f",2))) for line in proc.stdout.splitlines()]
    if action == "git":
        return {"text":subprocess.check_output(["git","-C",str(project),"status","--short","--branch"],text=True)}

DIR_FLAGS=os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
SEARCH_DIR_FLAGS=os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os,"O_SEARCH",getattr(os,"O_PATH",os.O_RDONLY))
LIMIT=60000


@contextlib.contextmanager
def directory_fd(path):
    """Open a canonical absolute path without following links in any component."""
    if not path.is_absolute():
        raise ValueError("프로젝트 경로를 확인하세요.")
    parts=path.parts[1:]
    fd=os.open("/",SEARCH_DIR_FLAGS if parts else DIR_FLAGS)
    try:
        for index,part in enumerate(parts):
            if part in (".",".."):
                raise ValueError("프로젝트 경로를 확인하세요.")
            flags=DIR_FLAGS if index==len(parts)-1 else SEARCH_DIR_FLAGS
            child=os.open(part,flags,dir_fd=fd)
            os.close(fd)
            fd=child
        yield fd
    finally:
        os.close(fd)


def directory_identity(fd):
    info=os.fstat(fd)
    # Filesystems without a creation timestamp may recycle an empty directory's
    # inode immediately. Conservatively invalidate on metadata changes there.
    stamp=(info.st_dev,info.st_ino,getattr(info,"st_birthtime_ns",getattr(info,"st_birthtime",info.st_ctime_ns)))
    return hashlib.sha256(repr(stamp).encode()).hexdigest()


def source_file(project,action,data,*,permit_part=None,permit_directory=None,check_content=None,scope=b"",expected_identity=None):
    value=data.get("path")
    if not isinstance(value,str) or not value or len(value)>512:
        raise ValueError("프로젝트 내 상대 경로를 입력하세요.")
    parts=value.split("/")
    if any(not part or part.startswith(".") or "\\" in part or any(ord(c)<32 for c in part)
           or (permit_part and not permit_part(part)) for part in parts):
        raise ValueError("편집 가능한 프로젝트 상대 경로를 입력하세요.")
    content=data.get("text")
    if action not in ("read","save"):
        raise ValueError("파일 작업을 확인하세요.")
    if action=="save":
        if not isinstance(content,str) or len(content.encode())>LIMIT or "\0" in content:
            raise ValueError("60KB 이하의 텍스트만 저장할 수 있습니다.")
        if check_content:
            check_content(content)
    revision=lambda raw: hashlib.sha256(scope+raw).hexdigest()
    with directory_fd(project) as root, contextlib.ExitStack() as fds:
        if expected_identity is not None and directory_identity(root)!=expected_identity:
            raise ValueError("프로젝트 작업 폴더가 변경되었습니다.")
        fd=root
        for part in parts[:-1]:
            if action=="save":
                try: os.mkdir(part,0o755,dir_fd=fd)
                except FileExistsError: pass
            fd=os.open(part,DIR_FLAGS,dir_fd=fd)
            fds.callback(os.close,fd)
            if permit_directory and not permit_directory(fd):
                raise ValueError("연결된 저장소와 개발 문서 안의 경로를 선택하세요.")
        name=parts[-1]
        try:
            source=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        except FileNotFoundError:
            source=None
        old=info=None
        if source is not None:
            with os.fdopen(source,"rb") as stream:
                info=os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>LIMIT:
                    raise ValueError("60KB 이하의 일반 텍스트 파일만 편집할 수 있습니다.")
                raw=stream.read(LIMIT+1)
                if len(raw)>LIMIT or b"\0" in raw:
                    raise ValueError("60KB 이하의 일반 텍스트 파일만 편집할 수 있습니다.")
                try: old=raw.decode()
                except UnicodeDecodeError: raise ValueError("UTF-8 텍스트 파일을 선택하세요.") from None
                if check_content: check_content(old)
        if action=="read":
            if old is None: raise ValueError("파일을 찾을 수 없습니다.")
            return {"text":old,"revision":revision(raw)}
        if "revision" not in data or data["revision"]!=(revision(raw) if old is not None else None):
            raise ValueError("파일이 변경되었습니다. 다시 열어 확인하세요.")
        temp=".gongbang-"+secrets.token_hex(16)
        output=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        try:
            with os.fdopen(output,"wb") as stream:
                if info is not None: os.fchmod(stream.fileno(),stat.S_IMODE(info.st_mode)&0o777)
                stream.write(content.encode())
                stream.flush()
                os.fsync(stream.fileno())
            if info is None:
                try: os.link(temp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
                except FileExistsError: raise ValueError("파일이 변경되었습니다. 다시 열어 확인하세요.") from None
            else:
                latest=os.stat(name,dir_fd=fd,follow_symlinks=False)
                if latest.st_nlink!=1 or (latest.st_ino,latest.st_ctime_ns)!=(info.st_ino,info.st_ctime_ns):
                    raise ValueError("파일이 변경되었습니다. 다시 열어 확인하세요.")
                os.replace(temp,name,src_dir_fd=fd,dst_dir_fd=fd)
        finally:
            with contextlib.suppress(FileNotFoundError): os.unlink(temp,dir_fd=fd)
        return {"revision":revision(content.encode())}
if __name__=="__main__":
    try:
        print(json.dumps(execute(sys.argv[1],json.loads(base64.b64decode(sys.argv[2])))))
    except FileExistsError:
        print(json.dumps({"error":"같은 이름의 프로젝트가 이미 있습니다."}))
    except (OSError, ValueError, subprocess.SubprocessError):
        exc=sys.exc_info()[1]
        print(json.dumps({"error":str(exc) if isinstance(exc,ValueError) else "파일 작업을 완료하지 못했습니다."}))
