"""Commit native engine state and its answer together, under a private per-chat lock."""
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from threading import Thread


def _key(kind, room_id):
    if kind not in ("personal", "screen", "manager", "manager-project", "manager-screen") or not isinstance(room_id, str) or not room_id:
        raise ValueError("대화방 식별자를 확인하세요.")
    return hashlib.sha256((kind + "\0" + room_id).encode()).hexdigest()


class _Storage:
    def __init__(self, data_dir, key):
        self.root = Path(data_dir) / "engine-rooms"
        self.locks = Path(data_dir) / "engine-room-locks"
        self.locks.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.home = self.root / key
        self.lockfile = self.locks / key
        self.deleted = self.locks / (key + ".deleted")

    @contextmanager
    def lock(self, blocking=True):
        with self.lockfile.open("a") as lock:
            flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
            fcntl.flock(lock, flags)
            yield

    def erase(self, blocking=True):
        with self.lock(blocking):
            if self.home.exists():
                shutil.rmtree(self.home)


def drop_room(kind, room_id, data_dir):
    storage = _Storage(data_dir, _key(kind, room_id))
    storage.deleted.touch(mode=0o600)
    try:
        storage.erase(blocking=False)
    except BlockingIOError:
        # A worker already owns this directory. Never remove files from under a live CLI.
        Thread(target=storage.erase, daemon=True).start()


def recover_deleted_rooms(data_dir):
    root = Path(data_dir) / "engine-rooms"
    if not root.exists():
        return
    with closing(sqlite3.connect(str(Path(data_dir) / "studio.sqlite"))) as db:
        deleted = {_key("personal", row[0]) for row in db.execute("SELECT chat FROM deleted_personal_chats")}
    for directory in root.iterdir():
        if directory.name in deleted:
            storage = _Storage(data_dir, directory.name)
            storage.deleted.touch(mode=0o600)
            storage.erase()


def _copy_native(source, target):
    # APFS clones share unchanged transcript and index blocks until the CLI writes to them.
    if sys.platform == "darwin":
        copy = subprocess.run(["/bin/cp", "-cRpP", source, target], capture_output=True)
        if copy.returncode == 0:
            return
        if target.exists():
            shutil.rmtree(target)
    shutil.copytree(source, target, symlinks=True)


class EngineRoom:
    def __init__(self, kind, room_id, turn_id, data_dir, *, generation=0):
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("대화 요청 식별자를 확인하세요.")
        self.storage = _Storage(data_dir, _key(kind, room_id))
        self.room_id = room_id
        self.turn = turn_id
        self.generation = generation

    def reply(self, engine, binding, history, build_prompt, invoke, *, followup=None, context="",
              previous_turn=None, previous_binding=None, accepted_turn=None):
        # Persist only a digest of settings, never provider credentials or prompt configuration.
        def digest(settings):
            identity = json.dumps([engine, settings, self.generation], sort_keys=True, ensure_ascii=False)
            return hashlib.sha256(identity.encode()).hexdigest()
        fingerprint = digest(binding)
        context_digest = hashlib.sha256(context.encode()).hexdigest()
        with self.storage.lock():
            if self.storage.deleted.exists():
                raise ValueError("삭제한 대화방입니다.")
            self.storage.root.mkdir(mode=0o700, exist_ok=True)
            self.storage.home.mkdir(mode=0o700, exist_ok=True)
            current = self.storage.home / "current"
            backup = self.storage.home / "last-good"
            receipt = current / "receipt.json"
            # An interrupted turn may have appended to a native SQLite or JSONL transcript.
            # Only the simultaneous presence of receipt and transcript makes that turn reusable.
            if backup.exists():
                if receipt.exists():
                    shutil.rmtree(backup)
                else:
                    if current.exists():
                        shutil.rmtree(current)
                    backup.rename(current)
            if current.exists() and not receipt.is_file():
                shutil.rmtree(current)
            old = json.loads(receipt.read_text()) if receipt.is_file() else {}
            same = bool(old) and old["binding"] == fingerprint
            if same and old["turn"] == self.turn:
                return old["answer"]
            migrate = previous_binding is not None and old.get("binding")==digest(previous_binding)
            seed = history if not old or migrate else []
            # A planner may finish before downstream delegation or validation fails.
            # Resume only the plan whose outcome the conversation actually accepted.
            if (previous_turn is not None and same and old["turn"] != previous_turn
                    and not (accepted_turn and accepted_turn(old["turn"]))):
                same = False
                seed = history
            prompt = followup(old.get("context") != context_digest) if same and followup else build_prompt(seed)
            if current.exists():
                current.rename(backup)
            try:
                current.mkdir(mode=0o700)
                native = current / "engine"
                if same:
                    # Keep the same absolute paths when an engine persists SQLite paths.
                    # Links to auth/configuration are copied as links, never dereferenced.
                    _copy_native(backup / "engine", native)
                else:
                    native.mkdir(mode=0o700)
                answer, native_id = invoke(prompt, native, old["native"] if same else None)
                if not isinstance(answer, str) or not answer.strip() or not isinstance(native_id, str) or not native_id:
                    raise ValueError("실행기의 대화 세션을 확인하지 못했습니다.")
                if self.storage.deleted.exists():
                    raise ValueError("삭제한 대화방입니다.")
                pending = current / "result.tmp"
                pending.write_text(json.dumps(dict(binding=fingerprint, context=context_digest, turn=self.turn,
                                                   answer=answer, native=native_id),
                                              ensure_ascii=False))
                os.replace(pending, receipt)
            except BaseException:
                if current.exists():
                    shutil.rmtree(current)
                if backup.exists():
                    backup.rename(current)
                raise
            if backup.exists():
                shutil.rmtree(backup)
            return answer
