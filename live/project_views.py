"""Project navigation preferences. Preview addresses are stored without fetching them."""
from contextlib import closing, ExitStack
import ipaddress
import json
import os
import re
import sqlite3
import unicodedata
from urllib.parse import urlsplit

from project_groups import NAME
from project_ops import data_dir


TABS = ("files", "readme", "terminal", "info", "git", "erd", "flow", "architecture", "tests", "deploy", "logs", "monitoring", "preview")
VIEW_SCHEMA = """(host TEXT NOT NULL, project TEXT NOT NULL, revision INTEGER NOT NULL,
    hidden TEXT NOT NULL, preview TEXT NOT NULL, PRIMARY KEY (host, project))"""


def _origin(value):
    message = "계정 정보가 없는 전체 HTTP(S) 주소를 입력하세요."
    if (not isinstance(value, str) or not value or len(value) > 2048 or "\\" in value
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError(message)
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
            raise ValueError(message)
        hostname = parsed.hostname.rstrip(".")
        encoded = hostname.encode("idna")
        # Browsers use newer IDNA rules. Ambiguous Unicode spellings can use their
        # browser's ASCII host so that validation and navigation agree.
        if not hostname.isascii() and encoded.decode("idna") != unicodedata.normalize("NFC", hostname).lower():
            raise ValueError(message)
        host = encoded.decode("ascii").lower()
        if ":" in host:
            host = str(ipaddress.IPv6Address(host))
            if "%" in host or not re.fullmatch(r"\[[^\]]+\](?::[0-9]+)?", parsed.netloc):
                raise ValueError(message)
        else:
            labels = host.split(".")
            if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
                raise ValueError(message)
            # Reject ambiguous browser IPv4 abbreviations and hexadecimal/octal hosts.
            if re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", labels[-1]):
                host = str(ipaddress.IPv4Address(host))
        return parsed.scheme, host, parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    except (ValueError, UnicodeError):
        raise ValueError(message) from None


def preview_url(value):
    if value == "":
        return ""
    origin = _origin(value)
    workshop = os.environ.get("GONGBANG_ORIGIN")
    if not workshop:
        raise ValueError("공방 주소가 구성된 후 미리보기 주소를 저장할 수 있습니다.")
    if origin == _origin(workshop):
        raise ValueError("공방과 다른 출처의 프로젝트 주소를 입력하세요.")
    return value


def navigation(connection):
    if not any(row[1]=="navigation" for row in connection.execute("PRAGMA database_list")):
        connection.execute("ATTACH DATABASE ? AS navigation", (str(data_dir() / "project-views.sqlite"),))
    connection.execute("CREATE TABLE IF NOT EXISTS navigation.views "+VIEW_SCHEMA)


def initial_preview(connection, project, address, *, services=None, binding=None):
    """Store wizard preferences in the same SQLite transaction as the owner registration."""
    if not address and not services:
        return
    from dev_service_config import SCHEMA
    navigation(connection)
    if services:
        connection.execute("CREATE TABLE IF NOT EXISTS navigation.dev_services "+SCHEMA)
        connection.execute("INSERT OR REPLACE INTO navigation.dev_services VALUES (?,?,?)",
                           (project,binding["identity"],json.dumps(services)))
    address=preview_url(address)
    connection.execute("""INSERT INTO navigation.views VALUES ('mac',?,1,'null',?)
        ON CONFLICT(host,project) DO UPDATE SET revision=views.revision+1,
        preview=CASE WHEN excluded.preview='' THEN views.preview ELSE excluded.preview END
        WHERE (? != '' AND views.preview != excluded.preview) OR ?""", (project,address,address,bool(services)))


def discard_services(connection,project):
    """Retire the old workspace's executable settings when its binding ends."""
    if not (data_dir()/"project-views.sqlite").is_file():
        return
    from dev_service_config import SCHEMA
    navigation(connection)
    connection.execute("CREATE TABLE IF NOT EXISTS navigation.dev_services "+SCHEMA)
    if connection.execute("DELETE FROM navigation.dev_services WHERE project=?",(project,)).rowcount:
        connection.execute("UPDATE navigation.views SET revision=revision+1 WHERE host='mac' AND project=?",(project,))


def request(method, parts, body):
    if parts[:2] != ["api", "project-views"]:
        return None
    if (len(parts) != 4 or parts[2] not in ("mac", "mini") or not NAME.fullmatch(parts[3])
            or method not in ("GET", "POST")):
        raise ValueError("프로젝트 탭 설정 경로를 확인하세요.")
    host, project = parts[2:]
    if method == "POST":
        if (not isinstance(body, dict) or type(body.get("revision")) is not int or body["revision"] < 0):
            raise ValueError("탭 설정과 버전을 확인하세요.")
        keys=set(body)-{"revision"}
        reset = keys in ({"reset"},{"resetTabs"}) and body.get("reset",body.get("resetTabs")) is True
        if not reset and (not keys or not keys <= {"hiddenTabs","previewUrl","devServices"}):
            raise ValueError("프로젝트 설정을 확인하세요.")
        if "hiddenTabs" in body:
            requested = body["hiddenTabs"]
            if (not isinstance(requested, list) or len(requested) > len(TABS)
                    or any(tab not in TABS for tab in requested) or len(set(requested)) != len(requested)):
                raise ValueError("숨길 프로젝트 탭을 다시 선택하세요.")
            hidden = [tab for tab in TABS if tab in requested]
        if "previewUrl" in body:
            address = preview_url(body["previewUrl"])

    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    import dev_service_config as services
    edits_services=method=="POST" and "devServices" in body
    if edits_services and host!="mac":
        raise ValueError("개발 서버는 Mac 작업 폴더에서 설정하세요.")
    with ExitStack() as stack, closing(sqlite3.connect(directory / "project-views.sqlite", timeout=6)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS views " + VIEW_SCHEMA)
        con.execute("CREATE TABLE IF NOT EXISTS dev_services " + services.SCHEMA)
        existing = host=="mac" and con.execute("SELECT 1 FROM dev_services WHERE project=?",(project,)).fetchone()
        binding=None
        if edits_services or existing:
            try:
                binding=stack.enter_context(services.workspace(project,for_settings=True,editing=edits_services))
            except (OSError,ValueError):
                if edits_services:
                    raise
        if edits_services:
            requested_services=services.validate(body["devServices"],project,binding["members"])
        if method == "POST":
            con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT revision,hidden,preview FROM views WHERE host=? AND project=?", (host, project)).fetchone()
        stored = json.loads(row[1]) if row else None
        state = {"revision": row[0] if row else 0, "configured": stored is not None,
                 "hiddenTabs": stored or [], "previewUrl": row[2] if row else ""}
        stored_services=None
        if binding:
            service_row=con.execute("SELECT services FROM dev_services WHERE project=? AND binding=?",
                                    (project,binding["identity"])).fetchone()
            if service_row:
                stored_services=json.loads(service_row[0])
                state["devServices"]=stored_services
        if method == "GET":
            return state
        if state["revision"] != body["revision"]:
            raise ValueError("다른 창에서 탭 설정이 변경되었습니다. 최신 설정을 불러오세요.")
        if reset:
            hidden = None
        elif "hiddenTabs" not in body:
            hidden = stored
        if body.get("reset"):
            address = ""
        elif "previewUrl" not in body:
            address = state["previewUrl"]
        changed_services=edits_services and (stored_services or [])!=requested_services
        if stored == hidden and state["previewUrl"] == address and not changed_services:
            return state
        revision = state["revision"] + 1
        con.execute("INSERT OR REPLACE INTO views VALUES (?,?,?,?,?)",
                    (host, project, revision, json.dumps(hidden), address))
        if changed_services:
            con.execute("INSERT OR REPLACE INTO dev_services VALUES (?,?,?)",
                        (project,binding["identity"],json.dumps(requested_services)))
            state["devServices"]=requested_services
        return dict(state,revision=revision,configured=hidden is not None,hiddenTabs=hidden or [],previewUrl=address)
