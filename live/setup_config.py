"""Create or check the owner-only local machine profile without changing services."""
import argparse
import os
from pathlib import Path
import sys
import tempfile
import installation_settings as cfg


def initialize():
    path=cfg.config_path()
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if path.parent.resolve()!=path.parent:
        raise ValueError("설정 폴더에는 심볼릭 링크를 사용할 수 없습니다.")
    template=(Path(__file__).resolve().parents[1]/".env.example").read_bytes()
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".config-init-") as stream:
        stream.write(template)
        stream.flush()
        os.fsync(stream.fileno())
        try:
            os.link(stream.name,path)
        except FileExistsError:
            cfg.read_profile(path)
            return False
    return True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("init","check"))
    args=parser.parse_args()
    if args.command=="init":
        print("설정 파일을 만들었습니다." if initialize() else "기존 설정 파일을 사용합니다.")
    print("설정 파일:",cfg.config_path())
    values=cfg.settings()
    print("접속 방식:",values["GONGBANG_ACCESS"])
    for k in ("GONGBANG_TERMINAL_EMAIL","GONGBANG_MINI_SSH"):
        print(k,"설정됨" if values.get(k) else "미설정 (선택)")
    if args.command=="check" and not cfg.config_path().exists():
        print("파일 없이 환경변수와 기본값을 사용합니다.")


if __name__=="__main__":
    try: main()
    except (OSError,UnicodeError,ValueError) as exc:
        sys.exit(str(exc) if isinstance(exc,ValueError) and not isinstance(exc,UnicodeError) else "설정 파일의 경로, 권한과 UTF-8 인코딩을 확인하세요.")
