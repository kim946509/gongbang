"""Additional deployment environments are provisioned separately and activated by reviewed Git changes."""
import hashlib
import json
from pathlib import Path
import re
import tempfile
import threading

import delivery
import project_ops as ops


def filters(paths):
    if not isinstance(paths, list) or len(paths) > 12:
        raise ValueError("변경 경로는 최대 12개까지 입력하세요.")
    for pattern in paths:
        if (not isinstance(pattern, str) or not re.fullmatch(r"[A-Za-z0-9_.*?/-]{1,180}", pattern)
                or pattern.startswith(("/", "-")) or any(s in ("", "..") for s in pattern.split("/"))):
            raise ValueError("저장소 상대 경로와 와일드카드를 사용하세요.")
    return list(dict.fromkeys(paths))


def settings(spec, body):
    env = body.get("environment")
    if env not in ("staging", "production"):
        raise ValueError("배포 환경을 선택하세요.")
    selected = {k:body.get(k) for k in ("target","branch","resource","trigger")}
    selected["cache"] = body.get("cache", spec.get("cache","none"))
    if selected["trigger"] not in ("push","manual"):
        raise ValueError("브랜치 자동 배포 또는 수동 배포를 선택하세요.")
    other = spec.get("environments", {})
    branches = {spec["branch"], *(v["branch"] for k,v in other.items() if k != env)}
    if selected["branch"] in tuple(branches):
        raise ValueError("각 환경의 배포 브랜치를 구분하세요.")
    ops.validate(dict(spec, **selected))
    if env in other and any(other[env].get(k,"none") != selected[k] for k in ("target","branch","resource","cache")):
        raise ValueError("준비된 환경의 호스트·브랜치·DB 변경에는 데이터 이전이 필요합니다.")
    return dict(selected, environment=env, paths=filters(body.get("paths", [])))


def publish_change(spec, rule, release):
    env, branch, repo = rule["environment"], rule["branch"], spec["repository"]
    if spec.get("repoId") and str(spec["repoId"]) != ops.gh("api", "repos/" + repo, "--jq", ".id"):
        raise ValueError("등록한 GitHub 저장소의 식별자가 변경되었습니다.")
    remote = ops.remote_url(spec)
    def fetch(tree, name):
        ops.git(tree, "fetch","--no-tags","--depth=1","origin","refs/heads/"+name)
        return ops.git(tree,"rev-parse","FETCH_HEAD").stdout.strip()
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder)
        ops.git(tree,"init","-q")
        ops.git(tree,"remote","add","origin",remote)
        target_ref = "refs/heads/"+branch
        if not ops.git(tree,"ls-remote","--heads","origin",target_ref).stdout.strip():
            if release:
                raise ValueError("환경의 배포 브랜치를 찾을 수 없습니다.")
            baseline = fetch(tree,spec["branch"])
            # Only create the branch if it still does not exist.
            ops.git(tree,"push","--force-with-lease="+target_ref+":","origin",baseline+":"+target_ref)
        head = fetch(tree, branch)
        relative = ".gongbang/deploy/" + env if release else ".github/workflows/delivery-" + env + ".yml"
        contents = head + "\n" if release else delivery.workflow(dict(spec, **rule))
        if release:
            current = ops.git(tree,"show",head+":.github/workflows/delivery-"+env+".yml",allow_failure=True)
            if current.returncode or current.stdout != delivery.workflow(dict(spec,**rule)):
                raise ValueError("이 환경의 배포 규칙 PR을 먼저 병합하세요.")
        current = ops.git(tree,"show",head+":"+relative,allow_failure=True)
        if current.returncode == 0 and current.stdout == contents:
            return {"prUrl":"","message":"선택한 규칙이 배포 브랜치에 적용되어 있습니다."}
        digest = hashlib.sha256((head+relative+contents).encode()).hexdigest()[:16]
        review = "gongbang-rules/"+env+"/"+digest
        ref = "refs/heads/"+review
        # Reusing a review branch is safe only if it still contains precisely
        # the generated one-file change based on this chosen target revision.
        ops.git(tree,"read-tree",head)
        draft = tree/"content"
        draft.write_text(contents)
        blob = ops.git(tree,"hash-object","-w","--",str(draft)).stdout.strip()
        ops.git(tree,"update-index","--add","--cacheinfo","100644",blob,relative)
        git_tree = ops.git(tree,"write-tree").stdout.strip()
        if ops.git(tree,"ls-remote","--heads","origin",ref).stdout.strip():
            existing = fetch(tree, review)
            headers = ops.git(tree, "cat-file", "-p", existing).stdout.partition("\n\n")[0].splitlines()
            if "tree " + git_tree not in headers or [h for h in headers if h.startswith("parent ")] != ["parent " + head]:
                raise ValueError("기존 검토 브랜치의 내용이 변경되었습니다. GitHub에서 확인하세요.")
        else:
            commit = ops.git(tree,"commit-tree",git_tree,"-p",head,"-m",env+" deployment "+("request" if release else "rules")).stdout.strip()
            ops.git(tree,"push","--force-with-lease="+ref+":","origin",commit+":"+ref)
        prs = json.loads(ops.gh("pr","list","--repo",repo,"--base",branch,"--head",review,"--state","open","--json","url,headRepositoryOwner"))
        matching = next((p for p in prs if (p.get("headRepositoryOwner") or {}).get("login","").lower() == repo.split("/")[0].lower()), None)
        url = matching["url"] if matching else ops.gh("pr","create","--repo",repo,"--base",branch,"--head",review,
              "--title",env+(" 수동 배포 요청" if release else " 배포 규칙"),"--body",
              "공방에서 생성한 환경 설정입니다. 변경 내용을 확인한 뒤 병합하세요.")
        return {"prUrl":url,"message":"GitHub에서 PR을 검토하고 병합하세요."}


def handle(action, spec, body):
    env = body.get("environment")
    if spec["mode"] != "new" or env not in ("staging","production"):
        raise ValueError("새 공방 프로젝트의 추가 배포 환경을 선택하세요.")
    environments = dict(spec.get("environments", {}))
    rule = environments.get(env)
    if action == "save-environment":
        rule = settings(spec,body)
        # Reserve an identity before provisioning so retries use exactly the same DB and read key.
        environments[env] = dict(rule, phase="preparing")
        ops.save(spec,environments=environments)
        try:
            delivery.prepare(dict(spec,**rule), ops.workspace(spec))
            result = publish_change(spec,rule, False)
        except Exception as exc:
            reason = str(exc)[:300] if isinstance(exc, ValueError) else "배포 환경의 준비 작업을 완료하지 못했습니다."
            environments[env] = dict(rule, phase="failed", error=reason)
            ops.save(spec,environments=environments)
            raise ValueError(reason) from exc
        environments[env] = dict(rule, phase="prepared", prUrl=result["prUrl"])
        ops.save(spec,environments=environments)
        return result
    if not rule:
        raise ValueError("환경의 배포 규칙을 먼저 준비하세요.")
    profile = dict(spec,**rule)
    if action == "environment-status":
        result = delivery.status(profile)
        result["rulePhase"] = rule.get("phase", "")
        if rule.get("error"):
            result["message"] = rule["error"]
        return result
    if action == "environment-probe":
        return delivery.preview(profile)
    if action == "release-environment" and rule["trigger"] == "manual":
        return publish_change(spec,rule, True)
    raise ValueError("이 환경은 선택한 브랜치에 병합하면 자동으로 배포됩니다.")


def resume(spec):
    """Resume only a saved operation interrupted between reservation and checkpoint."""
    if not any(r.get("phase") == "preparing" for r in spec.get("environments", {}).values()):
        return

    def recover():
        try:
            with ops.lock(spec):
                current = ops.get(spec["name"])
                if not current or current["phase"] != "ready":
                    return
                for rule in list(current.get("environments", {}).values()):
                    if rule.get("phase") == "preparing":
                        try:
                            handle("save-environment", current, rule)
                        except ValueError:
                            # A concrete provisioning failure is persisted by handle.
                            continue
        except ValueError:
            # The other gateway/process already owns this project's operation.
            return

    threading.Thread(target=recover, daemon=True).start()
