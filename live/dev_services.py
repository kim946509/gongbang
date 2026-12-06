"""Owner-started Mac development processes, each built from a filtered snapshot."""
import concurrent.futures
import contextlib
import fcntl
import hashlib
import io
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import tarfile
import tempfile
import threading
import time

import dev_service_config as config
import files
import project_ops
import terminal_sandbox
import workspace_files as source

PREFIX = "io.gongbang.dev."
CID = re.compile(r"[a-f0-9]{64}")
TEXT = set(".js .mjs .cjs .jsx .ts .tsx .json .vue .svelte .css .scss .less .html .svg .java .kt .kts .gradle .groovy .properties .xml .yml .yaml .sql .graphql .gql .md .txt .py .toml .lock .webmanifest .map".split())
ASSETS = {".png":b"\x89PNG\r\n\x1a\n", ".gif":b"GIF8", ".jpg":b"\xff\xd8\xff", ".jpeg":b"\xff\xd8\xff",
          ".webp":b"RIFF", ".ico":b"\0\0\1\0", ".woff":b"wOFF", ".woff2":b"wOF2"}
IMAGES = {"node": "node:22-bookworm-slim", "gradle": "gradle:8-jdk21", "maven": "maven:3.9-eclipse-temurin-21",
          "python": "python:3.12-slim"}
NOTICE = "시작할 때 복사한 소스를 실행합니다. 저장한 변경은 재시작하면 반영됩니다."
DOCKER_ERROR = "로컬 Docker 작업을 완료하지 못했습니다. 엔진, 이미지 또는 포트 사용 상태를 확인하세요."


def docker(*args, data=None, timeout=8, check=True):
    cli = terminal_sandbox._docker()
    try:
        proc = subprocess.run([*cli, *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout, cwd="/", env=terminal_sandbox._env())
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(DOCKER_ERROR) from None
    if proc.returncode:
        if check:
            raise ValueError(DOCKER_ERROR)
        return None
    output = proc.stdout
    if args[0] == "logs":
        output += proc.stderr
    return output.decode(errors="replace").strip()


ASSIGNMENT = re.compile(r"""(?im)^\s*["']?[.\w-]*(?:password|passwd|private[-_.]?key|secret|api[-_.]?key|access[-_.]?token|auth[-_.]?token)["']?\s*[:=]\s*([^\n]+)""")
AUTH_URL = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^/\s@]+:[^/\s@]+@")


def source_text(value):
    files.terminal_text(value)
    source.text_check(value)
    for match in ASSIGNMENT.finditer(value):
        raw=match[1].strip().strip(", \"'")
        if raw and not re.fullmatch(r"\$\{[A-Za-z_][A-Za-z_0-9]*(?::)?\}",raw):
            raise ValueError("인증 설정 파일은 개발 서버에 복사하지 않습니다.")
    if AUTH_URL.search(value):
        raise ValueError("인증 주소가 포함된 파일은 개발 서버에 복사하지 않습니다.")


def snapshot(root):
    buffer = io.BytesIO()
    manifests = {}
    count = total = walked = 0
    with files.directory_fd(root) as base, tarfile.open(fileobj=buffer, mode="w") as archive:
        for parent, dirs, names, fd in os.fwalk(".", dir_fd=base, follow_symlinks=False):
            walked += len(names) + len(dirs)
            if walked > 90000:
                raise ValueError("개발 서버 소스 목록이 너무 큽니다.")
            if parent != "." and not source.regular_dir(fd):
                dirs.clear()
                continue
            dirs[:] = sorted(d for d in dirs if source.allowed(d))
            for name in sorted(names):
                path = Path(parent) / name
                suffix = path.suffix.casefold()
                asset = (suffix in ASSETS and any(d.casefold() in {"public","assets","static"} for d in path.parent.parts)
                         and source.allowed(path.stem+".asset"))
                if not asset and (not source.allowed(name) or suffix not in TEXT):
                    continue
                rel = path.as_posix()
                if len(rel) > 512:
                    continue
                try:
                    file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                except OSError:
                    continue
                with os.fdopen(file, "rb", closefd=True) as stream:
                    st = os.fstat(file)
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 5 * 1024**2:
                        continue
                    data = stream.read(st.st_size + 1)
                    if len(data) != st.st_size or os.fstat(file).st_nlink != 1:
                        continue
                    if asset:
                        if not data.startswith(ASSETS[suffix]) or (suffix==".webp" and data[8:12]!=b"WEBP"):
                            continue
                    else:
                        try:
                            text = data.decode()
                            if "\0" in text:
                                continue
                            source_text(text)
                        except (UnicodeError, ValueError):
                            continue
                total += len(data)
                count += 1
                if total > 56 * 1024**2 or count > 10000:
                    raise ValueError("개발 서버의 소스 사본 제한(56MiB, 파일 10,000개)을 넘었습니다.")
                entry = tarfile.TarInfo(rel)
                entry.size, entry.mode = len(data), 0o644
                archive.addfile(entry, io.BytesIO(data))
                if parent == ".":
                    manifests[name] = text if name == "package.json" else True
    return buffer.getvalue(), manifests


def recipe(row, manifest):
    argv = config.command_argv(row["command"])
    exe = argv[0] if argv else ""
    if exe in {"mvn", "./mvnw", "mvnw"} or (not exe and "pom.xml" in manifest):
        return "maven", "none", ["mvn", *(argv[1:] or ["-B", "spring-boot:run"])]
    if exe in {"gradle", "./gradlew", "gradlew"} or (not exe and any(f in manifest for f in ("build.gradle", "build.gradle.kts"))):
        return "gradle", "none", ["gradle", "--no-daemon", *(argv[1:] or ["bootRun"])]
    if exe == "java":
        return "maven", "none", argv
    if exe in {"python", "python3", "uvicorn", "gunicorn", "uv"} or (not exe and "requirements.txt" in manifest):
        if not argv:
            raise ValueError("Python 프로젝트는 시작 명령을 지정하세요.")
        install = "pip" if "requirements.txt" in manifest else "none"
        return "python", install, argv
    if "package.json" not in manifest:
        raise ValueError("지원되는 package.json, Gradle 또는 Maven 빌드 설정을 찾을 수 없습니다.")
    try:
        pkg = json.loads(manifest["package.json"])
        scripts = pkg.get("scripts", {})
        if not isinstance(scripts,dict):
            raise ValueError
    except (ValueError, AttributeError):
        raise ValueError("package.json의 scripts를 확인하세요.") from None
    manager = ("pnpm" if exe == "pnpm" or (not exe and "pnpm-lock.yaml" in manifest)
               else "yarn" if exe == "yarn" or (not exe and "yarn.lock" in manifest) else "npm")
    if not argv:
        script = next((s for s in ("dev", "start", "serve") if s in scripts), "")
        if not script:
            raise ValueError("package.json에 dev 또는 start 스크립트를 추가하거나 명령을 지정하세요.")
        argv = [manager, "run", script]
        if re.search(r"(?:^|\s)vite(?:\s|$)", str(scripts[script])):
            argv += (["--"] if manager == "npm" else []) + ["--host", "0.0.0.0", "--port",str(row["port"])]
    return "node", "ci" if manager == "npm" and "package-lock.json" in manifest else manager, argv


BOOT = """set -eu
i=0
while [ ! -f /tmp/.gongbang-source-ready ]; do i=$((i+1)); [ "$i" -lt 150 ] || exit 1; sleep 1; done
mkdir -p "$HOME" /tmp/bin
export PATH="/workspace/node_modules/.bin:/tmp/bin:$HOME/.local/bin:$PATH"
case "$1" in
  ci) npm ci --no-audit --no-fund ;;
  npm) npm install --no-audit --no-fund ;;
  pnpm|yarn) corepack enable --install-directory /tmp/bin; "$1" install ;;
  pip) pip install --user --disable-pip-version-check -r requirements.txt ;;
esac
shift
exec "$@"
"""


def folder(project):
    return project_ops.data_dir() / "dev-processes" / hashlib.sha256(project.encode()).hexdigest()


@contextlib.contextmanager
def lock(directory, name):
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (directory / (name + ".lock")).open("a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def records(directory):
    found={}
    for path in directory.glob("*.json"):
        try:
            found[path.stem]=json.loads(path.read_text())
        except FileNotFoundError:
            # Another service can stop while an independent status request is listing receipts.
            continue
    return found


def put(directory, name, data):
    with tempfile.NamedTemporaryFile("w", dir=directory, delete=False) as f:
        try:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, directory / (name + ".json"))
        finally:
            Path(f.name).unlink(missing_ok=True)


def network_claim(directory, identity):
    file = directory / "network-owner"
    if not file.exists():
        with file.open("x") as out:
            out.write(secrets.token_hex(20))
    return hashlib.sha256((file.read_text()+identity).encode()).hexdigest()


def network(directory, identity):
    claim = network_claim(directory,identity)
    name = "gb-dev-" + claim[:24]
    args = ["network", "inspect", "--format", '{{.Id}} {{index .Labels "' + PREFIX + 'network"}}', name]
    info = docker(*args, check=False)
    if info is None:
        docker("network", "create", "--driver", "bridge", "--label", PREFIX+"network="+claim, name)
        info = docker(*args)
    fields = info.split()
    if len(fields) != 2 or not CID.fullmatch(fields[0]) or fields[1] != claim:
        raise ValueError("전용 개발 네트워크의 소유권을 확인할 수 없습니다.")
    return fields[0]


def cleanup_network(directory, identity):
    with lock(directory,"_network"):
        if not (directory/"network-owner").exists():
            return
        if any(r["identity"]==identity and r["phase"] not in {"external","failed"} for r in records(directory).values()):
            return
        claim=network_claim(directory,identity)
        name="gb-dev-"+claim[:24]
        result=docker("network","inspect","--format",'{{.Id}} {{index .Labels "'+PREFIX+'network"}} {{len .Containers}}',name,check=False)
        fields=(result or "").split()
        if len(fields)==3 and CID.fullmatch(fields[0]) and fields[1:]==[claim,"0"]:
            docker("network","rm",fields[0],check=False)


FMT = '{"Id":{{json .Id}},"Labels":{{json .Config.Labels}},"State":{{json .State.Status}},"Ports":{{json .NetworkSettings.Ports}}}'


def owned(rec):
    info = docker("inspect", "--type", "container", "--format", FMT, rec.get("cid") or rec["container"], timeout=3, check=False)
    if info is None:
        # An unavailable daemon must not be confused with a missing container.
        docker("info", "--format", "{{.ServerVersion}}", timeout=3)
        return None
    item = json.loads(info)
    labels = item.get("Labels") or {}
    if (not CID.fullmatch(item.get("Id","")) or rec.get("cid",item["Id"]) != item["Id"]
            or labels.get(PREFIX+"instance") != rec["claim"] or labels.get(PREFIX+"scope") != rec["identity"]):
        raise ValueError("컨테이너 소유권을 확인할 수 없습니다.")
    return item


def remove_owned(rec):
    item = owned(rec)
    if item:
        docker("rm", "-fv", item["Id"])


def container_args(rec, net, kind, install, argv):
    row = rec["row"]
    port = str(row["port"])
    return ["create", "--pull", "never", "--name", rec["container"], "--label", PREFIX+"instance="+rec["claim"],
            "--label", PREFIX+"scope="+rec["identity"], "--network", net, "--network-alias", row["name"],
            "-p", "127.0.0.1:"+str(row["hostPort"] or "")+":"+port+"/tcp", "--read-only", "--user", "1000:1000",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "192", "--cpus", "1",
            "--memory", "1280m", "--memory-swap", "1280m", "--log-driver", "local", "--log-opt", "max-size=256k",
            "--log-opt", "max-file=1", "--tmpfs", "/workspace:rw,exec,nosuid,nodev,size=768m,uid=1000,gid=1000,mode=0700",
            "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=512m,mode=1777","--workdir", "/workspace","--init",
            "-e","HOME=/tmp/home","-e","GRADLE_USER_HOME=/tmp/home/.gradle","-e","MAVEN_OPTS=-Duser.home=/tmp/home",
            "-e","JAVA_TOOL_OPTIONS=-Duser.home=/tmp/home","-e","HOST=0.0.0.0","-e","HOSTNAME=0.0.0.0",
            "-e","PORT="+port,"-e","SERVER_PORT="+port,"-e","SERVER_ADDRESS=0.0.0.0",
            "--entrypoint","/bin/sh",IMAGES[kind],"-c",BOOT,"gongbang",install,*argv]


def launch(project, name, claim):
    directory = folder(project)
    def current():
        rec = records(directory).get(name)
        return rec if rec and rec["claim"] == claim else None
    try:
        with config.workspace(project) as binding:
            rec = current()
            if not rec:
                return
            if rec["identity"] != binding["identity"] or rec["row"] not in config.read(project,binding):
                raise ValueError("시작 전 프로젝트 또는 서비스 설정이 변경되었습니다.")
            archive, manifest = snapshot(binding["members"][rec["row"]["member"]])
            kind, install, argv = recipe(rec["row"], manifest)
        if docker("image","inspect","--format","{{.Id}}", IMAGES[kind],check=False) is None:
            docker("pull", IMAGES[kind], timeout=240)
        with config.workspace(project) as binding, lock(directory, name):
            rec = current()
            if not rec:
                return
            if rec["identity"] != binding["identity"] or rec["row"] not in config.read(project,binding):
                raise ValueError("시작 전 프로젝트 또는 서비스 설정이 변경되었습니다.")
            with lock(directory,"_network"):
                net = network(directory, binding["identity"])
                rec["attempted"] = True
                put(directory,name,rec)
                cid = docker(*container_args(rec, net, kind, install, argv))
                if not CID.fullmatch(cid):
                    raise ValueError(DOCKER_ERROR)
                rec["cid"] = cid
                put(directory,name,rec)
                item=owned(rec)
                if not item:
                    raise ValueError(DOCKER_ERROR)
                docker("start",cid, timeout=20)
            docker("exec","-i",cid,"tar","-xf","-","-C","/workspace",data=archive,timeout=60)
            docker("exec",cid,"touch","/tmp/.gongbang-source-ready")
            rec["phase"]="launched"
            put(directory,name,rec)
    except Exception as exc:
        with lock(directory,name):
            rec=current()
            if rec:
                rec.update(phase="failed",message=str(exc) if isinstance(exc,ValueError) and not isinstance(exc,json.JSONDecodeError)
                           else "개발 서버 시작에 실패했습니다.")
                if rec.get("attempted"):
                    try:
                        remove_owned(rec)
                        rec.pop("cid",None)
                        rec["attempted"] = False
                    except ValueError:
                        pass
                put(directory,name,rec)
                with contextlib.suppress(ValueError):
                    cleanup_network(directory,rec["identity"])


def clean_logs(logs):
    lines=[]
    private_block=False
    for line in logs[-16384:].splitlines()[-45:]:
        line=re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]", "", line)
        if "PRIVATE KEY-----" in line and "BEGIN " in line:
            private_block=True
        if private_block:
            private_block=not ("PRIVATE KEY-----" in line and "END " in line)
            continue
        try:
            source_text(line)
            if re.fullmatch(r"[A-Za-z0-9+/=]{32,}",line.strip()):
                raise ValueError
            if re.search(r"(?i)(authorization|set-cookie|password|passwd|secret|access[_-]?token|api[_-]?key)\s*[:=]",line):
                raise ValueError
        except ValueError:
            line="[인증 정보가 포함될 수 있는 로그를 가렸습니다.]"
        lines.append(line)
    return "\n".join(lines)[-6000:]


def listening(port):
    connection=http.client.HTTPConnection("127.0.0.1",port,timeout=.5)
    try:
        connection.request("HEAD","/",headers={"Connection":"close"})
        with connection.getresponse() as response:
            return 200 <= response.status < 500
    except (OSError,http.client.HTTPException):
        return False
    finally:
        connection.close()


def local_process(root, port, *, expected=None):
    """Identify an owner's native runtime by listening socket + exact registered cwd. Never probe it."""
    if not port or not Path("/usr/sbin/lsof").is_file():
        return None
    def fields(*args):
        try:
            proc=subprocess.run(["/usr/sbin/lsof","-nP","-a","-u",str(os.getuid()),*args],cwd="/",
                                capture_output=True,text=True,timeout=1,env={"PATH":"/usr/bin:/bin"})
        except (OSError,subprocess.TimeoutExpired):
            return []
        return proc.stdout.splitlines() if proc.returncode==0 else []
    spec=["-p",str(expected)] if expected else []
    lines=fields(*spec,"-iTCP:"+str(port),"-sTCP:LISTEN","-Fpcn")
    pids=[line[1:] for line in lines if re.fullmatch(r"p[0-9]+",line)]
    commands=[line[1:].lower() for line in lines if line.startswith("c")]
    if len(pids)!=1 or len(commands)!=1 or not re.fullmatch(r"(?:node|java|python(?:3(?:\.[0-9]+)?)?|uvicorn|gunicorn)",commands[0]):
        return None
    if {x for x in lines if x.startswith("n")}!={"n127.0.0.1:"+str(port)}:
        return None
    pid=int(pids[0])
    if (expected is None or expected==pid) and "n"+str(root) in fields("-p",str(pid),"-d","cwd","-Fn"):
        return pid
    return None


def describe(row, rec, identity):
    config_row=row
    row=row or rec["row"]
    out=dict(name=row["name"],member=row["member"],state="stopped",owned=False,running=False,ready=False,
             url=row.get("url",""),localUrl="",scope="external" if row.get("url") else "local-loopback",
             logs="",stale=False,message=NOTICE)
    if not rec:
        return out
    out.update(owned=True,stale=not config_row or row!=rec["row"] or rec["identity"]!=identity)
    if out["stale"]:
        out.update(url="",message="설정 또는 원본이 변경되었습니다. 이전 실행을 중지하세요.")
        if rec["identity"]!=identity:
            out["state"]="unavailable"
            return out
    if rec["phase"]=="external":
        found=not out["stale"] and local_process(rec["root"],row["hostPort"],expected=rec["pid"])
        out.update(owned=False)
        if found:
            url=f"http://127.0.0.1:{row['hostPort']}"
            out.update(state="external",ready=listening(row["hostPort"]),running=True,url=row.get("url") or url,localUrl=url,
                       message="이 저장소에서 이미 실행 중인 로컬 개발 서버입니다. 시작한 앱에서 중지할 수 있습니다.")
        return out
    if rec["phase"]=="failed":
        out.update(state="failed",message=rec["message"])
        return out
    if not rec.get("cid") and rec["phase"]=="starting":
        if time.time()-rec["created"]>310:
            out.update(state="failed",message="이전 시작 작업이 종료되었습니다. 다시 실행하세요.")
        else:
            out.update(state="starting",message="소스 사본과 실행 이미지를 준비하고 있습니다.")
        return out
    try:
        item=owned(rec)
        if not item:
            out.update(state="failed",message="이전 컨테이너가 종료되었습니다. 다시 실행하세요.")
            return out
        out["logs"]=clean_logs(docker("logs","--tail","45",item["Id"],timeout=2,check=False) or "")
        if item["State"]!="running":
            out.update(state="failed" if rec["phase"]=="launched" else "starting",message="개발 서버 실행 로그를 확인하세요.")
            return out
        out.update(running=True,state="starting")
        old=rec["row"]
        ports=(item.get("Ports") or {}).get(str(old["port"])+"/tcp") or []
        if (len(ports)==1 and ports[0].get("HostIp")=="127.0.0.1" and str(ports[0].get("HostPort","")).isdigit()
                and 1<=int(ports[0]["HostPort"])<=65535 and old["hostPort"] in (0,int(ports[0]["HostPort"]))):
            port=int(ports[0]["HostPort"])
            ready=listening(port)
            out.update(ready=ready,state="ready" if ready else "starting",localUrl=f"http://127.0.0.1:{port}")
            if not out["stale"]:
                out["url"]=out["url"] or out["localUrl"]
    except (ValueError,OSError):
        out.update(state="unavailable",message="로컬 Docker 실행 상태 또는 컨테이너 소유권을 확인하세요.")
    return out


def schedule(project,name,claim):
    threading.Thread(target=launch,args=(project,name,claim),daemon=True).start()


def request(method, parts, body):
    if parts[:2]!=["api","dev-services"]:
        return None
    if len(parts)!=4 or parts[2] not in {"mac","group"} or method not in {"GET","POST"}:
        raise ValueError("Mac 프로젝트의 개발 서버 경로를 확인하세요.")
    project=parts[3]
    with config.workspace(project) as binding:
        rows={r["name"]:r for r in config.read(project,binding)}
        directory=folder(project)
        identity=binding["identity"]
        if method=="POST":
            if not isinstance(body,dict) or set(body)!={"action","name"} or not isinstance(body["name"],str) or not config.NAME.fullmatch(body["name"]):
                raise ValueError("개발 서버 이름과 작업을 확인하세요.")
            name,action=body["name"],body["action"]
            if action not in ("start","restart","stop"):
                raise ValueError("개발 서버 작업을 확인하세요.")
            with lock(directory,name):
                rec=records(directory).get(name)
                row=rows.get(name)
                if action=="stop":
                    if not rec and not row:
                        raise ValueError("등록된 개발 서버를 선택하세요.")
                    if rec:
                        if rec["phase"]!="external" and rec.get("attempted"):
                            remove_owned(rec)
                        (directory/(name+".json")).unlink()
                        if rec["phase"]!="external":
                            cleanup_network(directory,rec["identity"])
                else:
                    if not row:
                        raise ValueError("등록된 개발 서버를 선택하세요.")
                    if rec and rec["phase"]=="external" and (identity!=rec["identity"] or row!=rec["row"]):
                        rec=None
                    if rec and (identity!=rec["identity"] or row!=rec["row"]):
                        raise ValueError("이전 실행을 먼저 중지하세요.")
                    root=binding["members"][row["member"]]
                    if (not rec or rec["phase"]=="external") and (pid:=local_process(root,row["hostPort"])):
                        rec=dict(claim="",identity=identity,row=row,phase="external",root=str(root),pid=pid)
                        put(directory,name,rec)
                    status=describe(row,rec,identity)
                    if status["state"]!="external" and (action=="restart" or status["state"] not in {"ready","starting"}):
                        if rec and rec["phase"]!="external" and rec.get("attempted"):
                            remove_owned(rec)
                        claim=secrets.token_hex(20)
                        rec=dict(claim=claim,identity=identity,row=row,container="gb-dev-"+claim[:24], phase="starting",created=time.time())
                        put(directory,name,rec)
                        schedule(project,name,claim)
        saved={n:r for n,r in records(directory).items() if r["phase"]!="external"
               or (rows.get(n)==r["row"] and r["identity"]==identity)}
    names=sorted(rows.keys() | saved.keys())
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        return {"services":list(pool.map(lambda n:describe(rows.get(n),saved.get(n),identity),names))}
