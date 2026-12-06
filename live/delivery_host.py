"""Trusted native pull agent. Each managed project has a separate read-only Git key."""
import contextlib
import fcntl
import hashlib
import json
import os
import selectors
from pathlib import Path
import plistlib
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import time


ROOT = Path.home() / ".gongbang" / "delivery-v1"
LABEL = "io.gongbang.delivery"
PG = "gongbang-delivery-postgres-v1"
REDIS_IMAGE = "redis:7.4-alpine"
PULL = "io.gongbang.delivery.pull"
GITHUB_HOST = "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n"


def command(args, *, data=None, env=None, timeout=25, check=True, cwd=None):
    p = subprocess.run([str(a) for a in args], input=data, env=env, cwd=cwd,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if check and p.returncode:
        # Docker/SQL/build diagnostics can include credentials or app output.
        raise ValueError(f"{Path(args[0]).name} 작업이 실패했습니다 (종료 코드 {p.returncode}).")
    return p


def docker(*args, **kw):
    return command(["docker", *args], **kw)


def save(path, content, mode=0o600):
    if isinstance(content, dict):
        content = json.dumps(content).encode()
    elif isinstance(content, str):
        content = content.encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            os.fchmod(out.fileno(), mode)
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink()


def read(path):
    return json.loads(path.read_bytes()) if path.exists() else {}


@contextlib.contextmanager
def lock(path, blocking=True):
    with path.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield


def identifier(spec):
    namespace = spec["repository"].lower()
    if spec.get("environment"):
        namespace += "/" + spec["environment"]
    return hashlib.sha256(namespace.encode()).hexdigest()[:20]


def project(spec):
    return ROOT / "projects" / identifier(spec)


def label(kind, name):
    fmt = '{{index .Labels "' + LABEL + '"}}'
    if kind == "container":
        fmt = '{{index .Config.Labels "' + LABEL + '"}}'
    p = docker(kind, "inspect", "--format", fmt, name, check=False)
    if p.returncode:
        if b"no such" not in p.stderr.lower() and b"not found" not in p.stderr.lower():
            raise ValueError("Docker 리소스를 조회하지 못했습니다.")
        return None
    return p.stdout.decode().strip()


def owned(kind, name, expected):
    actual = label(kind, name)
    if actual is not None and actual != expected:
        raise ValueError("같은 이름을 사용하는 외부 Docker 리소스가 있습니다.")
    return actual is not None


def postgres(spec, directory):
    ident = identifier(spec)
    network, role = "gb-net-" + ident, "gb_" + ident
    volume = PG + "-data"
    if not owned("volume", volume, "postgres-v1"):
        docker("volume", "create", "--label", LABEL + "=postgres-v1", volume)
    if not owned("container", PG, "postgres-v1"):
        secret = ROOT / "postgres-password"
        if not secret.exists():
            save(secret, secrets.token_hex(32))
        docker("run", "-d", "--name", PG, "--label", LABEL + "=postgres-v1",
               "--network", network, "--network-alias", "gongbang-db", "--restart", "unless-stopped", "--memory", "512m",
               "--mount", f"type=volume,src={volume},dst=/var/lib/postgresql/data",
               "--mount", f"type=bind,src={secret},dst=/run/secrets/pg,readonly",
               "-e", "POSTGRES_PASSWORD_FILE=/run/secrets/pg", "postgres:17-alpine", timeout=180)
    docker("start", PG)
    deadline = time.monotonic() + 45
    while docker("exec", PG, "pg_isready", "-h", "127.0.0.1", "-U", "postgres", check=False).returncode:
        if time.monotonic() > deadline:
            raise ValueError("공방 PostgreSQL이 준비되지 않았습니다.")
        time.sleep(.5)
    networks = json.loads(docker("inspect", "--format", "{{json .NetworkSettings.Networks}}", PG).stdout)
    if network not in networks:
        docker("network", "connect", "--alias", "gongbang-db", network, PG)
    password = directory / "db-password"
    if not password.exists():
        save(password, secrets.token_hex(32))
    pw = password.read_text()
    if not re.fullmatch(r"[0-9a-f]{64}", pw):
        raise ValueError("프로젝트 데이터베이스 인증 파일을 확인하세요.")
    # Role, database and password are all host-generated identifiers / hex.
    sql = f"""SELECT 'CREATE ROLE {role} LOGIN PASSWORD ''{pw}''' WHERE NOT EXISTS
      (SELECT 1 FROM pg_roles WHERE rolname='{role}') \\gexec
SELECT 'CREATE DATABASE {role} OWNER {role}' WHERE NOT EXISTS
      (SELECT 1 FROM pg_database WHERE datname='{role}') \\gexec
REVOKE ALL ON DATABASE {role} FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE {role} TO {role};
REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;
"""
    docker("exec", "-i", PG, "psql", "-X", "-q", "-U", "postgres", "-d", "postgres", "-v",
           "ON_ERROR_STOP=1", data=sql.encode())
    save(directory / "database.env", f"DATABASE_URL=postgresql://{role}:{pw}@gongbang-db:5432/{role}\n"
         f"SPRING_DATASOURCE_URL=jdbc:postgresql://gongbang-db:5432/{role}\n"
         f"SPRING_DATASOURCE_USERNAME={role}\nSPRING_DATASOURCE_PASSWORD={pw}\n")


def redis_cache(spec, directory):
    ident = identifier(spec)
    name = "gb-redis-" + ident
    volume = name + "-data"
    existing = owned("container", name, ident)
    has_volume = owned("volume", volume, ident)
    envfile = directory / "cache.env"
    if not envfile.exists():
        if existing or has_volume:
            raise ValueError("기존 Redis의 인증 파일을 복구하세요.")
        url = "redis://default:" + secrets.token_hex(32) + "@gongbang-cache:6379/0"
        save(envfile, f"REDIS_URL={url}\nSPRING_DATA_REDIS_URL={url}\n")
    matches = re.fullmatch(r"REDIS_URL=(redis://default:([0-9a-f]{64})@gongbang-cache:6379/0)\n"
                           r"SPRING_DATA_REDIS_URL=\1\n", envfile.read_text())
    if not matches:
        raise ValueError("프로젝트 Redis 인증 파일을 확인하세요.")
    password = matches[2]
    # Only a SHA-256 verifier is mounted for the container's non-root user.
    # The plaintext application credential stays in cache.env (mode 0600).
    acl = directory / "redis.acl"
    verifier = hashlib.sha256(password.encode()).hexdigest()
    acl_rule = f"user default on #{verifier} ~* &* +@all -@admin\n"
    if not acl.exists() or acl.read_text() != acl_rule:
        save(acl, acl_rule, 0o444)
    if not has_volume:
        docker("volume", "create", "--label", LABEL + "=" + ident, volume)
    if not existing:
        docker("run", "-d", "--name", name, "--label", LABEL + "=" + ident,
               "--network", "gb-net-" + ident, "--network-alias", "gongbang-cache",
               "--restart", "unless-stopped", "--user", "redis", "--cap-drop=ALL",
               "--security-opt=no-new-privileges", "--memory", "192m", "--cpus", "0.5", "--pids-limit", "96",
               "--mount", f"type=volume,src={volume},dst=/data",
               "--mount", f"type=bind,src={acl},dst=/usr/local/etc/gongbang.acl,readonly",
               REDIS_IMAGE, "redis-server", "--aclfile", "/usr/local/etc/gongbang.acl",
               "--appendonly", "yes", "--maxmemory", "96mb", "--maxmemory-policy", "allkeys-lru", timeout=180)
    else:
        docker("start", name)
    deadline = time.monotonic() + 20
    while True:
        reply = docker("exec", "-e", "REDISCLI_AUTH", name, "redis-cli", "--raw", "PING",
                       env=dict(os.environ, REDISCLI_AUTH=password), check=False)
        if reply.returncode == 0 and reply.stdout.strip() == b"PONG":
            return
        if time.monotonic() >= deadline:
            raise ValueError("프로젝트 Redis 인증 및 연결을 확인할 수 없습니다.")
        time.sleep(0.5)


def install_agent(source):
    agent = ROOT / "agent.py"
    if not agent.exists() or agent.read_text() != source:
        save(agent, source, 0o700)
    if sys.platform == "darwin":
        service = Path.home() / "Library/LaunchAgents" / (PULL + ".plist")
        service.parent.mkdir(exist_ok=True, parents=True)
        plist = {"Label": PULL, "ProgramArguments": [sys.executable, "-I", str(agent), "tick"],
                 "RunAtLoad": True, "StartInterval": 45, "EnvironmentVariables": {
                     "HOME": str(Path.home()), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                 }}
        if service.exists() and plistlib.loads(service.read_bytes()).get("ProgramArguments", [])[-2:] != [str(agent), "tick"]:
            raise ValueError("배포 에이전트 이름이 이미 사용 중입니다.")
        if not service.exists():
            save(service, plistlib.dumps(plist))
        domain = f"gui/{os.getuid()}"
        if command(["launchctl", "print", domain + "/" + PULL], check=False).returncode:
            command(["launchctl", "bootstrap", domain, service])
    else:
        if os.geteuid() != 0:
            raise ValueError("미니 PC의 공방 에이전트 설치 계정을 확인하세요.")
        folder = Path("/etc/systemd/system")
        units = {".service": f"[Unit]\nDescription=Gongbang project pull\nAfter=docker.service\n[Service]\nType=oneshot\nExecStart={sys.executable} -I {agent} tick\n",
                 ".timer": "[Unit]\nDescription=Gongbang project pull timer\n[Timer]\nOnBootSec=30\nOnUnitInactiveSec=45\nAccuracySec=5\n[Install]\nWantedBy=timers.target\n"}
        changed = False
        for suffix, body in units.items():
            unit = folder / (PULL + suffix)
            if unit.exists() and not unit.read_text().startswith("# Gongbang managed\n"):
                raise ValueError("배포 에이전트 이름이 이미 사용 중입니다.")
            text = "# Gongbang managed\n" + body
            if not unit.exists() or unit.read_text() != text:
                save(unit, text, 0o644)
                changed = True
        if changed:
            command(["systemctl", "daemon-reload"])
        command(["systemctl", "enable", "--now", PULL + ".timer"])


def prepare(spec, source):
    directory = project(spec)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock(ROOT / "prepare.lock"):
        old = read(directory / "spec.json")
        if old and old != spec:
            raise ValueError("이 저장소의 기존 배포 대상 설정과 일치하지 않습니다.")
        ident = identifier(spec)
        network = "gb-net-" + ident
        if not owned("network", network, ident):
            docker("network", "create", "--internal", "--label", LABEL + "=" + ident, network)
        if spec["resource"] == "postgres":
            postgres(spec, directory)
        if spec.get("cache") == "redis":
            redis_cache(spec, directory)
        key = directory / "deploy-key"
        if not key.exists():
            command(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "gongbang-" + ident, "-f", key])
        # Recover a missing public half without rotating a registered private key.
        public = command(["ssh-keygen", "-y", "-f", key]).stdout.decode().strip()
        save(directory / "known_hosts", GITHUB_HOST)
        install_agent(source)
        save(directory / "spec.json", spec)
    return {"id": ident, "repository": spec["repository"], "target": spec["target"], "resource": spec["resource"],
            "cache": spec.get("cache", "none"), "publicKey": public, "state": "prepared"}


def git(directory, spec, *args, check=True):
    gitdir = directory / "repo.git"
    if not gitdir.exists():
        command(["git", "init", "--bare", "-q", gitdir])
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0",
               GIT_SSH_COMMAND=shlex.join(["ssh", "-F", "/dev/null", "-oBatchMode=yes", "-oIdentitiesOnly=yes",
                   "-oStrictHostKeyChecking=yes", "-oConnectTimeout=8", "-oUserKnownHostsFile=" + str(directory / "known_hosts"),
                   "-i", str(directory / "deploy-key")]))
    return command(["git", "--git-dir", gitdir, "-c", "core.hooksPath=/dev/null", *args], env=env, timeout=120, check=check)


def promotion(directory, spec):
    url = "git@github.com:" + spec["repository"] + ".git"
    ref = "refs/heads/gongbang-delivery" + ("-" + spec["environment"] if spec.get("environment") else "")
    source_ref = "refs/heads/" + spec["branch"]
    listing = git(directory, spec, "ls-remote", "--heads", url, ref, source_ref).stdout.decode()
    refs = {name: sha for sha, name in (line.split() for line in listing.splitlines())}
    commit = refs.get(ref)
    if not commit:
        return None
    head = refs.get(source_ref)
    if not head:
        raise ValueError("선택한 배포 브랜치를 찾을 수 없습니다.")
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("GitHub 배포 참조를 확인하세요.")
    git(directory, spec, "fetch", "--no-tags", "--depth=1", url, commit)
    if int(git(directory, spec, "cat-file", "-s", commit + ":promotion.json").stdout) > 2048:
        raise ValueError("배포 매니페스트 크기를 확인하세요.")
    meta = json.loads(git(directory, spec, "show", commit + ":promotion.json").stdout)
    if (not isinstance(meta, dict) or meta.get("version") != 1 or not isinstance(meta.get("revision"), str) or not re.fullmatch(r"[a-f0-9]{40}", meta["revision"])
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(meta.get("image", "")))
            or not re.fullmatch(r"[1-9][0-9]{0,19}", str(meta.get("run", "")))):
        raise ValueError("배포 매니페스트를 확인하세요.")
    return dict(meta, receipt=commit, branchHead=head)


def verify_branch(directory, spec, meta):
    # Filtered or manual environments may deliberately lag the source tip.
    # Require ancestry, so unrelated or force-rewritten history cannot deploy.
    if meta["branchHead"] == meta["revision"]:
        return
    shallow = git(directory, spec, "rev-parse", "--is-shallow-repository").stdout.strip() == b"true"
    args = ["--unshallow"] if shallow else []
    url = "git@github.com:" + spec["repository"] + ".git"
    git(directory, spec, "fetch", "--no-tags", *args, url, meta["branchHead"])
    result = git(directory, spec, "merge-base", "--is-ancestor", meta["revision"], meta["branchHead"], check=False)
    if result.returncode:
        raise ValueError("승격된 커밋이 이 환경의 배포 브랜치 이력에 없습니다.")


def snapshot(directory, spec, revision, staging):
    url = "git@github.com:" + spec["repository"] + ".git"
    git(directory, spec, "fetch", "--no-tags", "--depth=1", url, revision)
    # Force the build context to the verified commit. Reject links and submodules.
    tree = git(directory, spec, "ls-tree", "-rlz", revision).stdout
    entries = tree.rstrip(b"\0").split(b"\0") if tree else []
    available = 128 * 1024 * 1024
    if len(entries) > 20000:
        raise ValueError("배포 소스 파일 수를 초과했습니다.")
    files = []
    for entry in entries:
        metadata, raw = entry.split(b"\t", 1)
        mode, kind, oid, size = metadata.split()
        name = Path(os.fsdecode(raw))
        if (kind != b"blob" or mode not in (b"100644", b"100755") or name.is_absolute()
                or any(p.lower() in (".", "..", ".git") for p in name.parts)):
            raise ValueError("배포 소스에서 지원하지 않는 파일 형식입니다.")
        available -= int(size)
        if available < 0:
            raise ValueError("배포 소스는 128 MiB까지 지원합니다.")
        files.append((name, mode, oid, size))
    # Read raw tracked blobs. git archive would honor export-ignore/export-subst
    # and could silently build different inputs from the tested checkout.
    with subprocess.Popen(["git", "--git-dir", str(directory / "repo.git"), "cat-file", "--batch"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as reader:
        try:
            for name, mode, oid, size in files:
                reader.stdin.write(oid + b"\n")
                reader.stdin.flush()
                if reader.stdout.readline(128).split() != [oid, b"blob", size]:
                    raise ValueError("Git 소스 개체를 확인할 수 없습니다.")
                target = staging / name
                target.parent.mkdir(parents=True, exist_ok=True)
                remaining = int(size)
                with target.open("xb") as output:
                    while remaining:
                        chunk = reader.stdout.read(min(65536, remaining))
                        if not chunk:
                            raise ValueError("Git 소스 개체가 불완전합니다.")
                        output.write(chunk)
                        remaining -= len(chunk)
                if reader.stdout.read(1) != b"\n":
                    raise ValueError("잘못된 Git 개체 응답입니다.")
                target.chmod(0o755 if mode == b"100755" else 0o644)
        finally:
            reader.kill()


def fetch_page(container, path, limit):
    # Curl runs in the managed container. It sees only loopback and receives
    # no session/owner headers. No port needs to be exposed by either host.
    cmd = ["docker", "exec", container, "/usr/bin/curl", "-q", "--noproxy", "*", "--max-time", "4",
           "--max-filesize", str(limit), "--silent", "--write-out", "\n%{http_code}\t%{content_type}",
           "--", "http://127.0.0.1:8080" + path]
    # Bound output even if a project supplies its own curl executable.
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        chunks = bytearray()
        stop = time.monotonic() + 7
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while len(chunks) <= limit + 256:
                    remaining = stop - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise ValueError("배포 응답 시간이 초과되었습니다.")
                    part = os.read(proc.stdout.fileno(), min(65536, limit + 257 - len(chunks)))
                    if not part:
                        break
                    chunks.extend(part)
            if len(chunks) > limit + 256 or proc.wait(timeout=1):
                raise ValueError("배포 서비스가 응답하지 않거나 응답이 너무 큽니다.")
        finally:
            if proc.poll() is None:
                proc.kill()
    body, _, trailer = bytes(chunks).rpartition(b"\n")
    parts = trailer.decode("ascii", errors="replace").split("\t", 1)
    if len(parts) != 2 or not re.fullmatch(r"[1-5]\d\d", parts[0]) or len(body) > limit:
        raise ValueError("배포 응답을 확인할 수 없습니다.")
    mime = parts[1].split(";")[0].strip().lower()
    if not re.fullmatch(r"[a-z0-9+-]+/[a-z0-9.+-]+", mime):
        mime = "application/octet-stream"
    return {"status": int(parts[0]), "contentType": mime, "text": body.decode(errors="replace")}


def healthy(container):
    try:
        return fetch_page(container, "/healthz", 4096)["status"] == 200
    except (ValueError, OSError, subprocess.SubprocessError):
        return False


def remove_container(name, ident):
    if name and owned("container", name, ident):
        docker("container", "rm", "--force", name)


def deploy(spec, directory, meta):
    verify_branch(directory, spec, meta)
    revision = meta["revision"]
    ident = identifier(spec)
    candidate = "gb-app-" + ident + "-" + revision[:12]
    tag = "gongbang-project-" + ident + ":" + revision
    cache = read(directory / "state.json")
    # If the gateway/host died after candidate start, retry reconciling only
    # this project's named candidate; the active deployment remains intact.
    if cache.get("container") == candidate:
        if not owned("container", candidate, ident):
            raise ValueError("배포된 프로젝트 컨테이너를 찾을 수 없습니다.")
        docker("start", candidate)
        if not healthy(candidate):
            raise ValueError("배포된 서비스의 상태 확인에 실패했습니다.")
        return
    remove_container(candidate, ident)
    with tempfile.TemporaryDirectory(prefix="build-", dir=directory) as tmp:
        staging = Path(tmp)
        snapshot(directory, spec, revision, staging)
        docker("build", "--target", "test", str(staging), timeout=1200)
        docker("build", "--target", "runtime", "--label", LABEL + "=" + ident,
               "-t", tag, str(staging), timeout=1200)
    image = docker("image", "inspect", "--format", "{{.Id}}", tag).stdout.decode().strip()
    env = ["--env-file", str(directory / "database.env")] if spec["resource"] == "postgres" else []
    if spec.get("cache") == "redis":
        env.extend(["--env-file", str(directory / "cache.env")])
    try:
        docker("run", "-d", "--name", candidate, "--label", LABEL + "=" + ident,
               "--label", "io.gongbang.revision=" + revision, "--network", "gb-net-" + ident,
               "--cap-drop=ALL", "--security-opt=no-new-privileges", "--memory", "768m", "--cpus", "1",
               "--pids-limit", "240", "--restart", "unless-stopped", *env, image)
        deadline = time.monotonic() + 90
        while not healthy(candidate):
            if time.monotonic() > deadline:
                raise ValueError("새 서비스의 /healthz 확인에 실패해 기존 배포를 유지했습니다.")
            time.sleep(2)
        latest = promotion(directory, spec)
        if not latest or latest["receipt"] != meta["receipt"]:
            raise ValueError("빌드 중 새 배포가 승격되어 기존 서비스를 유지했습니다.")
        if latest["branchHead"] != meta["branchHead"]:
            verify_branch(directory, spec, latest)
        previous = cache.get("container")
        # Publish the healthy candidate before retiring its predecessor. Both
        # are private; readers immediately resolve the new container here.
        save(directory / "state.json", {
            "status": "deployed", "revision": revision, "container": candidate, "previous": previous,
            "ciImage": meta["image"], "hostImage": image, "runId": meta["run"], "updated": int(time.time()),
            "source": "host-rebuild-of-ci-verified-commit",
        })
    except Exception:
        remove_container(candidate, ident)
        raise
    retire = cache.get("previous")
    if retire and retire != candidate:
        remove_container(retire, ident)
    if previous and previous != candidate and owned("container", previous, ident):
        docker("stop", "-t", "8", previous)


def process(directory):
    spec = read(directory / "spec.json")
    if not spec:
        return
    statefile = directory / "state.json"
    meta = None
    try:
        meta = promotion(directory, spec)
        if meta is None:
            if not read(statefile).get("revision"):
                save(statefile, {"status": "waiting"})
            return
        state = read(statefile)
        if state.get("revision") == meta["revision"] and state.get("status") == "deployed":
            return
        if int(state.get("runId", 0)) > int(meta["run"]):
            return
        if state.get("attempted") == meta["revision"] and state.get("retryAfter", 0) > time.time():
            return
        state.update(status="building", attempted=meta["revision"], detail="")
        save(statefile, state)
        deploy(spec, directory, meta)
        after = read(statefile)
        if after.get("status") != "deployed":
            after.update(status="deployed", detail="", retryAfter=0)
            save(statefile, after)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        state = read(statefile)
        message = str(exc) if isinstance(exc, ValueError) else "호스트의 배포 작업을 완료하지 못했습니다."
        state.update(status="failed", detail=message[:300], retryAfter=int(time.time()) + 120)
        if meta:
            state["attempted"] = meta["revision"]
        save(statefile, state)


def tick():
    import concurrent.futures
    def reconcile(directory):
        try:
            with lock(directory / "deploy.lock", blocking=False):
                process(directory)
        except BlockingIOError:
            pass
    directories = list((ROOT / "projects").glob("*/spec.json"))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        list(pool.map(reconcile, (p.parent for p in directories)))


def status(spec):
    directory = project(spec)
    if read(directory / "spec.json") != spec:
        return {"status": "unprepared", "health": "unavailable", "revision": None, "url": None}
    state = read(directory / "state.json")
    name = state.get("container")
    health = "pending"
    if name:
        health = "healthy" if owned("container", name, identifier(spec)) and healthy(name) else "unhealthy"
    env = spec.get("environment")
    endpoint = "/environment-probe" if env else "/probe"
    return dict(state, status=state.get("status", "waiting"), health=health, url=None,
                probePath="/api/operations/" + spec["name"] + endpoint, probeBody={"environment": env} if env else {}, protected=True,
                revision=state.get("revision"), resource=spec["resource"], target=spec["target"],
                **cache_inventory(spec))


def cache_inventory(spec):
    cache = spec.get("cache", "none")
    name = "gb-redis-" + identifier(spec) if cache == "redis" else None
    return {"cache": cache, "cacheContainer": name, "cacheVolume": name + "-data" if name else None}


def request(action, spec, source):
    os.umask(0o077)
    try:
        if action == "prepare":
            return prepare(spec, source)
        if action == "status":
            return status(spec)
        if action == "preview":
            directory = project(spec)
            container = read(directory / "state.json").get("container")
            if read(directory / "spec.json") != spec or not container or not owned("container", container, identifier(spec)):
                raise ValueError("현재 배포된 서비스를 찾을 수 없습니다.")
            return fetch_page(container, "/", 256 * 1024)
        if action == "resources":
            data = []
            for filename in sorted((ROOT / "projects").glob("*/spec.json")):
                item = read(filename)
                state = read(filename.parent / "state.json")
                data.append(dict(name=item["name"], environment=item.get("environment"), repository=item["repository"], type=item["resource"],
                                 database=("gb_" + identifier(item) if item["resource"] == "postgres" else None),
                                 container=state.get("container"), revision=state.get("revision"),
                                 status=state.get("status", "prepared"), **cache_inventory(item)))
            return {"target": spec["target"], "projects": data,
                    "postgres": PG if any(item["database"] for item in data) else None}
        raise ValueError("배포 작업을 확인하세요.")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"error": str(exc)[:300] if isinstance(exc, ValueError) else "호스트의 배포 작업을 완료하지 못했습니다."}


if __name__ == "__main__" and sys.argv[1:] == ["tick"]:
    os.umask(0o077)
    tick()
