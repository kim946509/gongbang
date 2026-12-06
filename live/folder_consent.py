"""Ask the native Gongbang GUI process for a user-selected workspace folder."""
import json
import os
import secrets
import socket
import threading
import time

_lock = threading.Lock()
_channel = None


def _exchange(action, directory):
    global _channel
    unavailable = {"status": "error", "requested": False, "message": "Mac에서 공방 폴더 권한 앱의 실행 상태를 확인하세요."}
    if not isinstance(directory, str) or not 0<len(directory)<=2048:
        raise ValueError("등록된 프로젝트의 실제 경로를 확인하세요.")
    with _lock:
        try:
            if _channel is None:
                fd=os.environ.get("GONGBANG_CONSENT_FD","")
                if not fd.isdecimal():
                    return unavailable
                _channel=socket.socket(fileno=os.dup(int(fd)))
            ticket=secrets.token_hex(12)
            _channel.settimeout(3)
            _channel.send(json.dumps({"id":ticket,"action":action,"directory":directory}).encode())
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                _channel.settimeout(max(.001,deadline-time.monotonic()))
                reply=json.loads(_channel.recv(8192))
                if reply.get("id")!=ticket:
                    continue
                if reply.get("status") in ("pending","approved","cancelled","error","idle"):
                    return {key:reply[key] for key in ("status","requested","message") if key in reply}
        except (OSError,ValueError,TypeError):
            pass
    return unavailable


def request_folder(directory, *, setup=False):
    return _exchange("setup" if setup else "request",directory)


def folder_status(directory):
    return _exchange("status",directory)
