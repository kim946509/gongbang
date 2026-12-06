"""Relay a project ttyd mount through the same single-owner HTTP gateway."""
import base64
from contextlib import suppress
import hashlib
from http.client import HTTPConnection, HTTPException, HTTPResponse
import re
import socket
from threading import Thread, Timer
import time
from urllib.parse import unquote, urlsplit

import terminal_access


_STREAM = re.compile(r"/terminal-stream/(gb-[0-9a-f]{24})/(token|ws)?")
_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_MAX_PAGE = 8 * 1024 * 1024


def _header(headers, key):
    values = headers.get_all(key, [])
    return values[0] if len(values) == 1 else None


def _ws_headers(handler, origin):
    headers = handler.headers
    key = _header(headers, "Sec-WebSocket-Key") or ""
    connection = (_header(headers, "Connection") or "").lower().split(",")
    try:
        nonce = base64.b64decode(key, validate=True)
    except ValueError:
        return None
    if (handler.request_version != "HTTP/1.1" or len(nonce) != 16
            or _header(headers, "Origin") != origin
            or (_header(headers, "Upgrade") or "").lower() != "websocket"
            or "upgrade" not in [item.strip() for item in connection]
            or _header(headers, "Sec-WebSocket-Version") != "13"
            or "tty" not in [p.strip() for p in (_header(headers, "Sec-WebSocket-Protocol") or "").split(",")]):
        return None
    return {"Upgrade": "websocket", "Connection": "Upgrade", "Origin": origin,
            "Sec-WebSocket-Version": "13", "Sec-WebSocket-Protocol": "tty", "Sec-WebSocket-Key": key}


def _relay(handler, upstream, reader):
    # Either HTTP parser may already have read part of the first WS frame.
    # Keep both buffered readers until disconnect and wake the opposite pump.
    def pump(source, destination):
        try:
            while True:
                chunk = source.read1(65536)
                if not chunk:
                    break
                destination.sendall(chunk)
        except OSError:
            pass
        finally:
            for connection in (upstream, handler.connection):
                with suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)

    upstream.settimeout(None)
    sender = Thread(target=pump, args=(handler.rfile, upstream), daemon=True)
    sender.start()
    try:
        pump(reader, handler.connection)
    finally:
        sender.join()


def _relay_terminal(handler, owner, origin, transport, deadline, *, local_owner=False):
    """Return True after handling a terminal-stream request, False for other routes."""
    if not handler.path.startswith("/terminal-stream/"):
        return False

    handler.close_connection = True

    def error(status, message):
        handler.reply(status, {"error": message})
        return True

    if ((not local_owner and _header(handler.headers, "Tailscale-User-Login") != owner)
            or _header(handler.headers, "Host") != urlsplit(origin).netloc):
        return error(403, "공방 소유자의 Tailscale 계정으로 접속하세요.")
    route = _STREAM.fullmatch(handler.path)
    if not route or handler.command != "GET":
        return error(404, "터미널 경로를 확인하세요.")
    if (handler.headers.get_all("Transfer-Encoding")
            or handler.headers.get_all("Content-Length", []) not in ([], ["0"])):
        return error(400, "터미널 연결 요청을 확인하세요.")
    session, endpoint = route.groups()
    websocket = endpoint == "ws"
    headers = {"Host": urlsplit(origin).netloc, "X-Gongbang-Owner": owner, "Connection": "close"}
    if websocket:
        upgrade = _ws_headers(handler, origin)
        if upgrade is None:
            return error(403, "공방의 프로젝트 화면에서 터미널을 다시 여세요.")
        headers.update(upgrade)
    elif handler.headers.get_all("Upgrade"):
        return error(400, "터미널 연결 경로를 확인하세요.")

    committed = False
    try:
        with transport(session) as (mount, sock_path), socket.socket(socket.AF_UNIX) as upstream:
            if mount != f"/terminal-stream/{session}/":
                return error(404, "터미널 연결을 찾을 수 없습니다.")
            upstream.settimeout(10)
            upstream.connect(sock_path)
            # Assign the connected Unix socket before writing any HTTP bytes.
            request = HTTPConnection("localhost")
            request.sock = upstream
            request.putrequest("GET", handler.path, skip_host=True, skip_accept_encoding=True)
            for name, value in headers.items():
                request.putheader(name, value)
            request.endheaders()
            with HTTPResponse(upstream) as response:
                response.begin()
                if websocket:
                    expected = base64.b64encode(hashlib.sha1(
                        (headers["Sec-WebSocket-Key"] + _WS_GUID).encode("ascii")
                    ).digest()).decode("ascii")
                    if (response.status != 101 or response.getheader("Sec-WebSocket-Accept") != expected
                            or response.getheader("Sec-WebSocket-Protocol") != "tty"
                            or response.getheader("Upgrade", "").lower() != "websocket"):
                        return error(502, "터미널에 연결할 수 없습니다. 다시 열어 보세요.")
                    handler.protocol_version = "HTTP/1.1"
                    committed = True
                    handler.send_response(101)
                    for name, value in (("Connection", "Upgrade"), ("Upgrade", "websocket"),
                                        ("Sec-WebSocket-Accept", expected), ("Sec-WebSocket-Protocol", "tty")):
                        handler.send_header(name, value)
                    handler.end_headers()
                    handler.wfile.flush()
                    def expire():
                        with suppress(OSError):
                            upstream.shutdown(socket.SHUT_RDWR)
                    timer=Timer(max(0,deadline-time.time()), expire)
                    timer.daemon=True
                    timer.start()
                    try:
                        _relay(handler, upstream, response.fp)
                    finally:
                        timer.cancel()
                else:
                    if response.status != 200:
                        return error(502, "터미널 화면을 열 수 없습니다. 다시 연결해 보세요.")
                    page = response.read(_MAX_PAGE + 1)
                    if len(page) > _MAX_PAGE:
                        return error(502, "터미널 응답이 너무 커서 화면을 열 수 없습니다.")
                    if endpoint is None:
                        page = page.replace(b"<title>ttyd - Terminal</title>", "<title>프로젝트 터미널</title>".encode(), 1)
                    mime = "application/json; charset=utf-8" if endpoint == "token" else "text/html; charset=utf-8"
                    committed = True
                    handler.reply(200, page, mime, terminal_document=endpoint is None)
    except (ValueError, KeyError, OSError, HTTPException):
        if not committed:
            return error(503, "터미널 연결을 열 수 없습니다. 프로젝트 터미널을 다시 여세요.")
    return True


def proxy_terminal(handler,owner,origin,*,local_deadline=None):
    path = unquote(urlsplit(handler.path).path).strip("/").split("/")
    if path[:1] != ["terminal-stream"]:
        return False
    match = _STREAM.fullmatch(handler.path)
    if not match:
        handler.reply(404,{"error":"터미널 경로를 확인하세요."})
        return True
    try:
        local_owner=local_deadline is not None
        deadline=terminal_access.stream_deadline(terminal_access.browser_token(handler.headers,local=local_owner),match[1])
        if local_owner: deadline=min(deadline,local_deadline)
    except terminal_access.TerminalDenied as exc:
        handler.reply(403,{"code":"terminal_confirmation","error":str(exc)})
        return True
    from terminal_sandbox import transport
    return _relay_terminal(handler,owner,origin,transport,deadline,local_owner=local_owner)
