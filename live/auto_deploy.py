"""Queue test and deploy after commits made in the Gongbang editor."""
from threading import Event, Thread
import project_groups

wake = Event()

def initialize(db):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS policies(host TEXT, project TEXT, enabled INTEGER, PRIMARY KEY(host,project))")
        con.execute("CREATE TABLE IF NOT EXISTS deploy_jobs(id INTEGER PRIMARY KEY, host TEXT, project TEXT, revision TEXT, status TEXT, detail TEXT)")
        con.execute("UPDATE deploy_jobs SET status='failed',detail='서버가 재시작되었습니다. 상태를 확인하고 다시 배포하세요.' WHERE status='working'")

def policy(db,host,project,body=None):
    if host == "mac" and project_groups.member_directory(project) is not None:
        raise ValueError("연결한 개발 폴더에는 복사본의 자동 배포 정책을 적용할 수 없습니다.")
    with db() as con:
        if body is not None:
            if type(body.get("enabled")) is not bool:
                raise ValueError("자동 배포 설정을 확인하세요.")
            con.execute("insert or replace into policies values(?,?,?)",(host,project,body["enabled"]))
            if not body["enabled"]:
                con.execute("update deploy_jobs set status='skipped' where host=? and project=? and status='queued'",(host,project))
        row=con.execute("select enabled from policies where host=? and project=?",(host,project)).fetchone()
        jobs=con.execute("select revision,status,detail from deploy_jobs where host=? and project=? order by id desc limit 8",(host,project)).fetchall()
    return {"enabled":bool(row and row[0]),"jobs":jobs}

def committed(db,host,project,revision):
    if not project_groups.server_allowed(host,project) or (host == "mac" and project_groups.member_directory(project) is not None):
        return
    with db() as con:
        con.execute("""INSERT INTO deploy_jobs(host,project,revision,status,detail)
                       SELECT host,project,?,'queued','' FROM policies
                       WHERE host=? AND project=? AND enabled=1""", (revision,host,project))
    wake.set()

def start(db,run):
    initialize(db)
    def process():
        from pathlib import Path
        import json
        source=Path(__file__).parent
        while True:
            with db() as con:
                # Claim under the same write transaction that observes queued status.
                # A simultaneous cancellation or a second worker cannot take this job.
                con.execute("BEGIN IMMEDIATE")
                job=con.execute("select id,host,project,revision from deploy_jobs where status='queued' order by id limit 1").fetchone()
                if job: con.execute("update deploy_jobs set status='working' where id=?",(job[0],))
            if not job:
                wake.wait(15)
                wake.clear()
                continue
            ident,host,project,revision=job
            try:
                if project_groups.server_allowed(host,project):
                    with project_groups.server_mutation(host,project):
                        if host == "mac" and project_groups.member_directory(project) is not None:
                            with db() as con:
                                con.execute("UPDATE deploy_jobs SET status='skipped',detail=? WHERE id=?",
                                            ("실제 개발 폴더가 연결되어 이전 작업 폴더의 배포 요청을 건너뛰었습니다.",ident))
                            continue
                        result=json.loads(run(host,["python3","-I","-c",(source/"commit_runtime.py").read_text(),
                                                    (source/"runtime_live.py").read_text(),host,project,revision],timeout=360))
                    if "error" in result:
                        raise ValueError(result["error"])
                    status,detail="done","테스트 및 배포 완료"
                else:
                    status,detail="skipped","iOS 또는 문서 구성 요소에는 서버 배포를 실행하지 않습니다."
            except Exception as exc:
                status,detail="failed",str(exc)[:1000]
            with db() as con:
                con.execute("update deploy_jobs set status=?,detail=? where id=?",(status,detail,ident))
    Thread(target=process,daemon=True).start()
