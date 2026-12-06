"""Read metrics from Docker on one configured host. Only the active release is sampled."""
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

def docker(*args, timeout=12):
    return subprocess.run(["docker", *args], capture_output=True, timeout=timeout, text=True, errors="replace")

def size(text):
    match = re.fullmatch(r"([0-9.]+)\s*([KMGTP]?i?B)", text.split("/")[0].strip(), re.I)
    if not match:
        return None
    unit = match[2].upper()
    power = "BKMGTPE".index(unit[0])
    return round(float(match[1]) * (1024 if "I" in unit else 1000)**power / 1048576, 3)

def read(path):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None

def service_binding(spec):
    if spec["mode"] == "new":
        return "release:" + spec["repository"].casefold()
    return "import:" + spec["repository"].casefold() + ":" + (spec.get("container") or "")


def sample(host, specs, inventory=False, reserved=()):
    base = Path.home()/".gongbang"
    names = {}
    projects = {("mac", spec["name"]): False for spec in specs}
    for spec in specs:
        name = spec.get("container")
        if spec["mode"] == "new":
            key = hashlib.sha256(spec["repository"].lower().encode()).hexdigest()[:20]
            state = read(base/"delivery-v1/projects"/key/"state.json") or {}
            name = state.get("container")
        if name:
            names[name] = ("mac", spec["name"], spec["mode"] == "new", service_binding(spec))
    for path in (base/"projects").glob("*"):
        if path.is_symlink() or not path.is_dir():
            continue
        projects.setdefault((host,path.name),False)
        if host == "mac" and path.name in reserved:
            continue
        key = hashlib.sha256((host+"/"+path.name).encode()).hexdigest()[:24]
        active = read(base/"runtime"/key/"active")
        if active in ("service-a", "service-b", "a", "b"):
            names["gongbang-rt-"+key+"-"+active] = (host, path.name, False, "runtime")
    if not names and not inventory:
        return []
    listing = docker("ps","--no-trunc","--format",
                     '{{.ID}} {{.Names}} {{.Label "io.gongbang.delivery"}}|{{.Label "io.gongbang.runtime"}}:'
                     '{{.Label "io.gongbang.runtime.host"}}:{{.Label "io.gongbang.runtime.project"}}:{{.Label "io.gongbang.runtime.origin"}}')
    listing.check_returncode()
    ids = {}
    for line in listing.stdout.splitlines():
        ident, name, labels = line.split(maxsplit=2)
        if name in names and re.fullmatch(r"[a-f0-9]{64}", ident):
            source, project, probe, binding = names[name]
            delivery, _, runtime = labels.partition("|")
            if probe and delivery != hashlib.sha256(binding.removeprefix("release:").encode()).hexdigest()[:20]:
                continue
            if binding == "runtime":
                version, owner, alias, origin = runtime.split(":",3)
                if (version,owner,alias) != ("v1",host,project):
                    continue
                if re.fullmatch(r"[a-f0-9]{64}",origin):
                    binding = "runtime:" + origin
            ids[ident] = (source,project,probe,binding)
    if inventory:
        for source,name,_,_ in ids.values():
            projects[(source,name)] = True
        return [dict(host=source,name=name,running=running) for (source,name),running in projects.items()]
    if not ids:
        return []
    stats = docker("stats", "--no-trunc", "--no-stream", "--format", "{{json .}}", *ids)
    stats.check_returncode()
    rows = []
    for line in stats.stdout.splitlines():
        row = json.loads(line)
        ident = row["ID"]
        if ident not in ids:
            continue
        source, project, probe, binding = ids[ident]
        latency = None
        if probe:
            try:
                response = docker("exec", ident, "/usr/bin/curl", "-fsS", "-o", "/dev/null", "-w",
                                  "%{time_total}", "--max-time", "3", "http://127.0.0.1:8080/healthz", timeout=5)
                if not response.returncode:
                    seconds = float(response.stdout)
                    if math.isfinite(seconds) and 0 <= seconds <= 5:
                        latency = round(1000*seconds, 2)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        rows.append(dict(source=source, project=project, target=host, container=ident, binding=binding,
                         cpu=float(row["CPUPerc"].rstrip("%")), memory=size(row["MemUsage"]), latency=latency))
    return rows

if __name__ == "__main__":
    print(json.dumps(sample(sys.argv[1], json.loads(sys.argv[2]), sys.argv[4:] == ["services"], json.loads(sys.argv[3]))))
