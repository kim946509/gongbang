import base64
import json
from pathlib import Path
from subprocess import TimeoutExpired

# This helper runs on the selected host. Only workspaces created by Gongbang are exposed.
def project_request(method, parts, body, run):
    if parts[:2] != ["api", "projects"]:
        return None
    if len(parts) == 2 and method == "GET":
        from concurrent.futures import ThreadPoolExecutor
        from installation_settings import host_names, project_root
        def inventory(host):
            try:
                return {"host":host,"projects":invoke(run, host, "list", {}),
                        **({"root":str(project_root())} if host == "mac" else {})}
            except (ValueError, OSError, TimeoutExpired):
                return {"host":host,"error":"프로젝트 목록 조회 실패","projects":[]}
        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(inventory, host_names()))
    if len(parts) == 3 and method == "POST":
        return invoke(run, parts[2], "create", body)
    if len(parts) == 5 and method == "GET" and parts[4] == "cover":
        return project_cover(parts[2], parts[3], run)
    if len(parts) == 5 and method == "POST" and parts[4] == "chapter" and set(body) == {"path"}:
        return invoke(run, parts[2], "chapter", {"project": parts[3], "path": body["path"]})
    if len(parts) == 5 and method == "GET" and parts[4] == "insights":
        from insights import insights
        return insights(parts[2],parts[3],run)
    if len(parts) == 5 and (method,parts[4]) in {("GET","readme"),("GET","files"),("GET","git"),("GET","diff"),("GET","history"),("POST","commit"),("POST","read"),("POST","save")}:
        return invoke(run, parts[2],parts[4],dict(body, project=parts[3]))
    raise ValueError("프로젝트 요청을 확인하세요.")


def project_cover(host, name, run):
    import project_groups as groups
    import project_ops as ops
    from urllib.parse import urlsplit

    groups.key(name)
    repos = []
    if host == "mac":
        with groups.database() as con:
            group = groups.group(con, name)
        if group:
            repos = [m["repository"] for m in sorted(group["members"], key=lambda m: m["name"] != name)]
        else:
            spec = ops.get(name)
            repos = [(spec or {}).get("repository") or groups.repository(groups.root()/name)]
    elif host == "mini":
        repos = [invoke(run, host, "origin", {"project": name})]
    else:
        raise ValueError("알 수 없는 호스트입니다.")
    query = "query($owner:String!,$name:String!){repository(owner:$owner,name:$name){usesCustomOpenGraphImage openGraphImageUrl}}"
    for repo in dict.fromkeys(repos):
        if not repo or not groups.REPOSITORY.fullmatch(repo):
            continue
        owner, slug = repo.split("/")
        try:
            raw = ops.gh("api", "--hostname", "github.com", "graphql", "--cache", "1h",
                         "-f", "query="+query, "-f", "owner="+owner, "-f", "name="+slug)
            data = json.loads(raw)["data"]["repository"] or {}
            url = data.get("openGraphImageUrl") or ""
            parsed = urlsplit(url)
            if data.get("usesCustomOpenGraphImage") and parsed.scheme == "https" and parsed.hostname and (
                    parsed.hostname == "github.com" or parsed.hostname.endswith((".githubusercontent.com", ".githubassets.com"))):
                return {"url": url}
        except (ValueError, KeyError, OSError, TimeoutExpired):
            continue
    return {"url": None}


def invoke(run, host, action, body):
    if host not in ("mac","mini"):
        raise ValueError("알 수 없는 호스트입니다.")
    if host == "mac" and action != "list":
        import project_groups
        name = body.get("project")
        with project_groups.role_lock(project_groups.key(name), False):
            if project_groups.member_directory(name) is not None:
                raise ValueError("이 폴더는 실제 개발 경로에 연결되어 있습니다. 그룹의 소스·Git 화면을 사용하세요.")
            return _invoke(run, host, action, body)
    return _invoke(run, host, action, body)


def _invoke(run, host, action, body):
    if action=="create" and "devServices" in body:
        if host!="mac":
            raise ValueError("개발 서버는 Mac 작업 폴더에서 설정하세요.")
        import files
        import dev_service_config as services
        name=body.get("project")
        rows=services.validate(body["devServices"],name,[name])
        return files.execute("create",body,lambda tree,destination:services.publish_folder(tree,destination,rows))
    encoded = base64.b64encode(json.dumps(body,ensure_ascii=False).encode()).decode()
    if len(encoded)>90000:
        raise ValueError("파일 크기 제한을 초과했습니다.")
    result = json.loads(run(host, ["python3","-c", Path(__file__).with_name("files.py").read_text(), action, encoded],timeout=100 if action=="create" and body.get("repository") else 10))
    if isinstance(result,dict) and "error" in result:
        raise ValueError(result["error"])
    return result
