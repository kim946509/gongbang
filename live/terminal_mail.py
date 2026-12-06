"""Send terminal verification codes through the owner's existing Mac Gmail authorization."""
import os
from pathlib import Path
import re
import stat
import subprocess


def recipient():
    from installation_settings import validated
    value=validated("GONGBANG_TERMINAL_EMAIL",os.environ.get("GONGBANG_TERMINAL_EMAIL",""))
    if not value:
        raise ValueError("Mac의 공방 설정에서 GONGBANG_TERMINAL_EMAIL을 지정하세요.")
    return value


def send_code(code):
    """Submit one email to the fixed owner. No code is sent through argv or child output."""
    if not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code):
        raise ValueError("터미널 인증번호 형식을 확인하세요.")

    home=Path.home()
    gog=Path(os.environ.get("GONGBANG_GOG_BIN") or home/".local/bin/gog")
    try:
        mode=gog.lstat()
    except OSError:
        raise ValueError("Mac에서 공방 메일 발송 도구를 확인해 주세요.") from None
    if not stat.S_ISREG(mode.st_mode) or mode.st_uid not in (0,os.getuid()) or mode.st_mode & 0o022:
        raise ValueError("Mac 메일 발송 도구의 설치 경로와 권한을 확인해 주세요.")

    # Use the Mac account/keychain. Browser configuration, proxies, raw tokens
    # and payload-related environment options cannot redirect a terminal code.
    env={"HOME":str(home),"PATH":"/usr/bin:/bin","LANG":"en_US.UTF-8"}
    for name in ("GOG_READONLY","GOG_GMAIL_NO_SEND","GOG_DISABLE_COMMANDS",
                 "GOG_ENABLE_COMMANDS","GOG_ENABLE_COMMANDS_EXACT"):
        if name in os.environ:
            env[name]=os.environ[name]
    owner=recipient()
    args=[str(gog),"--no-input","--account",owner]
    if not env.get("GOG_ENABLE_COMMANDS") and not env.get("GOG_ENABLE_COMMANDS_EXACT"):
        args.append("--enable-commands-exact=gmail.send")
    args.extend(["gmail","send","--to",owner,"--subject","공방 터미널 인증번호","--body-file=-"])
    message=("공방에서 요청한 터미널 인증번호입니다.\n\n"+code+
             "\n\n공방의 인증 화면에 입력하세요. 직접 요청하지 않았다면 이 메일을 무시하세요.\n")
    try:
        sent=subprocess.run(args,input=message.encode("utf-8"),env=env,cwd="/",timeout=20,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ValueError("인증 메일 접수 여부를 확인할 수 없습니다. 메일함을 확인하고 잠시 후 다시 시도하세요.") from None
    except OSError:
        raise ValueError("Mac 메일 발송 도구를 실행할 수 없습니다.") from None
    if sent.returncode in (4,6,10):
        raise ValueError("Mac에서 공방 소유자 Gmail의 발송 권한과 키체인 연결을 확인해 주세요.")
    if sent.returncode==7:
        raise ValueError("Gmail 발송 한도에 도달했습니다. 잠시 후 다시 시도하세요.")
    if sent.returncode:
        raise ValueError("Gmail이 인증 메일 접수를 확인하지 못했습니다. 잠시 후 다시 시도하세요.")
