"""Non-secret, per-machine configuration for Gongbang. Files are data, never shell scripts."""
import os
import json
from pathlib import Path
import re
import stat


PATH_KEYS = {
    "GONGBANG_DATA", "GONGBANG_PROJECT_ROOT", "GONGBANG_TAILSCALE_BIN", "GONGBANG_GOG_BIN",
    "GONGBANG_HERDR_BIN", "GONGBANG_TTYD_BIN", "GONGBANG_CHROME_BIN", "GONGBANG_PREVIEW_ESBUILD",
}
KEYS = PATH_KEYS | {
    "GONGBANG_ACCESS", "GONGBANG_PORT", "GONGBANG_HTTPS_PORT", "GONGBANG_MINI_SSH",
    "GONGBANG_IMPORT_ROOTS", "GONGBANG_SIGN_IDENTITY", "GONGBANG_TERMINAL_EMAIL", "GONGBANG_PROJECT_ALIASES",
}


def config_path():
    default = Path(__file__).resolve().parents[1]/"config"/".env.local"
    return local_path(os.environ.get("GONGBANG_CONFIG_FILE") or str(default))


def local_path(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or ".." in path.parts or any(ord(c)<32 for c in value):
        raise ValueError("Mac 경로는 절대 경로 또는 ~/로 시작하는 경로를 사용하세요.")
    return path


def mini_alias():
    return validated("GONGBANG_MINI_SSH",os.environ.get("GONGBANG_MINI_SSH",""))


def host_names():
    return {"mac": "Mac", **({"mini": "미니 PC"} if mini_alias() else {})}


def project_root():
    default = Path.home().resolve() / ".gongbang" / "projects"
    path = Path(validated("GONGBANG_PROJECT_ROOT", os.environ.get("GONGBANG_PROJECT_ROOT") or str(default)))
    if path.resolve() != path:
        raise ValueError("프로젝트 루트의 실제 경로를 지정하세요.")
    return path


def validated(key,value):
    if not value:
        return ""
    if len(value)>4096 or not value.isprintable():
        raise ValueError(key+" 값을 확인하세요.")
    if key in PATH_KEYS or key=="GONGBANG_IMPORT_ROOTS":
        values=value.split(os.pathsep) if key=="GONGBANG_IMPORT_ROOTS" else [value]
        paths=[local_path(item) for item in values]
        if key in ("GONGBANG_PROJECT_ROOT","GONGBANG_IMPORT_ROOTS","GONGBANG_DATA"):
            if any(p in (Path.home(), *Path.home().parents) for p in paths):
                raise ValueError(key+"에는 용도별 하위 폴더를 지정하세요.")
        return os.pathsep.join(map(str,paths))
    if key=="GONGBANG_ACCESS" and value not in ("local","tailscale"):
        raise ValueError("GONGBANG_ACCESS는 local 또는 tailscale입니다.")
    if key in ("GONGBANG_PORT","GONGBANG_HTTPS_PORT") and not (re.fullmatch(r"[1-9][0-9]{0,4}",value) and int(value)<=65535):
        raise ValueError(key+"에 유효한 포트 번호를 입력하세요.")
    if key=="GONGBANG_MINI_SSH" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}",value):
        raise ValueError("GONGBANG_MINI_SSH에는 SSH 설정에 등록한 호스트 별칭을 입력하세요.")
    if key=="GONGBANG_TERMINAL_EMAIL" and (len(value)>254 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}",value)):
        raise ValueError("GONGBANG_TERMINAL_EMAIL에 소유자의 메일 주소를 입력하세요.")
    if key=="GONGBANG_PROJECT_ALIASES":
        try: aliases=json.loads(value)
        except ValueError: aliases=None
        if not isinstance(aliases,dict) or any(not isinstance(items,list) or
                not all(isinstance(item,str) and 0<len(item)<=100 and item.isprintable() for item in items)
                for items in aliases.values()):
            raise ValueError("GONGBANG_PROJECT_ALIASES에는 프로젝트별 별칭 목록을 JSON 객체로 입력하세요.")
    return value


def read_profile(path):
    values={}
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        return values
    with os.fdopen(fd,"rb") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode & 0o077 or info.st_size>65536:
            raise ValueError("설정은 현재 사용자의 일반 파일이어야 합니다. 파일 권한을 600으로 설정하세요.")
        lines=stream.read(65537).decode("utf-8").splitlines()
    for number,raw in enumerate(lines,1):
        line=raw.strip()
        if not line or line.startswith("#"):
            continue
        key,equals,value=line.partition("=")
        key=key.strip()
        if not equals or key not in KEYS or key in values:
            raise ValueError(f"설정 파일 {number}번째 줄의 이름 또는 중복 항목을 확인하세요.")
        value=value.strip()
        if value.startswith(('"',"'")):
            if len(value)<2 or value[-1]!=value[0]:
                raise ValueError(f"설정 파일 {number}번째 줄의 따옴표를 확인하세요.")
            value=value[1:-1]
        values[key]=value
    return values


def settings():
    defaults={"GONGBANG_ACCESS":"local","GONGBANG_PORT":"18741","GONGBANG_HTTPS_PORT":"9443"}
    values=read_profile(config_path())
    values.update({k:os.environ[k] for k in KEYS if k in os.environ})
    for k,v in defaults.items():
        if not values.get(k): values[k]=v
    return {k:validated(k,v) for k,v in values.items() if v}


def load():
    values=settings()
    os.environ.update(values)
    return values


def launch_values():
    values={k:os.environ[k] for k in KEYS if os.environ.get(k)}
    values["GONGBANG_CONFIG_FILE"]=str(config_path())
    return values
