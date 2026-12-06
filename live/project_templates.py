"""New project starters and owner-local Docker runs. The CI contract uses test and runtime stages."""
import contextlib
import fcntl
import hashlib
import html
import http.client
import io
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tarfile
import tempfile
import time

from runtime_live import snapshot


def _spring(database, cache):
    jdbc = """
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-jdbc</artifactId></dependency>
    <dependency><groupId>org.postgresql</groupId><artifactId>postgresql</artifactId><scope>runtime</scope></dependency>
    <dependency><groupId>com.h2database</groupId><artifactId>h2</artifactId><scope>test</scope></dependency>""" if database else ""
    if cache:
        jdbc += "\n    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-data-redis</artifactId></dependency>"
    pom = f"""<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId><version>4.1.3</version><relativePath/></parent>
  <groupId>dev.gongbang</groupId><artifactId>application</artifactId><version>1.0.0</version>
  <properties><java.version>21</java.version><project.build.outputTimestamp>2026-01-01T00:00:00Z</project.build.outputTimestamp></properties>
  <dependencies>
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-webmvc</artifactId></dependency>{jdbc}
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-test</artifactId><scope>test</scope></dependency>
  </dependencies>
  <build><finalName>application</finalName><plugins><plugin><groupId>org.springframework.boot</groupId><artifactId>spring-boot-maven-plugin</artifactId></plugin></plugins></build>
</project>
"""
    controller = """package dev.gongbang;

import java.util.Map;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
"""
    dependencies = []
    if database:
        controller += "import org.springframework.jdbc.core.JdbcTemplate;\n"
        dependencies.append(("JdbcTemplate", "database"))
    if cache:
        controller += "import org.springframework.data.redis.connection.RedisConnectionFactory;\n"
        dependencies.append(("RedisConnectionFactory", "cache"))
    controller += """
@RestController
public class ProjectController {
"""
    if dependencies:
        parameters = [kind + " " + field for kind, field in dependencies]
        controller += "".join("    private final " + parameter + ";\n" for parameter in parameters)
        controller += "\n    public ProjectController(" + ", ".join(parameters) + ") {\n"
        controller += "".join(f"        this.{field} = {field};\n" for _, field in dependencies)
        controller += "    }\n\n"
    controller += """    @GetMapping("/")
    public Map<String, String> index() {
        return Map.of("service", "gongbang");
    }

    @GetMapping("/healthz")
    public Map<String, String> health() {
"""
    if database:
        controller += '        database.queryForObject("SELECT 1", Integer.class);\n'
    if cache:
        controller += """        try (var connection = cache.getConnection()) {
            if (!"PONG".equals(connection.ping())) {
                throw new IllegalStateException("Redis is unavailable");
            }
        }
"""
    controller += '        return Map.of("status", "ok");\n    }\n}\n'
    files = {
        "pom.xml": pom,
        "src/main/java/dev/gongbang/Application.java": """package dev.gongbang;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
""",
        "src/main/java/dev/gongbang/ProjectController.java": controller,
        "src/test/java/dev/gongbang/ApplicationTest.java": """package dev.gongbang;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import static org.junit.jupiter.api.Assertions.assertEquals;

@SpringBootTest
class ApplicationTest {
    @Autowired ProjectController controller;

    @Test void servesHealthAndIndex() {
        assertEquals("ok", controller.health().get("status"));
        assertEquals("gongbang", controller.index().get("service"));
    }
}
""",
        "Dockerfile": """FROM maven:3.9-eclipse-temurin-21 AS test
WORKDIR /work
COPY pom.xml .
COPY src src
RUN mvn --batch-mode --no-transfer-progress verify

FROM eclipse-temurin:21-jre AS runtime
RUN test -x /usr/bin/curl || (apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*)
WORKDIR /app
COPY --from=test /work/target/application.jar application.jar
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["java","-jar","application.jar"]
""",
    }
    if cache:
        files["src/main/resources/application.properties"] = (
            "spring.data.redis.url=${REDIS_URL:redis://localhost:6379/0}\n"
            "spring.data.redis.connect-timeout=2s\nspring.data.redis.timeout=2s\n")
        test = "src/test/java/dev/gongbang/ApplicationTest.java"
        files[test] = files[test].replace("import org.junit.jupiter.api.Test;", """import org.junit.jupiter.api.Test;
import org.springframework.data.redis.connection.RedisConnection;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.data.redis.connection.ReactiveRedisConnectionFactory;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import static org.mockito.Mockito.*;""").replace("    @Autowired ProjectController controller;",
            "    @Autowired ProjectController controller;\n    @MockitoBean(extraInterfaces = ReactiveRedisConnectionFactory.class) RedisConnectionFactory cache;").replace(
            "        assertEquals(\"ok\",", """        var connection = mock(RedisConnection.class);
        when(cache.getConnection()).thenReturn(connection);
        when(connection.ping()).thenReturn("PONG");
        assertEquals("ok",""")
    return files


def _python(name, web, database, cache):
    app = """import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PROJECT = """ + repr(name) + """

def response(path):
    if path == "/healthz":
        return 200, "application/json", b'{"status":"ok"}'
    if path == "/":
        return 200, "application/json", json.dumps({"project": PROJECT}, ensure_ascii=False).encode()
    return 404, "application/json", b'{"error":"not found"}'


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, mime, body = response(urlsplit(self.path).path)
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), Handler).serve_forever()
"""
    files = {"app.py": app, "tests/test_app.py": """import json
import unittest
from app import response


class ApplicationTest(unittest.TestCase):
    def test_health(self):
        status, _, body = response("/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "ok")

    def test_home(self):
        status, _, body = response("/")
        self.assertEqual(status, 200)
        self.assertTrue(body)

    def test_missing(self):
        self.assertEqual(response("/missing")[0], 404)
"""}
    if web:
        files["app.py"] = app.replace("import os\n", "import os\nimport mimetypes\nfrom pathlib import Path\n").replace(
            '''    if path == "/":
        return 200, "application/json", json.dumps({"project": PROJECT}, ensure_ascii=False).encode()''',
            '''    root = Path(__file__).with_name("public").resolve()
    local = path.lstrip("/") or "index.html"
    if all(part and not part.startswith(".") for part in local.split("/")):
        target = (root / local).resolve()
        if root in target.parents and target.is_file():
            return 200, mimetypes.guess_type(target.name)[0] or "application/octet-stream", target.read_bytes()''')
        safe = html.escape(name)
        files["public/index.html"] = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe}</title><link rel="stylesheet" href="/style.css"></head>
<body><main><h1>{safe}</h1><p>프로젝트가 실행 중입니다.</p></main></body></html>
"""
        files["public/style.css"] = """body { margin: 0; font: 1rem/1.5 system-ui, sans-serif; color: #1b3029; background: #f7faf8; }
main { max-width: 48rem; margin: 12vh auto; padding: 0 1.5rem; } h1 { font-size: clamp(2rem, 7vw, 4rem); }
"""
    files["Dockerfile"] = """FROM python:3.12-alpine AS test
WORKDIR /app
COPY . .
RUN python -B -m unittest discover -s tests -v

FROM python:3.12-alpine AS runtime
RUN apk add --no-cache curl
WORKDIR /app
COPY --from=test /app/ /app/
USER 65532:65532
EXPOSE 8080
CMD ["python","-Bu","app.py"]
"""
    if database:
        files["requirements.txt"] = "psycopg[binary]==3.3.9\n"
        files["app.py"] = files["app.py"].replace("import json\n", "import json\nimport psycopg\n").replace(
            '    if path == "/healthz":\n',
            '    if path == "/healthz":\n        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3) as db:\n'
            '            db.execute("SELECT 1").fetchone()\n')
        files["tests/test_app.py"] = files["tests/test_app.py"].replace("from app import response", "from unittest.mock import patch\nfrom app import response").replace(
            "    def test_health(self):", '    @patch.dict("os.environ", {"DATABASE_URL": "postgresql://fixture"})\n'
            '    @patch("app.psycopg.connect")\n    def test_health(self, connect):').replace(
            '        self.assertEqual(json.loads(body)["status"], "ok")',
            '        self.assertEqual(json.loads(body)["status"], "ok")\n'
            '        connect.return_value.__enter__.return_value.execute.assert_called_once_with("SELECT 1")')
    if cache:
        files["requirements.txt"] = files.get("requirements.txt", "") + "redis==6.4.0\n"
        files["app.py"] = files["app.py"].replace("import os\n", "import os\nimport redis\n").replace(
            '    if path == "/healthz":\n', '''    if path == "/healthz":
        try:
            with redis.Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=2, socket_timeout=2) as cache:
                if not cache.ping():
                    return 503, "application/json", b'{"error":"cache unavailable"}'
        except redis.RedisError:
            return 503, "application/json", b'{"error":"cache unavailable"}'
''')
        test = "tests/test_app.py"
        if not database:
            files[test] = files[test].replace("import unittest\n", "import unittest\nfrom unittest.mock import patch\n")
        files[test] = files[test].replace("class ApplicationTest(unittest.TestCase):", '''class ApplicationTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"REDIS_URL": "redis://fixture:6379/0"})
        env.start()
        self.addCleanup(env.stop)
        client = patch("app.redis.Redis.from_url")
        self.cache = client.start().return_value.__enter__.return_value
        self.addCleanup(client.stop)
        self.cache.ping.return_value = True

    def test_unavailable_cache(self):
        self.cache.ping.return_value = False
        self.assertEqual(response("/healthz")[0], 503)
''').replace('        self.assertEqual(json.loads(body)["status"], "ok")',
             '        self.assertEqual(json.loads(body)["status"], "ok")\n        self.cache.ping.assert_called_once_with()')
    if database or cache:
        files["Dockerfile"] = files["Dockerfile"].replace("RUN python -B", "RUN pip install --no-cache-dir --target /app/lib -r requirements.txt\nENV PYTHONPATH=/app/lib\nRUN python -B").replace("USER 65532:65532", "ENV PYTHONPATH=/app/lib\nUSER 65532:65532")
    return files


def _node(name, database, cache):
    files = {
        "package.json": json.dumps({"name": "gongbang-project", "private": True, "scripts": {"test": "node --test", "start": "node server.js"}}, indent=2) + "\n",
        "server.js": """const http = require('node:http');
const project = """ + json.dumps(name, ensure_ascii=False) + """;

function response(path) {
  if (path === '/healthz') return [200, {status: 'ok'}];
  if (path === '/') return [200, {project}];
  return [404, {error: 'not found'}];
}

if (require.main === module) {
  http.createServer((req, res) => {
    const [status, data] = response(req.url.split('?')[0]);
    res.writeHead(status, {'Content-Type': 'application/json; charset=utf-8'});
    res.end(JSON.stringify(data));
  }).listen(Number(process.env.PORT || 8080), '0.0.0.0');
}
module.exports = {response};
""",
        "test/server.test.js": """const test = require('node:test');
const assert = require('node:assert/strict');
const {response} = require('../server');

test('health, index and missing pages', () => {
  assert.deepEqual(response('/healthz'), [200, {status: 'ok'}]);
  assert.equal(response('/')[0], 200);
  assert.equal(response('/missing')[0], 404);
});
""",
        "Dockerfile": """FROM node:22-alpine AS test
WORKDIR /app
COPY . .
RUN if [ -f package-lock.json ]; then npm ci; fi && npm test

FROM node:22-alpine AS runtime
RUN apk add --no-cache curl
WORKDIR /app
COPY --from=test /app/ /app/
USER node
EXPOSE 8080
CMD ["npm","start"]
""",
    }
    if database:
        manifest = json.loads(files["package.json"])
        manifest["dependencies"] = {"pg": "8.23.1"}
        files["package.json"] = json.dumps(manifest, indent=2) + "\n"
        files["package-lock.json"] = Path(__file__).with_name("node_postgres_lock.json").read_text()
        files["server.js"] = files["server.js"].replace("function response(path) {", """const {Pool} = require('pg');
const pool = new Pool({connectionString: process.env.DATABASE_URL, connectionTimeoutMillis: 3000});
async function response(path, db = pool) {
  if (path === '/healthz') await db.query('SELECT 1');""").replace("http.createServer((req, res) => {", "http.createServer(async (req, res) => {").replace(
            "const [status, data] = response(req.url.split('?')[0]);", """const [status, data] = await response(req.url.split('?')[0])
      .catch(() => [503, {error: 'database unavailable'}]);""")
        files["test/server.test.js"] = files["test/server.test.js"].replace("pages', () => {", "pages', async () => {").replace(
            "response('/healthz')", "await response('/healthz', {query: async sql => assert.equal(sql, 'SELECT 1')})").replace(
            "response('/')[0]", "(await response('/'))[0]").replace("response('/missing')[0]", "(await response('/missing'))[0]")
    if cache:
        lock = json.loads(Path(__file__).with_name("node_redis_lock.json").read_text())
        manifest = json.loads(files["package.json"])
        manifest.setdefault("dependencies", {}).update(lock["packages"][""]["dependencies"])
        if database:
            pg = json.loads(files["package-lock.json"])
            lock["packages"].update({key: value for key, value in pg["packages"].items() if key})
            lock["packages"][""]["dependencies"] = manifest["dependencies"]
        files["package-lock.json"] = json.dumps(lock, indent=2) + "\n"
        files["package.json"] = json.dumps(manifest, indent=2) + "\n"
        files["cache.js"] = """const {createClient} = require('@redis/client');

async function pingCache() {
  const client = createClient({url: process.env.REDIS_URL,
    socket: {connectTimeout: 2000, reconnectStrategy: false}});
  client.on('error', () => {});
  try {
    await client.connect();
    const reply = await client.withCommandOptions({abortSignal: AbortSignal.timeout(2000)}).ping();
    if (reply !== 'PONG') throw new Error('Cache unavailable');
  } finally {
    if (client.isOpen) client.destroy();
  }
}

module.exports = {pingCache};
"""
        args = "path, db = pool, ping = pingCache" if database else "path, ping = pingCache"
        source = files["server.js"].replace("const project =", "const {pingCache} = require('./cache');\nconst project =")
        source = re.sub(r"(?:async )?function response\([^)]+\) \{", "async function response(" + args + ") {\n  if (path === '/healthz') await ping();", source)
        if not database:
            source = source.replace("http.createServer((req, res) => {", "http.createServer(async (req, res) => {").replace(
                "const [status, data] = response(req.url.split('?')[0]);",
                "const [status, data] = await response(req.url.split('?')[0])\n      .catch(() => [503, {error: 'service unavailable'}]);")
        files["server.js"] = source.replace("database unavailable", "service unavailable")
        fixture = "{query: async sql => assert.equal(sql, 'SELECT 1')}, " if database else ""
        files["test/server.test.js"] = """const test = require('node:test');
const assert = require('node:assert/strict');
const {response} = require('../server');

test('health checks configured services', async () => {
  let calls = 0;
  assert.deepEqual(await response('/healthz', """ + fixture + """async () => { calls++; }), [200, {status: 'ok'}]);
  assert.equal(calls, 1);
  await assert.rejects(response('/healthz', """ + fixture + """async () => { throw new Error('cache down'); }));
  assert.equal((await response('/'))[0], 200);
  assert.equal((await response('/missing'))[0], 404);
});
"""
    return files


def scaffold(path, spec):
    root = Path(path)
    if root.is_symlink():
        raise ValueError("프로젝트 폴더의 연결을 확인하세요.")
    root.mkdir(parents=True, exist_ok=True)
    fw, resource, cache = spec["framework"], spec.get("resource", "none"), spec.get("cache", "none")
    if resource not in ("none", "postgres") or cache not in ("none", "redis"):
        raise ValueError("프로젝트 데이터베이스와 캐시 종류를 확인하세요.")
    if fw == "web" and (resource != "none" or cache != "none"):
        raise ValueError("정적 웹 프로젝트는 서버 데이터베이스와 캐시를 사용하지 않습니다.")
    name = spec["name"]
    if fw == "spring":
        files = _spring(resource == "postgres", cache == "redis")
    elif fw == "node":
        files = _node(name, resource == "postgres", cache == "redis")
    elif fw in ("python", "web"):
        files = _python(name, fw == "web", resource == "postgres", cache == "redis")
    else:
        raise ValueError("프로젝트 프레임워크를 확인하세요.")
    files[".dockerignore"] = ".git\n.github\n.gongbang\n.env*\n*.pem\n*.key\nnode_modules\n__pycache__\n.venv\ntarget\nbuild\n"
    if not (root / ".gitignore").exists():
        files[".gitignore"] = ".env*\n*.pem\n*.key\nnode_modules/\n__pycache__/\n.venv/\ntarget/\nbuild/\n"
    for entry in files:
        dest = root / entry
        if (dest.is_symlink() or root.resolve() / entry != dest.resolve()
                or (dest.exists() and (not dest.is_file() or dest.read_bytes() != files[entry].encode()))):
            raise ValueError("기존 파일과 템플릿 경로가 겹칩니다: " + entry)
    for entry, content in files.items():
        dest = root / entry
        dest.parent.mkdir(exist_ok=True, parents=True)
        if dest.exists():
            continue
        with dest.open("x", encoding="utf-8") as output:
            output.write(content)
    return {"files": sorted(files), "framework": fw}


def _docker(*args, data=None, timeout=30, check=True, env=None):
    try:
        proc = subprocess.run(["docker", *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=timeout, env=dict(os.environ, **env) if env else None)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Docker 실행 또는 제한 시간을 확인하세요.") from exc
    out = proc.stdout.decode(errors="replace").strip()
    if check and proc.returncode:
        raise ValueError(out[-2400:] or "Docker 작업에 실패했습니다.")
    return out if proc.returncode == 0 else ""


def _identity(path, spec=None):
    path = Path(path)
    if not path.is_dir() or path.is_symlink():
        raise ValueError("프로젝트 폴더를 확인하세요.")
    key = hashlib.sha256(os.fsencode(_legacy_source(path, spec))).hexdigest()[:24]
    return "gb-local-" + key


def _legacy_source(path, spec):
    # Registered operations keep their original container, DB and network IDs
    # when the owner connects the original checkout in place of its studio copy.
    if spec and spec.get("claim"):
        from installation_settings import project_root
        return project_root() / spec["name"]
    return Path(path).resolve()


def _local_daemon():
    endpoint = os.environ.get("DOCKER_HOST")
    if not endpoint or os.environ.get("DOCKER_CONTEXT"):
        endpoint = _docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not endpoint.startswith("unix://"):
        raise ValueError("로컬 Docker 소켓을 선택하세요.")


@contextlib.contextmanager
def _state(path, spec):
    _local_daemon()
    key = _identity(path, spec)
    directory = Path.home() / ".gongbang" / "local-runs" / key
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield key, directory


def _build(path, key, stage):
    archive, paths = snapshot(Path(path), skip_dirs={"dist", "build", "target", "coverage"})
    recipe = "Dockerfile"
    additional = {}
    scope_note = ""
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        def content(name):
            if name not in paths:
                return ""
            with source.extractfile(name) as stream:
                return stream.read(128000).decode(errors="replace")
        dockerfile = content("Dockerfile")
        stages = set(re.findall(r"^FROM\s+\S+\s+AS\s+(\w+)\s*$", dockerfile, re.I | re.M))
        override = None
        if stage not in {s.lower() for s in stages}:
            gradle = content("build.gradle") or content("build.gradle.kts")
            if not ("gradlew" in paths and "org.springframework.boot" in gradle):
                raise ValueError("이 프로젝트는 로컬 test/runtime Dockerfile 단계 또는 Spring Gradle 래퍼가 필요합니다.")
            java = re.search(r"JavaLanguageVersion\.of\(\s*(17|21|25)\s*\)", gradle)
            jdk = java.group(1) if java else "21"
            tests = "unitTest" if re.search(r"""['"]unitTest['"]""", gradle) else "test"
            if tests == "test" and "testcontainers" in gradle.lower():
                # These classes explicitly declare a Docker-backed fixture. Keep
                # the normal Gradle test task and all other repository tests.
                excluded = []
                for name in sorted(paths):
                    if not re.fullmatch(r"src/test/java/(?:[\w-]+/)*[A-Za-z_$][\w$]*\.java", name):
                        continue
                    code = content(name)
                    if (not re.search(r"@(?:[\w.]+\.)?(?:Test|ParameterizedTest|TestFactory|RepeatedTest)\b", code)
                            or not re.search(r"\borg\.testcontainers\.|\bTestcontainersConfiguration\b|@Testcontainers\b", code)):
                        continue
                    package = re.search(r"^\s*package\s+([a-zA-Z_$][\w$]*(?:\.[a-zA-Z_$][\w$]*)*)\s*;", code, re.M)
                    excluded.append((package[1] + "." if package else "") + Path(name).stem)
                if excluded:
                    filters = "".join("      excludeTestsMatching '" + cls + "'\n" for cls in excluded)
                    additional[".gongbang-local-tests.gradle"] = (
                        "allprojects { tasks.withType(Test).configureEach {\n    filter {\n" + filters + "    }\n"
                        "    afterSuite { suite, result -> if (!suite.parent && result.testCount == 0) "
                        "throw new GradleException('No local tests executed') }\n} }\n")
                    tests = "--init-script .gongbang-local-tests.gradle test"
                    scope_note = "\nMac 로컬 테스트에서 Docker가 필요한 Testcontainers 클래스 " + str(len(excluded)) + "개 제외 · " + ", ".join(excluded)
            recipe = "Gongbang.local.Dockerfile"
            # The wrapper and all repository-supplied build logic execute inside
            # BuildKit with an isolated cache and no host credentials or Docker socket.
            override = f"""FROM eclipse-temurin:{jdk}-jdk AS test
WORKDIR /work
COPY . .
RUN --mount=type=cache,id={key}-gradle,target=/root/.gradle,sharing=locked sh gradlew --no-daemon --max-workers=2 {tests} bootJar && \
    find build/libs -type f -name '*.jar' ! -name '*-plain.jar' -exec cp '{{}}' /application.jar ';' && test -s /application.jar
FROM eclipse-temurin:{jdk}-jre AS runtime
WORKDIR /app
COPY --from=test /application.jar application.jar
USER 65532:65532
EXPOSE 8080
CMD ["java","-jar","application.jar"]
"""
        clean = io.BytesIO()
        with tarfile.open(fileobj=clean, mode="w") as target:
            for item in source.getmembers():
                parts = Path(item.name).parts
                if any(s in ("dist", "build", "target", "coverage") for s in parts):
                    continue
                if (item.name == recipe and override is not None or
                        Path(item.name).suffix.lower() in {".pem", ".p12", ".key", ".jks", ".keystore"} or
                        Path(item.name).name.lower() in {"credentials.json", "secrets.json", "auth.json"}):
                    continue
                if item.isfile():
                    with source.extractfile(item) as stream:
                        target.addfile(item, stream)
                else:
                    target.addfile(item)
            if override is not None:
                additional[recipe] = override
            for filename, contents in additional.items():
                entry = tarfile.TarInfo(filename)
                data = contents.encode()
                entry.size = len(data)
                target.addfile(entry, io.BytesIO(data))
    tag = key + ":" + stage
    output = _docker("build", "--target", stage, "--label", "io.gongbang.local=" + key,
                     "--tag", tag, "-f", recipe, "-", data=clean.getvalue(), timeout=900)
    return tag, output[-4000:] + scope_note


def local_test(path, spec):
    with _state(path, spec) as (key, directory):
        try:
            tag, output = _build(path, key, "test")
            result = {"passed": True, "image": tag, "output": output}
        except ValueError as exc:
            result = {"passed": False, "output": str(exc)}
        result["finished"] = int(time.time())
        result["sourcePath"] = str(Path(path).resolve())
        with tempfile.NamedTemporaryFile("w", dir=directory, delete=False) as tmp:
            json.dump(result, tmp)
        os.replace(tmp.name, directory / "latest-test.json")
        if not result["passed"]:
            raise ValueError(result["output"])
        return result


def _refs(key, role):
    return _docker("ps", "-aq", "--no-trunc", "--filter", "label=io.gongbang.local=" + key,
                   "--filter", "label=io.gongbang.role=" + role).splitlines()


def _port(ident):
    raw = _docker("port", ident, "8080/tcp", check=False)
    match = re.fullmatch(r"127\.0\.0\.1:(\d{1,5})", raw)
    if not match:
        raise ValueError("로컬 실행 포트가 열리지 않았습니다.")
    return int(match[1])


def _active(key, directory):
    record = directory / "active"
    ident = record.read_text().strip() if record.exists() else ""
    return ident if ident and ident in _refs(key, "app") else None


def _network(key):
    label = "io.gongbang.local=" + key
    network = key + "-net"
    names = _docker("network", "ls", "--filter", "label=" + label, "--format", "{{.Name}}").splitlines()
    if network not in names:
        if _docker("network", "inspect", "--format", "{{.Name}}", network, check=False):
            raise ValueError("다른 네트워크가 로컬 실행 이름을 사용 중입니다.")
        _docker("network", "create", "--label", label, network)
    return network


def _password(directory, service):
    path = directory / (service + "-password")
    if path.is_symlink():
        raise ValueError("서비스 인증 파일을 확인하세요.")
    if not path.exists():
        with tempfile.NamedTemporaryFile("w", dir=directory, delete=False) as tmp:
            tmp.write(secrets.token_urlsafe(32))
        os.replace(tmp.name, path)
    password = path.read_text().strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", password):
        raise ValueError("서비스 인증 파일을 확인하세요.")
    return password


def _database(key, directory, network):
    label = "io.gongbang.local=" + key
    volume = key + "-data"
    names = _docker("volume", "ls", "--filter", "label=" + label, "--format", "{{.Name}}").splitlines()
    if volume not in names:
        if _docker("volume", "inspect", "--format", "{{.Name}}", volume, check=False):
            raise ValueError("다른 데이터 볼륨이 로컬 실행 이름을 사용 중입니다.")
        _docker("volume", "create", "--label", label, volume)
    password = _password(directory, "database")
    db_name = key + "-db"
    running = _refs(key, "db")
    if running:
        _docker("start", running[0])
    else:
        _docker("run", "-d", "--name", db_name, "--label", label, "--label", "io.gongbang.role=db",
                "--network", network, "--network-alias", "database", "--memory", "384m", "--pids-limit", "128",
                "-e", "POSTGRES_USER=app", "-e", "POSTGRES_DB=app", "-e", "POSTGRES_PASSWORD",
                "-v", volume + ":/var/lib/postgresql", "postgres:18.6", timeout=180, env={"POSTGRES_PASSWORD": password})
    for _ in range(80):
        ready = _docker("exec", db_name, "pg_isready", "-h", "127.0.0.1", "-U", "app", "-d", "app", check=False)
        if "accepting connections" in ready:
            break
        time.sleep(.5)
    else:
        raise ValueError("로컬 PostgreSQL이 준비되지 않았습니다.")
    return {"DATABASE_URL": "postgresql://app:" + password + "@database:5432/app",
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://database:5432/app",
            "SPRING_DATASOURCE_USERNAME": "app", "SPRING_DATASOURCE_PASSWORD": password}


def _cache(key, directory, network):
    password = _password(directory, "redis")
    cache_name = key + "-cache"
    existing = _refs(key, "cache")
    if existing:
        _docker("start", existing[0])
    else:
        verifier = "#" + hashlib.sha256(password.encode()).hexdigest()
        _docker("run", "-d", "--name", cache_name, "--network", network, "--network-alias", "gongbang-cache",
                "--label", "io.gongbang.local=" + key, "--label", "io.gongbang.role=cache",
                "--user", "redis", "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=2m",
                "--tmpfs", "/data:rw,nosuid,nodev,size=2m", "--memory", "128m", "--pids-limit", "64",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "redis:7.4-alpine",
                "redis-server", "--user", "default", "on", verifier, "~*", "&*", "+@all", "-@admin",
                "--save", "", "--appendonly", "no", "--maxmemory", "64mb", "--maxmemory-policy", "allkeys-lru", timeout=180)
    for _ in range(40):
        if _docker("exec", "-e", "REDISCLI_AUTH", cache_name, "redis-cli", "PING", check=False,
                   env={"REDISCLI_AUTH": password}) == "PONG":
            url = "redis://default:" + password + "@gongbang-cache:6379/0"
            return {"REDIS_URL": url, "SPRING_DATA_REDIS_URL": url}
        time.sleep(.25)
    raise ValueError("로컬 Redis 인증과 연결을 확인하세요.")


@contextlib.contextmanager
def _services(key, directory, spec):
    selected = []
    if spec.get("resource") == "postgres":
        selected.append(("db", _database))
    if spec.get("cache") == "redis":
        selected.append(("cache", _cache))
    if not selected:
        yield [], {}
        return
    network = _network(key)
    env = {}
    before = {role: set(_refs(key, role)) for role, _ in selected}
    try:
        for _, provision in selected:
            env.update(provision(key, directory, network))
        yield ["--network", network] + [arg for name in env for arg in ("-e", name)], env
    except Exception:
        for role, keep in before.items():
            for ident in set(_refs(key, role)) - keep:
                _docker("rm", "-f", ident, check=False)
        if not any(before.values()) and not _refs(key, "app"):
            _docker("network", "rm", network, check=False)
        raise


def local_run(path, spec):
    with _state(path, spec) as (key, directory):
        tag, _ = _build(path, key, "runtime")
        refs = _refs(key, "app")
        with _services(key, directory, spec) as (network, env):
            return _start_application(key, directory, refs, tag, network, env, str(Path(path).resolve()))


def _start_application(key, directory, refs, tag, network, env, source):
    ident = _docker("run", "-d", "--label", "io.gongbang.local=" + key, "--label", "io.gongbang.role=app",
                    "--label", "io.gongbang.source=" + source,
                    "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "--cap-drop", "ALL",
                    "--security-opt", "no-new-privileges", "--pids-limit", "192", "--memory", "768m",
                    "--cpus", "1", "-e", "PORT=8080", "-p", "127.0.0.1::8080", *network, tag, env=env)
    ident = ident.splitlines()[-1]
    committed = False
    try:
        port = _port(ident)
        url = "http://127.0.0.1:" + str(port)
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                conn.request("GET", "/healthz")
                with conn.getresponse() as response:
                    if response.status == 200:
                        break
            except (OSError, http.client.HTTPException):
                pass
            finally:
                conn.close()
            if _docker("inspect", "--format", "{{.State.Running}}", ident) != "true":
                raise ValueError("앱이 시작 중에 종료되었습니다. 테스트와 앱 설정을 확인하세요.")
            time.sleep(.5)
        else:
            raise ValueError("앱의 /healthz 응답을 확인할 수 없습니다.")
        with tempfile.NamedTemporaryFile("w", dir=directory, delete=False) as tmp:
            tmp.write(ident)
        os.replace(tmp.name, directory / "active")
        committed = True
        for old in refs:
            _docker("rm", "-f", old, check=False)
        return {"running": True, "container": ident, "url": url, "health": url + "/healthz",
                "scope": "local-loopback", "sourcePath":source, "sourceMatchesWorkspace":True}
    finally:
        if not committed:
            _docker("rm", "-f", ident, check=False)


def _source(ident, path, spec):
    source = _docker("inspect", "--format", '{{index .Config.Labels "io.gongbang.source"}}', ident)
    return str(_legacy_source(path, spec)) if source in ("","<no value>") else source


def local_status(path, spec):
    with _state(path, spec) as (key, directory):
        last_test = directory / "latest-test.json"
        test = json.loads(last_test.read_bytes()) if last_test.exists() else None
        if test and test.get("sourcePath", str(_legacy_source(path, spec))) != str(Path(path).resolve()):
            test = None
        ident = _active(key, directory)
        if not ident or _docker("inspect", "--format", "{{.State.Running}}", ident) != "true":
            return {"running": False, "test": test}
        source = _source(ident, path, spec)
        matches = source == str(Path(path).resolve())
        url = "http://127.0.0.1:" + str(_port(ident)) if matches else ""
        return {"running": True, "container": ident, "url": url, "health": url + "/healthz" if url else "",
                "scope": "local-loopback", "test": test, "sourcePath":source, "sourceMatchesWorkspace":matches}


def local_preview(path, spec):
    with _state(path, spec) as (key, directory):
        ident = _active(key, directory)
        if not ident or _docker("inspect", "--format", "{{.State.Running}}", ident) != "true":
            raise ValueError("Mac에서 프로젝트를 먼저 실행하세요.")
        if _source(ident, path, spec) != str(Path(path).resolve()):
            raise ValueError("현재 연결한 작업 폴더에서 다시 실행한 뒤 미리보기를 열어주세요.")
        limit = 256 * 1024
        conn = http.client.HTTPConnection("127.0.0.1",_port(ident),timeout=5)
        deadline = time.monotonic() + 6
        try:
            conn.request("GET","/",headers={"Accept-Encoding":"identity"})
            sock = conn.sock
            with conn.getresponse() as response:
                chunks = bytearray()
                while len(chunks) <= limit:
                    remaining = deadline-time.monotonic()
                    if remaining <= 0:
                        raise ValueError("Mac 실행 응답 시간이 초과되었습니다.")
                    if sock.fileno() >= 0:
                        sock.settimeout(remaining)
                    part = response.read1(min(65536,limit+1-len(chunks)))
                    if not part:
                        return {"status":response.status,"contentType":response.headers.get_content_type(),
                                "text":chunks.decode(errors="replace")}
                    chunks.extend(part)
                raise ValueError("Mac 실행 응답이 256 KiB를 초과했습니다.")
        except (OSError, http.client.HTTPException) as exc:
            raise ValueError("Mac 실행 서비스의 응답을 읽을 수 없습니다.") from exc
        finally:
            conn.close()


def local_stop(path, spec):
    with _state(path, spec) as (key, directory):
        for role in ("app", "db", "cache"):
            for ident in _refs(key, role):
                _docker("rm", "-f", ident)
        for net in _docker("network", "ls", "--filter", "label=io.gongbang.local=" + key, "--format", "{{.ID}}").splitlines():
            _docker("network", "rm", net)
        (directory / "active").unlink(missing_ok=True)
        return {"running": False}
