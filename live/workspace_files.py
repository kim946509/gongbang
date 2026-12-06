"""Read and edit the configured physical workspace without entering unrelated worktrees."""
import contextlib
import fcntl
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

import files
import project_ops
from project_developer import SENSITIVE

SKIP={"node_modules","__pycache__","venv","build","target","dist","coverage","vendor","deriveddata","out",
      "pods","xcuserdata","caches","artifacts","archives","logs","secrets","credentials","private_keys"}
PRIVATE_NAMES={"credentials.json","secrets.json","auth.json","ci-key-location","id_rsa","id_ed25519",
               "google-services.json","googleservice-info.plist","local.properties","key.properties"}
PRIVATE_SUFFIX={".pem",".key",".p8",".p12",".pfx",".jks",".keystore",".mobileprovision",".env",
                ".xcarchive",".provisionprofile",".xcuserstate",".cer",".der",".log",".keychain-db"}
BINARY_SUFFIX={".jpg",".jpeg",".png",".gif",".webp",".ico",".pdf",".zip",".gz",".jar",".class",".ttf",
               ".woff",".woff2",".mp4",".mov",".blend",".sqlite",".db",".dylib",".exe",".o",".bin"}


def allowed(part):
    lower=part.casefold()
    return (bool(part) and not part.startswith(".") and len(part)<=255 and "\\" not in part
            and all(ord(c)>=32 for c in part) and lower not in SKIP|PRIVATE_NAMES
            and not lower.startswith(("authkey_","service-account","service_account","credentials.","secrets."))
            and Path(lower).suffix not in PRIVATE_SUFFIX|BINARY_SUFFIX)


def regular_dir(fd):
    for marker in (".git","ci-key-location","Upload.plist"):
        try: os.stat(marker,dir_fd=fd,follow_symlinks=False)
        except FileNotFoundError: continue
        return False
    return True


def visible_names(path, excluded=(), *, identity=None, metadata=False):
    with files.directory_fd(path) as base:
        if identity is not None and identity!=files.directory_identity(base):
            raise ValueError('조회할 원본 폴더가 변경되었습니다.')
        for parent,dirs,names,fd in os.fwalk(".",dir_fd=base,follow_symlinks=False):
            if parent!="." and not regular_dir(fd):
                dirs[:]=[]
                continue
            dirs[:]=sorted(d for d in dirs if allowed(d) and (parent!="." or d not in excluded))
            for file in sorted(names):
                if not allowed(file):
                    continue
                try: info=os.stat(file,dir_fd=fd,follow_symlinks=False)
                except FileNotFoundError: continue
                rel=(Path(parent)/file).as_posix()
                if stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size<=files.LIMIT and len(rel)<=512:
                    if metadata:
                        yield rel,(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
                    else:
                        yield rel


def text_check(value):
    if SENSITIVE.search(value):
        raise ValueError("인증 정보가 포함된 파일 내용은 표시하거나 저장할 수 없습니다.")


@contextlib.contextmanager
def edit_lock(path, exclusive):
    directory=project_ops.data_dir()/"workspace-file-locks"
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    name=hashlib.sha256(os.fsencode(str(path))).hexdigest()
    with (directory/name).open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield


def checkout_git(path,fd,action,body,*,local=False):
    # Limit Git to literal paths and disable repository-defined hooks and external diffs.
    git=["git","--no-optional-locks","--literal-pathspecs","-c","core.hooksPath=/dev/null",
         "-c","core.fsmonitor=false","-c","commit.gpgSign=false","-c","user.name=Gongbang","-c","user.email=gongbang@localhost"]
    if local:
        git.extend(["--work-tree=.","--git-dir=.git"])
    def execute(*args,check=True,data=None):
        # Darwin's /dev/fd/N is not a directory. Change cwd in a fresh process
        # using the verified directory descriptor before invoking Git.
        script="import os,sys;os.fchdir(int(sys.argv[1]));os.execvp(sys.argv[2],sys.argv[2:])"
        proc=subprocess.run([sys.executable,"-I","-c",script,str(fd),*git,*args],
                            pass_fds=(fd,),input=data,capture_output=True,timeout=30)
        if check and proc.returncode: raise ValueError("Git 작업을 완료하지 못했습니다. 작업 트리 상태를 확인하세요.")
        return proc
    if action=="history":
        if execute("rev-parse","--verify","HEAD",check=False).returncode: return []
        result=execute("log","--no-show-signature","-30","--format=%h%x1f%as%x1f%s").stdout.decode(errors="replace")
        entries=[]
        for line in result.splitlines():
            sha,date,subject=line.split("\x1f",2)
            entries.append(dict(sha=sha,date=date,subject="인증 정보가 포함된 커밋 제목" if SENSITIVE.search(subject) else subject))
        return entries
    status=execute("status","--short","--branch","-z","--no-renames","--untracked-files=all").stdout
    entries=status.decode(errors="replace").split("\0")
    branch=entries.pop(0)
    changed=[(row[:2],row[3:]) for row in entries if row]
    safe=[]
    for state,rel in changed:
        if not all(allowed(p) for p in rel.split("/")):
            continue
        try:
            with contextlib.ExitStack() as fds:
                parent_fd=fd
                for part in rel.split("/")[:-1]:
                    parent_fd=os.open(part,files.DIR_FLAGS,dir_fd=parent_fd)
                    fds.callback(os.close,parent_fd)
                    if not regular_dir(parent_fd): raise ValueError()
                name=rel.split("/")[-1]
                info=os.stat(name,dir_fd=parent_fd,follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>files.LIMIT: continue
        except FileNotFoundError:
            if "D" not in state: continue
        except (ValueError,OSError):
            continue
        safe.append((state,rel))
    if action=="git":
        return {"text":"\n".join([branch]+[state+" "+rel for state,rel in safe])+"\n"}
    if action=="diff":
        if not safe: return {"text":""}
        args=["diff","--no-color","--no-ext-diff","--no-textconv","--no-renames"]
        paths=["--",*(rel for _,rel in safe)]
        if execute("rev-parse","--verify","HEAD",check=False).returncode==0:
            raw=execute(*args,"HEAD",*paths).stdout
        else:
            raw=execute(*args,"--cached",*paths).stdout+execute(*args,*paths).stdout
        result=raw.decode(errors="replace")
        # A newly added secret or a removed secret in HEAD is equally private.
        patches=re.split(r"(?=^diff --git )",result,flags=re.M)
        return {"text":"".join(patch for patch in patches if not SENSITIVE.search(patch))[:60000]}
    if len(safe)!=len(changed):
        raise ValueError("숨김 파일, 자격 증명, 링크 또는 큰 파일의 변경이 있습니다. 해당 변경은 로컬 Git에서 검토하세요.")
    if not safe:
        raise ValueError("커밋할 변경이 없습니다.")
    message=body.get("message")
    if not isinstance(message,str) or not 0<len(message.strip())<=500:
        raise ValueError("커밋 메시지를 입력하세요.")
    for state,rel in safe:
        if (path/rel).exists():
            files.source_file(path,"read",{"path":rel},permit_part=allowed,permit_directory=regular_dir,check_content=text_check)
        # Also check any separately staged content that could otherwise be committed.
        staged_size=execute("cat-file","-s",":"+rel,check=False)
        if not staged_size.returncode:
            if int(staged_size.stdout)>files.LIMIT:
                raise ValueError("큰 파일의 스테이징 내용을 로컬 Git에서 검토하세요.")
            text_check(execute("show",":"+rel).stdout.decode(errors="replace"))
    paths=b"".join(os.fsencode(rel)+b"\0" for _,rel in safe)
    execute("add","-A","--pathspec-from-file=-","--pathspec-file-nul",data=paths)
    execute("commit","--only","-m",message,"--pathspec-from-file=-","--pathspec-file-nul",data=paths)
    return {"text":execute("rev-parse","--short","HEAD").stdout.decode().strip()}


def linked_git(path, fd):
    """Recognize Git's reciprocal worktree pointers within allowed development roots."""
    from folder_import import roots
    marker=os.open('.git',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
    with os.fdopen(marker,'rb') as stream:
        raw=stream.read(4097)
    match=re.fullmatch(rb'gitdir: ([^\r\n\x00]+)\r?\n?',raw)
    if not match or len(raw)>4096:
        return False
    admin=Path(os.path.abspath(path/os.fsdecode(match[1])))
    if (admin.parent.name!='worktrees' or admin.parent.parent.name!='.git' or
            not any(base in admin.parents for base in roots())):
        return False
    try:
        with files.directory_fd(admin) as metadata:
            def pointer(name):
                file=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=metadata)
                with os.fdopen(file,'rb') as stream:
                    info=os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_size>4096:
                        return None
                    value=os.fsdecode(stream.read(4097)).rstrip('\r\n')
                    return Path(os.path.abspath(admin/value))
            return pointer('commondir')==admin.parent.parent and pointer('gitdir')==path/'.git'
    except (OSError,ValueError):
        return False


def local_identity(path, name):
    import project_groups as groups
    with files.directory_fd(path) as fd:
        if name is not None:
            with groups.database() as con:
                bound=con.execute('SELECT device,inode FROM local_roots WHERE primary_name=?',(name,)).fetchone()
            stat=os.fstat(fd)
            if not bound or tuple(bound)!=(str(stat.st_dev),str(stat.st_ino)):
                raise ValueError('등록된 원본 폴더가 변경되었습니다.')
        return files.directory_identity(fd)


def local_sources(path, identity, *, analysis=False):
    import insights
    records = {}
    total = size = skipped = 0
    limit = insights.LIMIT if analysis else 2000
    truncated = False
    for name in visible_names(path,identity=identity):
        if analysis and not name.endswith(insights.EXT):
            continue
        total += 1
        if len(records)>=limit or size>=16*1024*1024:
            truncated = True
            break
        try:
            file = files.source_file(path,'read',{'path':name}, permit_part=allowed,
                                     permit_directory=regular_dir,check_content=text_check,expected_identity=identity)
        except (ValueError,OSError):
            skipped += 1
            continue
        size += len(file['text'].encode())
        records[name] = file['text'] if analysis else file['revision']
    with files.directory_fd(path) as fd:
        if files.directory_identity(fd)!=identity:
            raise ValueError('조회 중 원본 폴더가 변경되었습니다.')
    return records,total,skipped,truncated


def local_insights(path, name=None):
    import insights
    identity=local_identity(path,name)
    sources,total,skipped,truncated=local_sources(path,identity,analysis=True)
    try:
        manifest=files.source_file(path,'read',{'path':'package.json'},permit_part=allowed,check_content=text_check,expected_identity=identity)
        package=json.loads(manifest['text'])
        next_app=isinstance(package,dict) and any(isinstance(package.get(k),dict) and 'next' in package[k]
                                          for k in ('dependencies','devDependencies'))
    except (OSError,ValueError):
        next_app=False
    result=insights.analyze(sources,list(sources),partial=0,skipped=skipped,truncated=truncated,next_app=next_app)
    result['total']=total
    return result


def missing_source(root, relative):
    """Only report deletion when the stored path really disappeared."""
    parent=root
    with contextlib.ExitStack() as handles:
        try:
            *parts,name=relative.split('/')
            for part in parts:
                parent=os.open(part,files.DIR_FLAGS,dir_fd=parent)
                handles.callback(os.close,parent)
                if not regular_dir(parent):
                    return False
            os.stat(name,dir_fd=parent,follow_symlinks=False)
        except FileNotFoundError:
            return True
        except OSError:
            pass
    return False


def unversioned(path, config):
    """Compare eligible source text with its first observed hashes, kept outside the project."""
    import project_groups as groups
    identity=local_identity(path,config['primary'])
    current,_,skipped,truncated=local_sources(path,identity)
    complete=not (truncated or skipped)
    identity=path.stat()
    ident=(config['primary'],str(identity.st_dev),str(identity.st_ino))
    with groups.database() as con:
        con.execute('CREATE TABLE IF NOT EXISTS source_baselines(name TEXT PRIMARY KEY REFERENCES groups(primary_name) ON DELETE CASCADE, device TEXT, inode TEXT, observed INTEGER, hashes TEXT, complete INTEGER)')
        con.execute('BEGIN IMMEDIATE')
        row=con.execute('SELECT observed,hashes,complete FROM source_baselines WHERE name=? AND device=? AND inode=?',ident).fetchone()
        if row is None:
            observed=int(time.time())
            con.execute('INSERT OR REPLACE INTO source_baselines VALUES(?,?,?,?,?,?)',(*ident,observed,json.dumps(current),complete))
            baseline,was_complete=current,complete
        else:
            observed,encoded,was_complete=row
            baseline=json.loads(encoded)
    changes=[]
    with files.directory_fd(path) as root:
        for file in sorted(current.keys()|baseline.keys()):
            if file not in current:
                status='삭제' if missing_source(root,file) else '비교 제외' if not truncated else None
            elif file not in baseline:
                status='추가' if was_complete else None
            else:
                status='수정' if current[file]!=baseline[file] else None
            if status:
                changes.append({'path':file,'status':status})
    return {'versioned':False,'baselineAt':observed,'files':sorted(current),'changes':changes,
            'partial':not (complete and was_complete),'text':'Git 미사용 · 기준 이후 변경 '+str(len(changes))+'개'+
            ''.join('\n'+change['status']+' '+change['path'] for change in changes)}


def workspace_action(method,parts,body,config,path):
    action=parts[-1]
    members={m["name"]:m for m in config["members"]}
    folders={m["folder"] for m in members.values() if m["folder"]}
    if len(parts) == 2 and ((method,action) == ("GET","readme") or
                            ((method,action) == ("POST","chapter") and set(body) == {"path"})):
        member = members.get(parts[0])
        if not member:
            raise ValueError("등록된 저장소를 선택하세요.")
        repository = path/member["folder"]
        if action == "chapter":
            return files.project_chapter(repository, body["path"], permit_part=allowed, check_content=text_check)
        return files.project_readme(repository, permit_part=allowed, check_content=text_check)
    if method=="GET" and parts==["files"]:
        # The root and every checkout get a turn, even if the first repo contains thousands of files.
        scopes=[(path,"",folders)]+[(path/folder,folder+"/",()) for folder in sorted(folders)]
        def entries(folder,prefix,excluded):
            for item in visible_names(folder,excluded): yield prefix+item
        with contextlib.ExitStack() as held:
            streams=[held.enter_context(contextlib.closing(entries(*scope))) for scope in scopes]
            paths=[]
            for batch in itertools.zip_longest(*streams):
                paths.extend(p for p in batch if p is not None)
                if len(paths)>=2000: break
        return paths[:2000]
    if len(parts)==1 and method=="POST" and action in ("read","save"):
        value=body.get("path")
        if not isinstance(value,str): raise ValueError("파일 경로를 확인하세요.")
        head,sep,rest=value.partition("/")
        base=path/head if sep and head in folders else path
        rel=rest if base!=path else value
        # On case-insensitive volumes alternate spellings traverse the normal nested-repo deny rule.
        identity=os.stat(base,follow_symlinks=False)
        scope=(str(base)+"\0"+str(identity.st_dev)+"/"+str(identity.st_ino)+"\0"+value+"\0").encode()
        with edit_lock(path,action=="save"):
            return files.source_file(base,action,dict(body,path=rel),permit_part=allowed,permit_directory=regular_dir,
                                     check_content=text_check,scope=scope)
    if method=="GET" and action=="insights" and config.get("mode")=="local" and parts in (["insights"],[config["primary"],"insights"]):
        return local_insights(path,config['primary'])
    if (method,action) in (("GET","git"),("GET","diff"),("GET","history"),("POST","commit")):
        member=members.get(parts[0] if len(parts)==2 else config["primary"])
        if not member: raise ValueError("이 그룹의 Git 저장소를 선택하세요.")
        member_path=path/member["folder"]
        with edit_lock(path,action=="commit"),files.directory_fd(member_path) as fd:
            if config.get("mode")=="local":
                try:
                    marker=os.stat(".git",dir_fd=fd,follow_symlinks=False)
                except FileNotFoundError:
                    if action=="git":
                        return unversioned(member_path,config)
                    if action=="history":
                        return []
                    if action=="diff":
                        return {"text":"","versioned":False}
                    raise ValueError("Git 저장소가 없는 원본 폴더에서는 커밋할 수 없습니다.") from None
                if not stat.S_ISDIR(marker.st_mode):
                    if not stat.S_ISREG(marker.st_mode) or not linked_git(member_path,fd):
                        raise ValueError("연결된 Git 작업 트리의 원본 개발 경로를 확인하세요.")
                    if action=="commit":
                        raise ValueError("연결된 작업 트리의 커밋은 로컬 Git에서 진행하세요.")
                    result=checkout_git(member_path,fd,action,body,local=True)
                    if action=="git":
                        result['canCommit']=False
                    return result
            return checkout_git(member_path,fd,action,body,local=config.get("mode")=="local")
    raise ValueError("그룹 작업 공간 요청을 확인하세요.")
