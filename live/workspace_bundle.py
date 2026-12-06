"""Build and install the signed native host for the owner’s Gongbang gateway."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tempfile


BUNDLE_ID="local.gongbang.workspace"
EXECUTABLE="GongbangWorkspace"
APP_NAME="Gongbang Workspace.app"


def code_identity():
    chosen=os.environ.get("GONGBANG_SIGN_IDENTITY")
    output=subprocess.check_output(["/usr/bin/security","find-identity","-v","-p","codesigning"],text=True)
    matches=re.findall(r'^\s*\d+\)\s+([A-Fa-f0-9]{40})\s+"((?:Developer ID Application|Apple Development):[^"]+)"',output,re.M)
    if chosen:
        matches=[pair for pair in matches if chosen.casefold() in (pair[0].casefold(),pair[1].casefold())]
    elif any(title.startswith("Developer ID Application:") for _,title in matches):
        matches=[pair for pair in matches if pair[1].startswith("Developer ID Application:")]
    if len(matches)!=1:
        raise ValueError("이 공방 앱에 사용할 유효한 Apple 코드 서명 인증서를 GONGBANG_SIGN_IDENTITY로 선택하세요.")
    return matches[0][0]


def python_runtime():
    prefix,executable=json.loads(subprocess.check_output(["/usr/bin/python3","-I","-c",
        "import json,sys;print(json.dumps([sys.prefix,sys.executable]))"],text=True))
    library=Path(prefix)/"Python3"
    if not library.is_file() or not Path(executable).is_file():
        raise ValueError("Apple Command Line Tools의 Python3.framework 설치를 확인하세요.")
    return str(library),executable


def resources(source):
    for path in sorted(source.iterdir()):
        if path.name in ("node_postgres_lock.json","node_redis_lock.json","manager-characters.png","manager-credits.txt","chat_media.swift") or (path.suffix in
                (".py",".js",".html",".sh",".css",".svg") and path.name not in ("install.py","workspace_bundle.py")):
            yield path,Path("live")/path.name
    yield source.parent/"style.css",Path("style.css")


def install_bundle(source,applications,identity):
    library,python=python_runtime()
    native=source/"workspace_host.m"
    items=list(resources(source))
    signature=hashlib.sha256()
    for item in [native.read_bytes(),library.encode(),python.encode(),identity.encode(),Path(__file__).read_bytes()]:
        signature.update(hashlib.sha256(item).digest())
    for path,rel in items:
        signature.update(str(rel).encode()+b"\0"+hashlib.sha256(path.read_bytes()).digest())
    fingerprint=signature.hexdigest()
    applications.mkdir(mode=0o700,parents=True,exist_ok=True)
    target=applications/APP_NAME
    binary=target/"Contents/MacOS"/EXECUTABLE
    if target.is_symlink(): raise ValueError("공방 앱 설치 경로의 심볼릭 링크를 확인하세요.")
    check=["/usr/bin/codesign","--verify","--strict"]
    if target.exists():
        meta=plistlib.loads((target/"Contents/Info.plist").read_bytes())
        if meta.get("CFBundleIdentifier")!=BUNDLE_ID: raise ValueError("같은 위치에 다른 앱이 있습니다.")
        if meta.get("GongbangBuild")==fingerprint and not subprocess.run([*check,target],capture_output=True).returncode:
            return binary
    with tempfile.TemporaryDirectory(dir=applications,prefix=".gongbang-build-") as temp:
        incoming=Path(temp)/APP_NAME
        contents=incoming/"Contents"
        (contents/"MacOS").mkdir(parents=True)
        for src,rel in items:
            output=contents/"Resources"/rel
            output.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(src,output)
        info={"CFBundleIdentifier":BUNDLE_ID,"CFBundleName":"Gongbang Workspace","CFBundleDisplayName":"공방 작업 공간",
            "CFBundleExecutable":EXECUTABLE,"CFBundlePackageType":"APPL","CFBundleVersion":"1","CFBundleShortVersionString":"1.0",
            "LSUIElement":True,"NSPrincipalClass":"NSApplication","NSHighResolutionCapable":True,
            "NSRemovableVolumesUsageDescription":"공방에서 사용자가 선택한 원본 프로젝트 폴더의 소스를 엽니다.",
            "GongbangBuild":fingerprint,"GongbangPythonLibrary":library,"GongbangPythonExecutable":python}
        (contents/"Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run(["/usr/bin/xcrun","clang","-fobjc-arc","-fblocks","-O2","-framework","AppKit","-framework","Foundation",
                        str(native),"-o",str(contents/"MacOS"/EXECUTABLE)],check=True)
        entitlements=Path(temp)/"bookmarks.plist"
        entitlements.write_bytes(plistlib.dumps({"com.apple.security.files.bookmarks.app-scope":True,
                                                 "com.apple.security.files.user-selected.read-write":True}))
        subprocess.run(["/usr/bin/codesign","--force","--timestamp=none","--sign",identity,
                        "--entitlements",entitlements,incoming],check=True)
        subprocess.run([*check,incoming],check=True)
        if target.exists():
            libc=ctypes.CDLL(None,use_errno=True)
            if libc.renamex_np(os.fsencode(incoming),os.fsencode(target),2)!=0:  # RENAME_SWAP
                code=ctypes.get_errno()
                raise OSError(code,os.strerror(code))
        else:
            incoming.rename(target)
    return binary
