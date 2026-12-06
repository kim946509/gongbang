"""Private GitHub promotion and host provisioning for managed Gongbang projects."""
import json
import re
import subprocess
import sys
from pathlib import Path


def normalize(spec):
    if not isinstance(spec, dict):
        raise ValueError("프로젝트 배포 설정을 확인하세요.")
    data = {key: spec.get(key) for key in ("name", "repository", "target", "branch", "framework", "resource")}
    cache = spec.get("cache", "none")
    if cache not in ("none", "redis") or (cache == "redis" and
            (data["framework"] == "web" or spec.get("mode") == "import")):
        raise ValueError("Redis는 새 서버 프로젝트의 자원으로 선택하세요.")
    if cache == "redis":
        data["cache"] = cache
    patterns = {"name": r"[\w-][\w.-]{0,63}", "repository": r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}",
                "branch": r"[A-Za-z0-9][A-Za-z0-9_./-]{0,99}"}
    for key, pattern in patterns.items():
        if not isinstance(data[key], str) or not re.fullmatch(pattern, data[key]):
            raise ValueError("프로젝트, 저장소 또는 브랜치 이름을 확인하세요.")
    environment = spec.get("environment")
    if environment is not None:
        if environment not in ("staging", "production"):
            raise ValueError("추가 배포 환경을 확인하세요.")
        data["environment"] = environment
    branch = data["branch"]
    if (data["target"] not in ("mac", "mini") or data["framework"] not in ("spring", "node", "python", "web")
            or data["resource"] not in ("none", "postgres") or branch.startswith("gongbang-delivery")
            or ".." in branch or any(not part or part.startswith(".") or part.endswith((".", ".lock"))
                                     for part in branch.split("/"))
            or data["repository"].split("/")[1] in (".", "..")):
        raise ValueError("배포 대상, 브랜치 또는 리소스를 확인하세요.")
    return data


def _host(target, action, spec):
    if target not in ("mac", "mini"):
        raise ValueError("배포 호스트를 확인하세요.")
    src = Path(__file__).with_name("delivery_host.py").read_text()
    # Only a fixed loader travels in SSH command arguments. Spec and helper
    # source use stdin; the host retains its private key and database passwords.
    loader = ("import json,sys; p=json.load(sys.stdin); n={'__name__':'delivery_rpc'};"
              "exec(p['source'],n); print(json.dumps(n['request'](p['action'],p['spec'],p['source'])))")
    if target == "mac":
        args = [sys.executable, "-I", "-c", loader]
    else:
        import shlex
        from installation_settings import mini_alias
        alias=mini_alias()
        if not alias:
            raise ValueError("원격 호스트의 SSH 별칭을 설정하세요.")
        args = ["ssh", "-oBatchMode=yes", "-oConnectTimeout=6", "--", alias,
                shlex.join(["python3", "-I", "-c", loader])]
    proc = subprocess.run(args, input=json.dumps(dict(source=src, action=action, spec=spec)),
                          text=True, capture_output=True, timeout=250 if action == "prepare" else 24)
    if proc.returncode:
        raise ValueError("배포 호스트에 연결할 수 없습니다. Python, SSH 및 Docker를 확인하세요.")
    result = json.loads(proc.stdout)
    if "error" in result:
        raise ValueError(result["error"])
    return result


def _gh(repo, payload=None):
    args = ["gh", "api", "--hostname", "github.com", "repos/" + repo + "/keys"]
    if payload is None:
        args += ["--paginate", "--slurp"]
    else:
        args += ["--method", "POST", "--input", "-"]
    p = subprocess.run(args, input=json.dumps(payload) if payload else None, capture_output=True,
                       text=True, timeout=40)
    if p.returncode:
        raise ValueError("GitHub 저장소의 읽기 전용 배포 키를 확인할 수 없습니다. 저장소 관리자 권한을 확인하세요.")
    return json.loads(p.stdout)


def prepare(spec, workdir):
    data = normalize(spec)
    repo = data["repository"]
    if spec.get("repoId"):
        current = subprocess.run(["gh", "api", "--hostname", "github.com", "repos/" + repo, "--jq", ".id"],
                                 capture_output=True, text=True, timeout=30)
        if current.returncode or current.stdout.strip() != str(spec["repoId"]):
            raise ValueError("등록한 GitHub 저장소의 식별자를 확인할 수 없습니다.")
    keys = [key for page in _gh(repo) for key in page]
    prepared = _host(data["target"], "prepare", data)
    public = prepared.pop("publicKey")
    title = "Gongbang " + data["target"] + " " + prepared["id"]
    # The list can predate a concurrent provisioning attempt. Reconcile a
    # duplicate-key API failure against GitHub's actual final state.
    def exists(rows):
        return any(k["key"].split()[:2] == public.split()[:2] and k.get("read_only") is True for k in rows)
    if not exists(keys):
        try:
            _gh(repo, {"title": title, "key": public, "read_only": True})
        except ValueError:
            if not exists([k for page in _gh(repo) for k in page]):
                raise
    return prepared


def status(spec):
    data = normalize(spec)
    return _host(data["target"], "status", data)


def resources(host):
    return _host(host, "resources", {"target": host})


def preview(spec):
    data = normalize(spec)
    return _host(data["target"], "preview", data)


def workflow(spec):
    data = normalize(spec)
    doc = """name: Delivery
on:
  pull_request:
    branches: [__BRANCH__]
  push:
    branches: [__BRANCH__]
  workflow_dispatch:
permissions:
  contents: read
concurrency:
  group: delivery-${{ github.ref }}
  cancel-in-progress: true
jobs:
  build:
    name: Test and build
    runs-on: __RUNNER__
    timeout-minutes: 35
    outputs:
      image: ${{ steps.image.outputs.id }}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
        with:
          persist-credentials: false
      - run: docker build --target test .
      - id: image
        run: |
          docker build --target runtime --iidfile "$RUNNER_TEMP/image-id" .
          echo "id=$(cat "$RUNNER_TEMP/image-id")" >> "$GITHUB_OUTPUT"
  promote:
    name: Promote verified commit
    needs: build
    if: github.event_name != 'pull_request' && github.ref == __REF__
    runs-on: ubuntu-24.04
    permissions:
      contents: write
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
      - name: Publish promotion manifest
        env:
          IMAGE_ID: ${{ needs.build.outputs.image }}
        run: |
          set -euo pipefail
          ref=refs/heads/gongbang-delivery
          previous=$(git ls-remote --heads origin "$ref" | cut -f1)
          if test -n "$previous"; then
            git fetch --no-tags --depth=1 origin "$ref"
            test "$(git rev-parse FETCH_HEAD)" = "$previous" || exit 0
            test "$(git ls-tree --name-only "$previous")" = promotion.json
            old_run=$(git show "$previous:promotion.json" | jq -er 'select(.version == 1) | .run | strings | select(test("^[1-9][0-9]{0,18}$"))')
            test "$old_run" -le "$GITHUB_RUN_ID" || exit 0
          fi
          test "$(git ls-remote origin "$GITHUB_REF" | cut -f1)" = "$GITHUB_SHA" || exit 0
          jq -n --arg revision "$GITHUB_SHA" --arg image "$IMAGE_ID" --arg run "$GITHUB_RUN_ID" \\
            '{version:1, revision:$revision, image:$image, run:$run}' > "$RUNNER_TEMP/promotion.json"
          blob=$(git hash-object -w "$RUNNER_TEMP/promotion.json")
          tree=$(printf '100644 blob %s\\tpromotion.json\\n' "$blob" | git mktree)
          commit=$(git -c user.name=github-actions -c user.email=github-actions@users.noreply.github.com commit-tree "$tree" -m "Promote $GITHUB_SHA")
          git push --force-with-lease="$ref:$previous" origin "$commit:$ref"
"""
    if "environment" in data:
        env = data["environment"]
        from deployment_rules import filters
        patterns = filters(spec.get("paths", []))
        if spec.get("trigger") == "manual":
            patterns = [".gongbang/deploy/" + env]
            doc = doc.replace("      contents: write", "      contents: write\n      pull-requests: read")
            doc = doc.replace('          IMAGE_ID:', '          GH_TOKEN: ${{ github.token }}\n          IMAGE_ID:')
            guard = """          gh api "repos/$GITHUB_REPOSITORY/commits/$GITHUB_SHA/pulls" > "$RUNNER_TEMP/pulls.json"
          jq -e --arg sha "$GITHUB_SHA" --arg branch "$GITHUB_REF_NAME" --arg repo "$GITHUB_REPOSITORY" \\
            'any(.[]; .merged_at != null and .merge_commit_sha == $sha and .base.ref == $branch and .head.repo.full_name == $repo and (.head.ref | startswith("gongbang-rules/__ENV__/")))' "$RUNNER_TEMP/pulls.json" > /dev/null
          git fetch --no-tags --depth=2 origin "$GITHUB_SHA"
          base=$(git rev-parse "$GITHUB_SHA^1")
          marker=.gongbang/deploy/__ENV__
          test "$(git diff --name-only "$base" "$GITHUB_SHA")" = "$marker"
          test "$(git show "$GITHUB_SHA:$marker")" = "$base"
"""
            doc = doc.replace("          jq -n --arg revision", guard.replace("__ENV__", env) + "          jq -n --arg revision")
        # Dispatch would bypass either the path filter or a reviewed manual-release marker.
        push_paths = ("    paths: " + json.dumps(patterns) + "\n") if patterns else ""
        doc = doc.replace("  workflow_dispatch:\n", push_paths)
        doc = doc.replace("github.event_name != 'pull_request'", "github.event_name == 'push'")
        doc = doc.replace("name: Delivery", "name: Delivery " + env).replace("group: delivery-", "group: delivery-" + env + "-")
        doc = doc.replace("refs/heads/gongbang-delivery", "refs/heads/gongbang-delivery-" + env)
    return (doc.replace("__RUNNER__", "ubuntu-24.04-arm" if data["target"] == "mac" else "ubuntu-24.04")
            .replace("__BRANCH__", json.dumps(data["branch"])).replace("__REF__", "'refs/heads/" + data["branch"] + "'"))
