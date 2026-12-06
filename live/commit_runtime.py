"""Materialize a bounded immutable Git tree for a test-gated deployment."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def deploy(host, name, revision, runtime_class):
    if not re.fullmatch("[a-f0-9]{7,64}",revision):
        raise ValueError("커밋 ID를 확인하세요.")
    runtime=runtime_class(host,name)
    git=["git","-C",str(runtime.source)]
    with (runtime.state/"lock").open("a") as lock,tempfile.TemporaryDirectory() as temp:
        fcntl.flock(lock,fcntl.LOCK_EX)
        head=subprocess.check_output(git+["rev-parse","HEAD"],text=True).strip()
        if not head.startswith(revision):
            raise ValueError("더 최근 커밋이 있어 배포를 건너뛰었습니다.")
        tree=subprocess.check_output(git+["ls-tree","-rlz",head])
        entries=tree.rstrip(b"\0").split(b"\0") if tree else []
        if len(entries)>4000:
            raise ValueError("커밋 파일 수 제한을 초과했습니다.")
        remaining=16*1024*1024
        for entry in entries:
            metadata,raw=entry.split(b"\t",1)
            mode,kind,oid,size=metadata.split()
            path=Path(os.fsdecode(raw))
            if mode not in (b"100644",b"100755") or path.is_absolute() or any(p.startswith(".") or p in ("node_modules","venv","__pycache__") for p in path.parts):
                continue
            remaining-=int(size)
            if remaining<0:
                raise ValueError("실행 소스는 16 MiB까지 지원합니다.")
            target=Path(temp)/path
            target.parent.mkdir(exist_ok=True,parents=True)
            with target.open("xb") as out:
                subprocess.run(git+["cat-file","blob",oid.decode()],stdout=out,check=True)
            target.chmod(int(mode,8)&0o777)
        runtime.source=Path(temp)
        test=runtime.execute("test")
        if not test["test"]["passed"]:
            raise ValueError("테스트가 실패했습니다.")
        return runtime.execute("deploy")


if __name__=="__main__":
    try:
        namespace={"__name__":"gongbang_runtime"}
        exec(sys.argv[1],namespace)
        result=deploy(*sys.argv[2:],namespace["Runtime"])
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        result={"error":str(exc)}
    print(json.dumps(result))
