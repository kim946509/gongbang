"""Manage tools discovered in the Mac owner's runner profiles."""
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

import catalog_live as catalog


SKILLS = {"Codex CLI": ".codex/skills", "공유": ".agents/skills", "Claude Code": ".claude/skills",
          "OpenCode": ".config/opencode/skills", "Hermes": ".hermes/skills"}
ARCHIVE = ".gongbang-uninstalled-skills"
CONFIG = "~/.codex/config.toml"


def fingerprint(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def signature(path):
    st = path.lstat()
    return [st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns]


def skill_info(item):
    folder = Path(item["path"]).parent
    root = SKILLS.get(item["engine"])
    if root and folder.parent == Path("~")/root and not folder.name.startswith((".", "gongbang-")):
        return root, folder.name


_market_lock = threading.Lock()
_market_cache = {}
_market_epoch = 0


def invalidate_market():
    global _market_epoch
    with _market_lock:
        _market_epoch += 1
        _market_cache.clear()


def plugin_rows(doc):
    rows = {}
    for item in doc.get("available", []) + doc.get("installed", []):
        selector = item.get("pluginId")
        if not isinstance(selector,str):
            continue
        try:
            if not catalog.registration("plugin",selector):
                continue
        except ValueError:
            continue
        installed = item.get("installed") is True
        policy = item.get("installPolicy")
        row = dict(name=item.get("name") or selector, kind="plugin", engine="Codex CLI", selector=selector,
                   source="", path=item.get("marketplaceName",""), description="", version=item.get("version") or "",
                   state=("disabled" if item.get("enabled") is False else "installed") if installed else "absent")
        if installed or policy != "NOT_AVAILABLE":
            row.update(operation="remove" if installed else "install", target="plugin/"+selector,
                       revision=fingerprint(selector,installed,row["version"],policy))
        if policy == "INSTALLED_BY_DEFAULT":
            row["managedBy"]="기본 제공"
        rows[selector]=row
    return rows


def plugin_store(body):
    mode=catalog.choice(body.get("mode"),("installed","available"))
    query=catalog.field(body,"query",160).casefold()
    # Keep the small installed view independent of the full searchable marketplace.
    key=(str(Path.home()),os.environ.get("CODEX_HOME"),mode)
    with _market_lock:
        stamp,rows=_market_cache.get(key,(0,[]))
        epoch=_market_epoch
    if not stamp or time.monotonic()-stamp>120 or body.get("refresh") is True:
        args=["plugin","list","--json"]
        if mode=="available":
            args.append("--available")
        started=time.monotonic()
        rows=list(plugin_rows(catalog._cli(*args,as_json=True)).values())
        with _market_lock:
            if _market_epoch==epoch and _market_cache.get(key,(0,))[0]<=started:
                _market_cache[key]=(started,rows)
    with catalog.database() as con:
        owned={r["definition"].get("registration") for r in catalog.records(con,"copies") if r.get("definition")}
    matches=[r for r in rows if r["selector"] not in owned and ((r["state"]!="absent")==(mode=="installed"))
             and (mode=="installed" or r.get("operation")) and query in (r["name"]+" "+r["selector"]).casefold()]
    return {"items":matches if mode=="installed" else matches[:60],"count":len(matches)}


def manage_plugin(body,protected):
    selector=catalog.registration("plugin",catalog.field(body,"target",180,True)[7:])
    if not selector or selector in protected:
        raise ValueError("카탈로그의 설치 항목에서 관리하세요.")
    args=["plugin","list","--marketplace",selector.split("@")[1],"--json"]
    install=body.get("action")=="install"
    if install:
        args.append("--available")
    row=plugin_rows(catalog._cli(*args,as_json=True)).get(selector,{})
    if row.get("operation")!=body.get("action") or row.get("revision")!=body.get("revision"):
        raise ValueError("설치 상태가 변경되었습니다. 목록을 새로고침하세요.")
    try:
        catalog._cli("plugin","add" if install else "remove",selector,"--json",as_json=True)
    finally:
        invalidate_market()
    installed=plugin_rows(catalog._cli("plugin","list","--json","--marketplace",selector.split("@")[1],as_json=True))
    if (selector in installed and installed[selector]["state"]!="absent")!=install:
        raise ValueError("Codex에서 설치 변경을 확인할 수 없습니다. 새로고침하세요.")
    return {"state":"installed" if install else "absent"}


def plugin_selector(item):
    if item["path"] == CONFIG:
        selector = item["name"]
    else:
        parts = Path(item["path"]).parts
        if len(parts)!=9 or parts[:4]!=("~",".codex","plugins","cache") or parts[-2:]!=(".codex-plugin","plugin.json"):
            return None
        selector = parts[5]+"@"+parts[4]
    try:
        return catalog.registration("plugin",selector)
    except ValueError:
        return None


def list_items(items):
    rows, plugins = [], {}
    home = Path.home()
    def action(row, target, op, version):
        row.update(target=target, operation=op, revision=fingerprint(target,version))
    def mark_skill(row, folder, root, name, op, manifest):
        try:
            md_version=signature(manifest)
        except FileNotFoundError:
            if op!="install" or not folder.is_symlink():
                raise
            md_version=None
        action(row, "skill/"+root+"/"+name, op, [signature(folder),md_version])
    for original in items:
        row = dict(original)
        if row["kind"] == "skill":
            info = skill_info(row)
            if info:
                root, name = info
                try:
                    mark_skill(row,home/root/name,root,name,"remove",home/root/name/"SKILL.md")
                except OSError:
                    pass
            rows.append(row)
        elif row["kind"] == "plugin" and row["engine"] == "Codex CLI" and plugin_selector(row):
            selector = plugin_selector(row)
            # Prefer the user's active config. Cache manifests also appear under "latest".
            if selector not in plugins or row["path"] == CONFIG:
                plugins[selector] = row
        else:
            if row["kind"]=="mcp" and row["engine"]=="Codex CLI" and row["path"]==CONFIG and not row["name"].startswith("gongbang-"):
                try:
                    action(row, "mcp/"+row["name"], "remove", signature(home/".codex/config.toml"))
                except OSError:
                    pass
            rows.append(row)
    for selector,row in plugins.items():
        configured = row["path"] == CONFIG
        row["selector"] = selector
        if not configured:
            row["state"] = "cached"
        rows.append(row)
    for engine,root in SKILLS.items():
        archive=home/Path(root).parent/ARCHIVE
        try:
            if archive.is_symlink():
                continue
            folders = sorted(archive.iterdir())
        except (FileNotFoundError,PermissionError):
            continue
        for folder in folders:
            if folder.name.startswith((".","gongbang-")):
                continue
            try:
                # A relative link still describes a target relative to its original skills directory.
                origin=home/root/os.readlink(folder) if folder.is_symlink() else folder
                manifest=origin/"SKILL.md"
                meta=catalog.frontmatter(manifest) if manifest.is_file() else {}
                name=folder.name
                row=dict(kind="skill",engine=engine,name=meta.get("name") or name,description=meta.get("description",""),
                         state="removed",source="",version="",path=str(Path("~")/root/name/"SKILL.md"))
                mark_skill(row,folder,root,name,"install",manifest)
                rows.append(row)
            except (OSError,ValueError):
                continue
    return rows


def move_skill(root, name, install):
    # One filesystem rename preserves companion files and moves a symlink itself.
    # Never overwrite a skill installed by another process between inventory and confirmation.
    base=(Path.home()/Path(root).parent).resolve()
    with catalog.directory(None,base) as parent, catalog.directory(parent,"skills",install) as active, \
            catalog.directory(parent,ARCHIVE,not install) as archive:
        origin,destination=(archive,active) if install else (active,archive)
        libc=ctypes.CDLL(None,use_errno=True)
        rename=getattr(libc,"renameatx_np" if sys.platform=="darwin" else "renameat2",None)
        if rename is None:
            raise ValueError("이 호스트는 스킬 폴더 이동을 지원하지 않습니다.")
        encoded=os.fsencode(name)
        if rename(origin,encoded,destination,encoded,4 if sys.platform=="darwin" else 1):
            code=ctypes.get_errno()
            if code in (errno.EEXIST,errno.ENOTEMPTY):
                raise ValueError("같은 위치에 다른 스킬이 있습니다. 목록을 새로고침하세요.")
            raise OSError(code,os.strerror(code))


def manage(con, body):
    action = catalog.choice(body.get("action"), ("install","remove"))
    target = catalog.field(body,"target",500,True)
    protected = {r["definition"].get("registration") for r in catalog.records(con,"copies") if r.get("definition")}
    if target.startswith("plugin/"):
        return manage_plugin(body,protected)
    rows = list_items(catalog.discover()["items"])
    row = next((r for r in rows if r.get("target")==target and r.get("operation")==action and
                r.get("revision")==body.get("revision")),None)
    if row is None:
        raise ValueError("도구 상태가 달라졌습니다. 새로고침 후 다시 선택하세요.")
    if row["kind"]=="skill":
        root,name=skill_info(row)
        move_skill(root,name,action=="install")
    else:
        profile, layer, others=catalog._profile()
        if profile != (Path.home()/".codex").resolve():
            raise ValueError("목록과 실행기의 Codex 프로필이 다릅니다.")
        group="mcp_servers"
        name=row["name"]
        if any(name in item.get(group,{}) for item in others) or name not in layer["config"].get(group,{}):
            raise ValueError("Mac 사용자 설정에서 등록을 확인할 수 없습니다.")
        catalog._cli("mcp","remove","--",name)
        if (name in catalog._profile()[1]["config"].get(group,{})) != (action=="install"):
            raise ValueError("Codex에서 변경 결과를 확인할 수 없습니다. 새로고침하세요.")
    return {"state":"installed" if action=="install" else "absent"}
