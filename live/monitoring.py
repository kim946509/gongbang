"""Minute samples of active project containers. Historical samples outlive container replacement."""
import contextlib
import json
import re
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from installation_settings import host_names
import project_ops
import project_groups
from monitor_host import service_binding
from runtime_live import origin_binding


def collect_host(host, run, inventory=False):
    specs = project_ops.records()
    scope = [{"name": s["name"], "mode": s["mode"], "container": s.get("container"),
              "repository": s["repository"]} for s in specs if s["target"] == host]
    reserved = {s["name"] for s in specs} if host == "mac" else set()
    if host == "mac":
        with project_groups.database() as con:
            reserved.update(row[0] for row in con.execute("SELECT name FROM members JOIN workspaces ON group_name=primary_name"))
    source = Path(__file__).with_name("monitor_host.py").read_text()
    out = run(host, ["python3", "-I", "-c", source, host, json.dumps(scope), json.dumps(sorted(reserved)), *(["services"] if inventory else [])], timeout=48)
    return json.loads(out)


def initialize(db):
    with contextlib.closing(db()) as con, con:
        con.execute("""CREATE TABLE IF NOT EXISTS metrics (
            source TEXT, project TEXT, time INTEGER, target TEXT, container TEXT,
            cpu REAL, memory REAL, latency REAL, PRIMARY KEY(source, project, time))""")
        if "binding" not in {r[1] for r in con.execute("PRAGMA table_info(metrics)")}:
            con.execute("ALTER TABLE metrics ADD COLUMN binding TEXT")


def record(db, rows, now):
    with contextlib.closing(db()) as con, con:
        con.executemany("INSERT OR REPLACE INTO metrics(source,project,time,target,container,cpu,memory,latency,binding) VALUES(?,?,?,?,?,?,?,?,?)", [
            (row["source"], row["project"], now, row["target"], row["container"], row["cpu"],
             row["memory"], row["latency"], row.get("binding")) for row in rows])
        con.execute("DELETE FROM metrics WHERE time < ?", (now - 86400,))


def start(db, run):
    initialize(db)
    def poll(host):
        while True:
            try:
                rows = collect_host(host, run)
                record(db, rows, int(time.time()))
            except (OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError):
                pass
            time.sleep(60)
    for host in host_names():
        threading.Thread(target=poll, args=(host,), daemon=True).start()


def container_logs(host, ident, run):
    if host not in ("mac", "mini") or not re.fullmatch(r"(?:[a-f0-9]{12}|[a-f0-9]{64})", ident):
        raise ValueError("호스트와 컨테이너 ID를 확인하세요.")
    # Preserve both output streams and check Docker's exit status after bounding the response.
    return run(host, ["bash", "-o", "pipefail", "-c",
                      'docker logs --timestamps --tail 1000 "$1" 2>&1 | tail -c 262144', "logs", ident])


def report(db, run, host, name, view="both", binding=None, target=None):
    if host not in ("mac", "mini") or not re.fullmatch(r"[\w-][\w.-]{0,63}", name):
        raise ValueError("프로젝트 이름과 소스 호스트를 확인하세요.")
    cutoff = int(time.time()) - 86400
    query = "SELECT time,cpu,memory,latency,target,container FROM metrics WHERE source=? AND project=? AND time>=?"
    args = [host,name,cutoff]
    if binding is not None:
        # Old rows carry no binding. Retain those whose exact container and host
        # have since been positively matched to the registered service.
        query += """ AND target=? AND (binding=? OR (binding IS NULL AND container IN
            (SELECT container FROM metrics WHERE source=? AND project=? AND target=? AND binding=?)))"""
        args.extend((target,binding,host,name,target,binding))
    query += " ORDER BY time DESC LIMIT 1" if view == "logs" else " ORDER BY time"
    with contextlib.closing(db()) as con:
        rows = con.execute(query,args).fetchall()
    logs, message = "", ""
    if rows and view != "monitoring":
        target, ident = rows[-1][4:]
        if re.fullmatch("[a-f0-9]{64}", ident):
            try:
                logs = container_logs(target, ident, run)
            except (OSError, ValueError, subprocess.SubprocessError):
                message = "최근 컨테이너의 로그를 조회할 수 없습니다."
    return {"samples": [r[:4] for r in rows] if view != "logs" else [], "logs": logs, "message": message,
            "target": rows[-1][4] if rows else target}


def group_report(db, run, primary, name, view):
    if view not in ("logs","monitoring","both"):
        raise ValueError("로그 또는 모니터링을 선택하세요.")
    with project_groups.role_lock("workspace/" + project_groups.key(primary), False):
        project_groups.key(name)
        with project_groups.database() as con:
            group = project_groups.group(con,primary)
        member = next((m for m in group["members"] if m["name"] == name),None) if group else None
        if not member or member["kind"] != "server":
            raise ValueError("이 그룹에서 실행 서비스를 연결한 서버 저장소를 선택하세요.")
        spec = project_ops.get(name)
        if spec is not None:
            if spec["repository"].casefold() != member["repository"].casefold():
                raise ValueError("운영 설정과 그룹의 원본 저장소가 다릅니다.")
            binding, target = service_binding(spec), spec["target"]
        elif group["directory"]:
            raise ValueError("이 서버 저장소에 연결된 배포 서비스가 없습니다.")
        else:
            path = project_groups.root()/name
            origin = origin_binding(path)
            if not origin or (project_groups.repository(path) or "").casefold() != member["repository"].casefold():
                raise ValueError("이 작업 폴더의 Git 원본 저장소를 확인하세요.")
            binding, target = "runtime:"+origin,"mac"
        result = report(db,run,"mac",name,view,binding,target)
        if not spec and not result["logs"] and view != "monitoring" and not result["message"]:
            result["message"] = "이 저장소에서 배포한 서비스의 로그가 없습니다."
        return result


def project_report(db, run, host, name):
    if host == "mac":
        with project_groups.database() as con:
            row = con.execute("SELECT group_name,name FROM members WHERE member_key=?",
                              (project_groups.key(name),)).fetchone()
        if row:
            return group_report(db,run,row["group_name"],row["name"],"both")
    return report(db,run,host,name)

def services(db, run):
    specs = project_ops.records()
    targets = {r["name"]:r["target"] for r in specs}
    def check(target):
        try:
            return collect_host(target,run,True)
        except (OSError, ValueError, subprocess.SubprocessError):
            return [dict(host="mac",name=name,running=None) for name,t in targets.items() if t==target]
    result = []
    with ThreadPoolExecutor(2) as pool:
        hosts = host_names()
        for target, items in zip(hosts, pool.map(check, hosts)):
            result.extend(p for p in items if p["host"]!="mac" or p["name"] not in targets or targets[p["name"]]==target)
    return result
