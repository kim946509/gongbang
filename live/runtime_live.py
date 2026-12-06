"""Managed runtime API. The gateway sends this same module to the selected host."""
import datetime
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import unquote


SLUG = re.compile(r"[\w-][\w.-]{0,63}")
IMAGES = {"python": "python:3.12-alpine", "node": "node:22-alpine"}
LABEL = "io.gongbang.runtime"
LIMIT = 16 * 1024 * 1024
IGNORE = {"node_modules", "__pycache__", "venv"}


def host_project_root():
    home = Path.home().resolve()
    path = Path(os.environ.get("GONGBANG_PROJECT_ROOT") or home / ".gongbang" / "projects").expanduser()
    if not path.is_absolute() or path.resolve() != path or path in (home, *home.parents):
        raise ValueError("프로젝트 루트의 실제 하위 폴더를 지정하세요.")
    return path


def origin_binding(path):
    config = Path(path) / ".git"
    if not config.exists() or config.is_symlink():
        return None
    try:
        result = subprocess.run(["git", "-C", str(path), "remote", "get-url", "--all", "origin"],
                                capture_output=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return None
    urls = result.stdout.splitlines()
    if result.returncode or len(urls) != 1 or not urls[0]:
        return None
    return hashlib.sha256(urls[0]).hexdigest()


def runtime_request(method, parts, body, run):
    if parts[:2] != ["api", "runtime"]:
        return None
    if len(parts) != 4 or parts[2] not in ("mac", "mini"):
        raise ValueError("런타임 경로를 확인하세요.")
    host, project = parts[2], unquote(parts[3], errors="strict")
    if not SLUG.fullmatch(project):
        raise ValueError("프로젝트 이름을 확인하세요.")
    if host == "mac":
        import project_groups
        if project_groups.member_directory(project) is not None:
            raise ValueError("연결된 개발 폴더의 서버는 등록된 프로젝트 운영 설정의 로컬 실행 기능을 사용하세요.")
    if method == "GET":
        action = "status"
    elif method == "POST" and isinstance(body, dict) and set(body) == {"action"}:
        action = body["action"]
        if action not in ("deploy", "stop", "test", "probe"):
            raise ValueError("런타임 작업을 확인하세요.")
    else:
        raise ValueError("런타임 요청 형식을 확인하세요.")
    result = json.loads(run(host, ["python3", "-I", "-c", Path(__file__).read_text(),
                                   host, project, action], timeout=240))
    if "error" in result:
        raise ValueError(result["error"])
    return result


def docker(*args, data=None, timeout=12, check=True):
    proc = subprocess.run(["docker", *args], input=data, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=timeout)
    output = proc.stdout.decode(errors="replace").strip()
    if check and proc.returncode:
        raise ValueError(output[-2000:] or "Docker 명령을 완료하지 못했습니다.")
    return proc.returncode, output


def snapshot(project, skip_dirs=()):
    """Archive regular, single-link files via directory FDs. Never follow project links."""
    buf = io.BytesIO()
    paths = set()
    size = entries = 0
    root = os.open(project, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with tarfile.open(fileobj=buf, mode="w") as archive:
            for base, dirs, files, directory in os.fwalk(".", dir_fd=root):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in IGNORE and d not in skip_dirs)
                entries += len(dirs) + len(files)
                if entries > 4000 or len(Path(base).parts) > 32:
                    raise ValueError("프로젝트의 파일 수 또는 폴더 깊이 제한을 초과했습니다.")
                if base != ".":
                    entry = tarfile.TarInfo(Path(base).as_posix())
                    entry.type = tarfile.DIRTYPE
                    entry.mode = 0o755
                    archive.addfile(entry)
                for name in sorted(files):
                    if name.startswith("."):
                        continue
                    before = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                        continue
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                    with os.fdopen(fd, "rb") as source:
                        current = os.fstat(fd)
                        if not stat.S_ISREG(current.st_mode) or current.st_nlink != 1 or not os.path.samestat(before, current):
                            raise ValueError("스냅샷을 만드는 동안 파일이 변경되었습니다.")
                        size += current.st_size
                        if size > LIMIT:
                            raise ValueError("실행 소스는 16 MiB까지 지원합니다.")
                        path = (Path(base) / name).as_posix()
                        entry = tarfile.TarInfo(path)
                        entry.size = current.st_size
                        entry.mode = 0o555 if current.st_mode & 0o111 else 0o444
                        archive.addfile(entry, source)
                        paths.add(path)
    finally:
        os.close(root)
    return buf.getvalue(), paths


def recipe(paths, test, archive):
    scripts = {}
    if "package.json" in paths:
        # Select commands from the exact manifest that will reach the container.
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            with files.extractfile("package.json") as manifest:
                try:
                    package = json.load(manifest)
                except (UnicodeError, ValueError) as exc:
                    raise ValueError("package.json 내용을 확인하세요.") from exc
        if not isinstance(package, dict) or not isinstance(package.get("scripts", {}), dict):
            raise ValueError("package.json의 scripts를 확인하세요.")
        scripts = package.get("scripts", {})
    if test:
        if scripts.get("test"):
            return "node", ["npm", "--offline", "test"]
        if any(re.search(r"\.test\.(js|mjs|cjs)$", p) for p in paths):
            return "node", ["node", "--test"]
        if any(re.fullmatch(r"(?:.*/)?test[^/]*\.py", p) for p in paths):
            script = """
import os, sys, unittest
suite = unittest.TestLoader().discover(".")
if os.path.isdir("tests") and not os.path.isfile("tests/__init__.py"):
    suite.addTests(unittest.TestLoader().discover("tests"))
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.testsRun and result.wasSuccessful() else 1)
"""
            return "python", ["python", "-B", "-c", script]
        raise ValueError("npm test, *.test.js 또는 Python unittest 테스트 파일을 추가하세요.")
    if "server.js" in paths:
        return "node", ["node", "server.js"]
    if scripts.get("start"):
        return "node", ["npm", "--offline", "start"]
    if "app.py" in paths:
        return "python", ["python", "-Bu", "app.py"]
    if "index.html" in paths:
        return "python", ["python", "-Bu", "-m", "http.server", "8000", "--bind", "0.0.0.0"]
    raise ValueError("server.js, package.json의 start, app.py 또는 index.html이 필요합니다.")


# Fetch inside the sandbox. The gateway returns the body only as bounded text.
HTTP_PROBES = {
    "node": ["node", "-e", """
const timer = setTimeout(() => process.exit(1), 2500);
require('node:http').get('http://127.0.0.1:8000/', res => {
  const chunks = [];
  let size = 0;
  function finish() {
    clearTimeout(timer);
    res.destroy();
    console.log(JSON.stringify({status: res.statusCode, text: Buffer.concat(chunks).toString('utf8')}));
  }
  res.on('data', chunk => {
    chunks.push(chunk.subarray(0, 8192 - size));
    size += chunks[chunks.length - 1].length;
    if (size === 8192) finish();
  });
  res.on('end', () => { if (size < 8192) finish(); });
}).on('error', () => process.exit(1));
"""],
    "python": ["python", "-I", "-c", """
import http.client, json
conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=2)
conn.request("GET", "/")
res = conn.getresponse()
print(json.dumps({"status": res.status, "text": res.read(8192).decode(errors="replace")}))
"""],
}


def image_id(kind):
    tag = IMAGES[kind]
    args = ["image", "inspect", "--format", "{{json .}}", tag]
    code, out = docker(*args, check=False)
    if code:
        docker("pull", tag, timeout=75)
        _, out = docker(*args)
    info = json.loads(out)
    if info["Config"].get("Volumes") or not re.fullmatch(r"sha256:[a-f0-9]{64}", info["Id"]):
        raise ValueError("볼륨이 없는 표준 런타임 이미지가 필요합니다.")
    return info["Id"]


def write_json(path, value):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        json.dump(value, tmp)
    os.replace(tmp.name, path)


class OwnershipConflict(ValueError):
    pass


class Runtime:
    def __init__(self, host, project):
        if host not in ("mac", "mini") or not SLUG.fullmatch(project):
            raise ValueError("호스트와 프로젝트 이름을 확인하세요.")
        home = Path.home().resolve() / ".gongbang"
        self.source = host_project_root() / project
        self.checkout = self.source
        if self.source.resolve() != self.source or not self.source.is_dir():
            raise ValueError("관리 프로젝트 폴더를 찾을 수 없습니다.")
        key = hashlib.sha256((host + "/" + project).encode()).hexdigest()[:24]
        self.prefix = "gongbang-rt-" + key
        self.labels = {LABEL: "v1", LABEL + ".host": host, LABEL + ".project": project}
        self.state = home / "runtime" / key
        if self.state.resolve() != self.state:
            raise ValueError("런타임 상태 폴더를 확인하세요.")
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)

    def lookup(self, role):
        """Resolve by exact reserved name, verify ownership, then operate only by full ID."""
        name = self.prefix + "-" + role
        _, ident = docker("container", "ls", "-a", "--no-trunc", "--format", "{{.ID}}",
                          "--filter", "name=^/" + name + "$")
        if not ident:
            return None
        if not re.fullmatch(r"[0-9a-f]{64}", ident):
            raise ValueError("런타임 리소스 ID를 확인하세요.")
        obj = json.loads(docker("container", "inspect", ident)[1])[0]
        labels = obj["Config"].get("Labels") or {}
        expected = {**self.labels, LABEL + ".role": role}
        if (obj["Id"] != ident or obj["Name"].lstrip("/") != name or
                any(labels.get(k) != v for k, v in expected.items())):
            raise OwnershipConflict("같은 이름의 다른 리소스가 있습니다. 소유권을 확인하세요.")
        return obj

    def options(self, role):
        options = []
        for key, value in {**self.labels, LABEL + ".role": role}.items():
            options.extend(["--label", key + "=" + value])
        return options

    def remove(self, role):
        obj = self.lookup(role)
        if obj:
            docker("container", "rm", "-f", obj["Id"])

    def active(self):
        path = self.state / "active"
        role = json.loads(path.read_text()) if path.exists() else "a"
        if role not in ("a", "b"):
            raise ValueError("배포 상태를 확인하세요.")
        return role

    def start(self, role, kind, command, archive, digest, image):
        test = role == "test"
        origin = origin_binding(self.checkout) if not test else None
        source_labels = ["--label", LABEL + ".origin=" + origin] if origin else []
        # Source is unpacked by the unprivileged user in a private tmpfs.
        bootstrap = ('for i in $(seq 1 30); do [ -f /tmp/ready ] && break; sleep 1; done; '
                     'test -f /tmp/ready && cd /tmp/app && exec "$@"')
        _, ident = docker("create", "--name", self.prefix + "-" + role, *self.options(role), *source_labels,
                          "--label", LABEL + ".snapshot=" + digest, "--label", LABEL + ".kind=" + kind,
                          "--user", "65534:65534", "--read-only", "--cap-drop", "ALL",
                          "--security-opt", "no-new-privileges", "--pids-limit", "64",
                          "--memory", "256m", "--memory-swap", "256m", "--cpus", "0.5",
                          "--ulimit", "nofile=1024:1024", "--init", "--restart", "no",
                          "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=48m,mode=1777",
                          "--log-driver", "local", "--log-opt", "max-size=1m", "--log-opt", "max-file=1", "--log-opt", "compress=false",
                          "--network", "none", "--env", "PORT=8000", "--env", "HOST=0.0.0.0", "--env", "HOME=/tmp",
                          "--entrypoint", "/bin/sh", image, "-c", bootstrap, "runtime",
                          *(["timeout", "-s", "KILL", "60"] if test else []), *command)
        # Docker can print warnings alongside the ID. Revalidate the named object.
        obj = self.lookup(role)
        if not obj or obj["Id"] != ident.splitlines()[-1]:
            raise ValueError("생성한 컨테이너를 확인할 수 없습니다.")
        ident = obj["Id"]
        docker("start", ident)
        docker("exec", "-i", ident, "/bin/sh", "-ec",
               "mkdir /tmp/app && tar -xf - -C /tmp/app && touch /tmp/ready", data=archive, timeout=25)
        return ident

    @staticmethod
    def logs(ident):
        return docker("logs", "--timestamps", "--tail", "100", ident)[1][-24000:]

    def execute(self, action):
        active = self.active()
        if action == "status":
            test_path = self.state / "test.json"
            state = {"service": None, "test": json.loads(test_path.read_text()) if test_path.exists() else None}
            obj = self.lookup(active)
            if obj:
                ident = obj["Id"]
                labels = obj["Config"]["Labels"]
                service = {"state": obj["State"]["Status"], "created": obj["Created"],
                           "exitCode": obj["State"]["ExitCode"], "kind": labels.get(LABEL + ".kind"),
                           "snapshot": labels.get(LABEL + ".snapshot"), "logs": self.logs(ident)}
                if obj["State"]["Running"]:
                    code, stats = docker("stats", "--no-stream", "--format", "{{json .}}", ident, check=False)
                    if not code and stats:
                        sample = json.loads(stats)
                        service["metrics"] = {k: sample.get(k) for k in ("CPUPerc", "MemUsage", "PIDs")}
                state["service"] = service
            return state
        if action == "probe":
            obj = self.lookup(active)
            if not obj or not obj["State"]["Running"]:
                raise ValueError("실행 중인 배포가 없습니다.")
            kind = obj["Config"]["Labels"].get(LABEL + ".kind")
            if kind not in HTTP_PROBES:
                raise ValueError("배포 이미지를 확인하세요.")
            # An in-container deadline also terminates a slow response after CLI disconnect.
            code, output = docker("exec", obj["Id"], "timeout", "-s", "KILL", "4", *HTTP_PROBES[kind], check=False)
            if code:
                raise ValueError("앱이 GET / 요청에 응답하지 않았습니다.")
            return json.loads(output)
        other = "b" if active == "a" else "a"
        if action == "stop":
            message = "프로젝트 배포를 중지했습니다."
            for role in (active, other):
                try:
                    self.remove(role)
                except OwnershipConflict:
                    message = "관리 배포를 중지했습니다. 이름이 겹치는 다른 컨테이너는 유지했습니다."
            return {"message": message}
        archive, paths = snapshot(self.source)
        digest = hashlib.sha256(archive).hexdigest()
        test = action == "test"
        kind, command = recipe(paths, test, archive)
        if not test:
            self.lookup(active)  # Refuse an occupied service name before switching releases.
        image = image_id(kind)
        role = "test" if test else other
        self.remove(role)
        committed = False
        try:
            ident = self.start(role, kind, command, archive, digest, image)
            if test:
                _, exit_code = docker("wait", ident, timeout=68)
                result = {"passed": exit_code == "0", "exitCode": int(exit_code), "logs": self.logs(ident),
                          "snapshot": digest, "finished": datetime.datetime.now(datetime.timezone.utc).isoformat()}
                write_json(self.state / "test.json", result)
                return {"message": "테스트 통과" if result["passed"] else "테스트 실패", "test": result}
            # The fixed probe uses the image interpreter, outside the project import path.
            probe = (["node", "-e", "const s=require('node:net').connect(8000,'127.0.0.1',()=>s.end());"
                      "s.on('error',()=>process.exit(1));s.setTimeout(500,()=>process.exit(1))"]
                     if kind == "node" else ["python", "-I", "-c",
                     "import socket;socket.create_connection(('127.0.0.1',8000),0.5).close()"])
            end = time.monotonic() + 10
            while time.monotonic() < end:
                if docker("exec", ident, *probe, check=False)[0] == 0:
                    write_json(self.state / "active", role)
                    committed = True
                    self.remove(active)
                    return {"message": "새 스냅샷을 배포했습니다."}
                state = json.loads(docker("container", "inspect", "--format", "{{json .State}}", ident)[1])
                if not state["Running"]:
                    raise ValueError("앱 시작 중 종료 (코드 %d)\n%s" % (state["ExitCode"], self.logs(ident)[-2000:]))
                time.sleep(0.4)
            raise ValueError("앱이 8000번 포트에서 시작되지 않았습니다.\n" + self.logs(ident)[-2000:])
        finally:
            if not committed:
                self.remove(role)


def main(host, project, action):
    runtime = Runtime(host, project)
    with (runtime.state / "lock").open("a") as lock:
        mode = fcntl.LOCK_SH if action in ("status", "probe") else fcntl.LOCK_EX
        try:
            fcntl.flock(lock, mode | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("이 프로젝트의 런타임 작업이 진행 중입니다.")
        return runtime.execute(action)


if __name__ == "__main__":
    try:
        response = main(*sys.argv[1:])
    except subprocess.TimeoutExpired:
        response = {"error": "런타임 작업 제한 시간을 초과했습니다. 상태를 다시 확인하세요."}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        response = {"error": str(exc)}
    print(json.dumps(response))
