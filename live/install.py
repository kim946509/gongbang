"""Install or refresh the owner’s local or Tailscale Mac LaunchAgent."""
import json
import os
from pathlib import Path
import plistlib
import platform
import shutil
import subprocess
import tempfile
import time
from workspace_bundle import BUNDLE_ID, code_identity, install_bundle, resources

import installation_settings

settings=installation_settings.load()
access=settings["GONGBANG_ACCESS"]
port=int(settings["GONGBANG_PORT"])
https_port=int(settings["GONGBANG_HTTPS_PORT"])
ts=settings.get("GONGBANG_TAILSCALE_BIN","/Applications/Tailscale.app/Contents/MacOS/Tailscale")
if access=="tailscale":
    status=json.loads(subprocess.check_output([ts,"status","--json"]))
    dns=status["Self"]["DNSName"].rstrip(".")
    owner=status["User"][str(status["Self"]["UserID"])]["LoginName"]
    if not owner or not dns or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789.-" for c in dns.lower()):
        raise ValueError("Tailscale 소유자 계정과 기기 DNS 이름을 확인하세요.")
    origin="https://"+dns+(":"+str(https_port) if https_port!=443 else "")
else:
    owner="local-owner"
    origin=f"http://127.0.0.1:{port}"

source = Path(__file__).resolve().parent
install = Path.home() / "Library/Application Support/Gongbang"
arch = {"arm64":"arm64", "x86_64":"x64"}[platform.machine()]
esbuild = source.parent/"frontend/node_modules/@esbuild"/("darwin-"+arch)/"bin/esbuild"
runtime = install/"runtimes/preview-esbuild"
runtime.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
if esbuild.is_file():
    stage = runtime.with_suffix(".installing")
    shutil.copy2(esbuild,stage)
    stage.chmod(0o700)
    stage.replace(runtime)
elif not runtime.is_file():
    print("Next.js 클라이언트 미리보기를 사용하려면 frontend에서 npm ci를 실행한 후 공방을 다시 설치하세요.")
binary=install_bundle(source,Path.home()/"Applications",code_identity())
(install / "live").mkdir(parents=True, exist_ok=True)
for path,relative in resources(source):
    shutil.copy2(path,install/relative)
commands = Path.home()/".local/bin"
commands.mkdir(parents=True, exist_ok=True)
def install_command(name, contents, previous=()):
    helper=commands/name
    if helper.is_symlink() or (helper.exists() and helper.read_text() not in (contents,*previous)):
        raise ValueError(name+" 경로에 다른 명령이 있습니다.")
    with tempfile.NamedTemporaryFile("w",dir=commands,delete=False) as staged:
        staged.write(contents)
        os.fchmod(staged.fileno(),0o700)
    os.replace(staged.name,helper)


runner='#!/bin/sh\nexec /usr/bin/python3 -IB "$HOME/Applications/Gongbang Workspace.app/Contents/Resources/live/'
install_command("gongbang-open",runner+'local_ingress.py"\n')
install_command("gongbang-terminal-code",runner+'local_ingress.py" --terminal-code\n',
                (runner+'terminal_access.py"\n',))
service="local.gongbang.studio"
domain="gui/"+str(os.getuid())
plist=Path.home()/"Library/LaunchAgents"/(service+".plist")
plist.parent.mkdir(parents=True,exist_ok=True)
env={**installation_settings.launch_values(),"GONGBANG_OWNER":owner,"GONGBANG_ORIGIN":origin,
     "PATH":os.environ["PATH"],"HOME":str(Path.home())}
if access=="tailscale":
    extension=Path("/Applications/Tailscale.app/Contents/PlugIns/IPNExtension.appex/Contents/MacOS/IPNExtension")
    if extension.is_file():
        env["GONGBANG_INGRESS"]="tailscale-mac-app"
        target="http://127.0.0.1:"+str(port)
    else:
        env["GONGBANG_SOCKET"]=str(install/"run/gateway.sock")
        target="unix:"+env["GONGBANG_SOCKET"]
if plist.is_symlink():
    raise ValueError("LaunchAgent 설정 경로의 심볼릭 링크를 확인하세요.")
previous = plist.read_bytes() if plist.exists() else None
definition=dict(Label=service,ProgramArguments=[str(binary)],AssociatedBundleIdentifiers=[BUNDLE_ID],
                LimitLoadToSessionType="Aqua",EnvironmentVariables=env,RunAtLoad=True,KeepAlive=True,
                StandardErrorPath=str(install/"server.log"))
with tempfile.NamedTemporaryFile("wb",dir=plist.parent,delete=False) as f:
    os.fchmod(f.fileno(),0o600)
    plistlib.dump(definition,f)
os.replace(f.name,plist)
job = domain + "/" + service
loaded = subprocess.run(["launchctl","print",job],capture_output=True).returncode == 0
if loaded and previous == plist.read_bytes():
    subprocess.run(["launchctl","kickstart","-k",job],check=True)
else:
    if loaded:
        subprocess.run(["launchctl","bootout",job],check=True)
    for attempt in range(10):
        launch = subprocess.run(["launchctl","bootstrap",domain,str(plist)],capture_output=True)
        if launch.returncode == 0:
            break
        if attempt == 9:
            launch.check_returncode()
        # launchd may acknowledge bootout before it releases the old job name.
        time.sleep(.4)
if access=="tailscale":
    subprocess.run([ts,"serve","--bg","--https="+str(https_port),target],check=True)
elif previous:
    old=plistlib.loads(previous).get("EnvironmentVariables",{})
    if old.get("GONGBANG_ACCESS","tailscale")=="tailscale" and old.get("GONGBANG_ORIGIN","").startswith("https://"):
        from urllib.parse import urlsplit
        old_port=urlsplit(old["GONGBANG_ORIGIN"]).port or 443
        print(f"이전 공방 전용 Tailscale 경로를 해제하려면 tailscale serve --https={old_port} off 를 실행하세요.")
print("공방 열기: ~/.local/bin/gongbang-open")
