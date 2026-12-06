"""Owner-specified development service definitions, scoped to a verified Mac checkout."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
import re
import shlex
import sqlite3

import project_groups as groups
import project_ops as ops
from model_input import checked_model_input
from project_views import preview_url

SCHEMA = "(project TEXT PRIMARY KEY, binding TEXT NOT NULL, services TEXT NOT NULL)"
NAME = re.compile(r"[a-z][a-z0-9-]{0,39}")
RUNNERS = {"npm","npx","pnpm","yarn","node","python","python3","uv","uvicorn","gunicorn",
           "mvn","mvnw","./mvnw","gradle","gradlew","./gradlew","java","next","vite"}
PRIVATE = re.compile(r"(?:password|passwd|api[-_]?key|secret|auth[-_]?token|access[-_]?token|bearer|authorization|signature|credential)", re.I)


def command_argv(command):
    if (not isinstance(command,str) or len(command)>400 or not all(c.isprintable() for c in command)
            or re.search(r"[;&|<>$`\\]",command) or PRIVATE.search(command)):
        raise ValueError("인증 정보와 셸 연산자 없이 개발 서버 시작 명령을 입력하세요.")
    checked_model_input(command)
    try:
        argv = shlex.split(command)
    except ValueError:
        raise ValueError("개발 서버 명령의 따옴표를 확인하세요.") from None
    if argv and (argv[0] not in RUNNERS or len(argv)>48 or any(x in ("-c","-e","--eval","--command") for x in argv[1:])):
        raise ValueError("지원되는 Node, Java 또는 Python 개발 서버 명령을 입력하세요.")
    return argv


def validate(rows, project, members, *, folders=None):
    if not isinstance(rows,list) or len(rows)>8:
        raise ValueError("개발 서버는 최대 8개까지 등록하세요.")
    names, ports, result = set(), set(), []
    for row in rows:
        if (not isinstance(row,dict) or set(row)-{"name","member","command","port","hostPort","url"}
                or not {"name","port","hostPort"} <= row.keys()):
            raise ValueError("개발 서버 구성 항목을 확인하세요.")
        name = row["name"]
        member = row.get("member", "")
        if not isinstance(name,str) or not NAME.fullmatch(name) or name.endswith("-") or name in names:
            raise ValueError("서로 다른 개발 서버 이름을 영문 소문자로 시작하는 1~40자 소문자·숫자·하이픈으로 입력하세요.")
        if not isinstance(member,str):
            raise ValueError("등록된 구성 요소를 선택하세요.")
        # The create wizard identifies members by their real folder. A folder can
        # itself have the same spelling as a different member's generated alias.
        member=(folders or {}).get(member,member) if member else project
        if member not in members:
            raise ValueError("등록된 프로젝트 또는 구성 요소를 선택하세요.")
        port, host = row["port"], row["hostPort"]
        if type(port) is not int or not 1<=port<=65535 or type(host) is not int or not (host==0 or 1024<=host<=65535):
            raise ValueError("컨테이너 포트는 1~65535, Mac 포트는 1024~65535 또는 자동(0)으로 입력하세요.")
        if host and host in ports:
            raise ValueError("Mac 포트가 개발 서버 간에 중복됩니다.")
        command=row.get("command","")
        command_argv(command)
        address=preview_url(row.get("url",""))
        if address:
            from urllib.parse import unquote
            decoded=unquote(address)
            checked_model_input(decoded)
            if PRIVATE.search(decoded) or re.search(r"[?&#](?:token|key|sig)=",decoded,re.I):
                raise ValueError("개발 서버 주소에서 인증 정보를 제거하세요.")
        result.append(dict(name=name,member=member,command=command.strip(),port=port,hostPort=host,url=address))
        names.add(name)
        ports.add(host)
    return result


def fingerprint(parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False).encode()).hexdigest()


def file_id(path):
    s=path.stat()
    return [s.st_dev,s.st_ino,getattr(s,"st_birthtime",None)]


def folder_binding(name, path, *, staged=None):
    return dict(name=name, members={name:path},identity=fingerprint(["folder",str(path),file_id(staged or path)]))


def group_binding(name, path, members):
    roots={m["name"]:path/m["folder"] for m in members}
    entries=sorted((m["name"],m["folder"],m["repository"],file_id(roots[m["name"]])) for m in members)
    return dict(name=name,members=roots,identity=fingerprint(["workspace",str(path),file_id(path),entries]))


def managed_binding(spec, path):
    return dict(name=spec["name"],members={spec["name"]:path},
                identity=fingerprint(["managed",spec["claim"],spec["repository"],str(path)]))


@contextmanager
def workspace(project, *, for_settings=False, editing=False):
    ident=groups.key(project)
    with (groups.role_lock("workspace/"+ident,False), groups.role_lock(ident,False),
          groups.role_lock("dev-services/"+ident,editing)):
        with groups.database() as con:
            member=con.execute("""SELECT group_name FROM members JOIN workspaces ON group_name=primary_name
                                  WHERE member_key=?""",(ident,)).fetchone()
        if member:
            if member[0]!=project:
                raise ValueError("대표 프로젝트의 개발 서버 설정을 사용하세요.")
            config,path=groups.physical_group(project)
            yield group_binding(project,path,config["members"])
            return
        spec=ops.get(project)
        if spec:
            path=ops.workspace(spec,check=not for_settings or spec.get("phase")=="ready")
            yield managed_binding(spec,path)
            return
        path=groups.root()/project
        if path.resolve()!=path or not path.is_dir():
            raise ValueError("등록된 Mac 작업 폴더를 확인하세요.")
        yield folder_binding(project,path)


def read(project, binding):
    with closing(sqlite3.connect(ops.data_dir()/"project-views.sqlite",timeout=6)) as con:
        con.execute("CREATE TABLE IF NOT EXISTS dev_services "+SCHEMA)
        row=con.execute("SELECT services FROM dev_services WHERE project=? AND binding=?",
                        (project,binding["identity"])).fetchone()
    return validate(json.loads(row[0]),project,binding["members"]) if row else []


def publish_folder(tree,destination,services):
    """Publish a prepared local checkout and its owner settings under the creator's lock."""
    if not services:
        tree.rename(destination)
        return
    from project_views import initial_preview
    binding=folder_binding(destination.name,destination,staged=tree)
    identity=file_id(tree)
    published=False
    try:
        with ops.database() as con:
            con.execute("BEGIN IMMEDIATE")
            initial_preview(con,destination.name,"",services=services,binding=binding)
            tree.rename(destination)
            published=True
    except Exception:
        if published and not os.path.lexists(tree) and file_id(destination)==identity:
            destination.rename(tree)
        raise
