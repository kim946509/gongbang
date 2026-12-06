"""Execute the agent bound to the active screen using the owner's local CLI."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from catalog_live import chat_problem, database, engine_status, get, system_agents
from agent_permissions import require_permission
from agent_security import AGENT_SECURITY_RULES
from model_input import checked_model_input


def codex_tool_limits(web=False):
    """For prompt-only exec in a fresh cwd, with --ignore-user-config and --ignore-rules."""
    disabled = ("shell_tool", "unified_exec", "apps", "plugins", "multi_agent", "multi_agent_v2",
                "view_image", "computer_use", "image_generation", "browser_use", "browser_use_external",
                "in_app_browser", "code_mode", "skill_search", "hooks", "memories")
    return [arg for feature in disabled for arg in ("--disable", feature)] + [
        # Native web search is dispatched through the CLI's isolated tool host.
        "--enable" if web else "--disable", "code_mode_host",
        "--enable", "skip_host_skill_discovery", "-c", "agents.enabled=false",
        "-c", "skills.include_instructions=false", "-c", "project_doc_max_bytes=0",
        "-c", "mcp_servers={}", "-c", 'approval_policy="never"',
        "-c", 'default_permissions="gongbang_chat"',
        "-c", 'permissions.gongbang_chat.filesystem={":workspace_roots"="read",":minimal"="read"}',
        "-c", 'web_search="live"' if web else 'web_search="disabled"']


def codex_reply(prompt, env):
    prompt = checked_model_input(prompt)
    with tempfile.TemporaryDirectory(prefix="gongbang-chat-") as temp:
        output = Path(temp) / "answer"
        args = ["codex", "exec", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check",
                "--ephemeral", *codex_tool_limits(), "-o", str(output), "-"]
        proc = subprocess.run(args, input=prompt, cwd=temp, env=env, text=True, capture_output=True, timeout=150)
        if proc.returncode or not output.is_file():
            raise ValueError("Codex 응답에 실패했습니다. 서버의 CLI 로그인을 확인하세요.")
        answer = output.read_text().strip()
        if not answer:
            raise ValueError("에이전트가 빈 응답을 반환했습니다.")
        return answer


def hermes_result(stdout):
    for line in stdout.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get("type") in ("tool_use", "tool_result"):
            break
        if record.get("type") == "result" and record.get("exit_code") == 0 and isinstance(record.get("text"), str):
            return record["text"]
    raise ValueError("Hermes에서 일반 대화 응답을 확인하지 못했습니다.")


def routed_reply(engine, agent, screen_route, provider, auth, env, prompt):
    if engine == "Codex CLI":
        return codex_reply(prompt, env)
    with tempfile.TemporaryDirectory() as temp:
        if engine=="Hermes":
            route = screen_route or {}
            if route.get("home"):
                env["HERMES_HOME"] = route["home"]
            args=[route.get("executable","hermes")]+(["-p",agent["runnerProfile"]] if agent["runnerProfile"] else [])+["chat","--source","tool","--oneshot","--ignore-rules","--toolsets","","--format","stream-json","--query-file","-","-Q"]
            if auth.get("method") == "env":
                args.extend(["--provider", "openai-api" if provider == "OpenAI" else "anthropic"])
            elif screen_route:
                args.extend(["--provider", screen_route["provider"], "--model", screen_route["model"]])
        elif engine=="Claude Code":
            args=["claude","-p","--safe-mode","--tools","","--strict-mcp-config","--mcp-config",
                  '{"mcpServers":{}}',"--no-session-persistence"]
        else:
            raise ValueError("이 실행기의 대화 연결은 아직 지원되지 않습니다.")
        proc=subprocess.run(args,input=checked_model_input(prompt),cwd=temp,env=env,text=True,capture_output=True,timeout=150)
        if proc.returncode:
            if engine == "Hermes" and "not supported when using Codex" in (proc.stdout + proc.stderr):
                raise ValueError("Hermes 모델을 현재 ChatGPT 로그인으로 사용할 수 없습니다. 모델과 인증 제공자를 확인하세요.")
            raise ValueError(engine+" 실행에 실패했습니다. 실행기 인증과 프로필을 확인하세요.")
        answer=hermes_result(proc.stdout) if engine=="Hermes" else proc.stdout
        if not answer.strip():
            raise ValueError("에이전트가 빈 응답을 반환했습니다.")
        return answer.strip()


def codex_room_binding(binding, env, *, web=False):
    home = Path(env.get("CODEX_HOME") or Path(env.get("HOME") or Path.home())/".codex")
    identity = env.get("CODEX_API_KEY")
    if not identity and (home / "auth.json").is_file():
        credentials = json.loads((home / "auth.json").read_text())
        identity = (credentials.get("tokens") or {}).get("account_id") or credentials.get("OPENAI_API_KEY")
    auth_id = hashlib.sha256(identity.encode()).hexdigest() if identity else None
    return [binding, str(home), auth_id, codex_tool_limits(web=web), AGENT_SECURITY_RULES]


def codex_room_reply(room, binding, history, build_prompt, env, *, followup=None, context="",
                     allow_web=False):
    from codex_session import run_session
    def invoke(prompt, folder, ident):
        if allow_web:
            return run_session(prompt, env, folder, ident, web=True, require_search=False)
        return run_session(prompt, env, folder, ident)
    # When a personal room gains search, seed its fresh runner from that same role and account.
    previous = codex_room_binding(binding,env) if allow_web else None
    return room.reply("Codex CLI", codex_room_binding(binding,env,web=allow_web), history, build_prompt, invoke,
                      followup=followup, context=context, previous_binding=previous)


def _project_identity(project):
    if not project or not project.startswith("mac/"):
        return project
    import project_groups as groups
    import project_ops
    name = project.split("/",1)[1]
    with groups.database() as con:
        row = con.execute("SELECT group_name FROM members WHERE member_key=?", (groups.key(name),)).fetchone()
        group = groups.group(con, row[0] if row else name)
    spec = project_ops.get(name) or {}
    return [project, group and group["revision"], spec.get("claim"), spec.get("repository")]


def ask(screen, question, context, history, agent_id=None, *, data_only=False, project=None, room=None):
    if not isinstance(question,str) or not question.strip() or len(question)>10000:
        raise ValueError("질문은 1~10000자로 입력하세요.")
    if not isinstance(context,str) or len(context)>40000:
        raise ValueError("화면 자료의 크기를 줄여주세요.")
    with database() as con:
        if screen and agent_id:
            raise ValueError("화면 담당은 시스템 에이전트로 고정됩니다.")
        ident = system_agents(con).get(screen) if screen else agent_id
        agent=get(con,"agents",ident)
        if not screen and agent and (ident in system_agents(con).values()):
            raise ValueError("개인 작업실에 등록한 대화 에이전트를 선택하세요.")
        if not agent:
            raise ValueError("화면 또는 개인 대화 에이전트를 찾을 수 없습니다.")
        revision = require_permission("screen.consult" if screen else "chat.reply",
                                      screen=screen or None, agent_id=ident, con=con)
        account=get(con,"settings","account")
        screen_route = None
        if screen and agent["engine"] == "Hermes" and not agent["runnerProfile"] and not agent["credential"]:
            screen_route = get(con, "settings", "system_hermes_route")
    problem = chat_problem(agent, account["providers"], engine_status())
    if problem:
        raise ValueError(agent["engine"] + " · " + problem)
    engine=agent["engine"]
    runtime_vars = {"Codex CLI": ("CODEX_HOME", "CODEX_API_KEY"),
                    "Claude Code": ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY"),
                    "Hermes": ("HERMES_HOME",)}
    env = {key: os.environ[key] for key in ("HOME", "PATH", "TMPDIR", "LANG", "LC_ALL", *runtime_vars.get(engine, ()))
           if key in os.environ}
    provider=agent["credential"]
    auth=account["providers"].get(provider,{})
    if auth.get("method")=="env":
        variable = "OPENAI_API_KEY" if provider == "OpenAI" else "ANTHROPIC_API_KEY"
        if engine == "Codex CLI":
            variable = "CODEX_API_KEY"
        env[variable] = os.environ[auth["ref"]]
    review_duty = {}
    if not data_only:
        from agent_permissions import COMMON_OPERATIONS, has_permission, SCREEN_ACTIONS, OPERATIONS
        actions=[OPERATIONS[op][0] for op in (*COMMON_OPERATIONS,*SCREEN_ACTIONS.get(screen,())) if has_permission(op,screen=screen or None,agent_id=ident)]
        review_duty={"채팅에서 연결된 작업":actions, "응답 방식":"질문에는 바로 답하세요. 연결된 작업에 필요한 이름이나 정보가 빠졌으면 그 항목만 물으세요. 실제 작업 결과를 받은 경우에만 완료로 안내하세요. 화면 개선을 요청했을 때만 개선안을 제시하세요."}
    def build_prompt(seed):
        return checked_model_input(json.dumps({**review_duty,"보안 기준":AGENT_SECURITY_RULES,"역할":agent["duty"],"화면 자료":context,
                       "프로젝트":project,"이전 대화":seed[-8:],"질문":question},ensure_ascii=False))

    def followup(changed):
        if not changed:
            return checked_model_input(question)
        return checked_model_input(json.dumps({"현재 화면 자료":context,"질문":question},ensure_ascii=False))

    prompt = build_prompt(history if room is None else [])
    def reply(text):
        return routed_reply(engine, agent, screen_route, provider, auth, env, text)

    hermes = None
    if (room is not None or data_only) and engine == "Hermes":
        from hermes_session import prepare_session
        hermes = prepare_session(env, agent=agent, screen_route=screen_route, provider=provider, auth=auth)

    def ephemeral_hermes(text):
        with tempfile.TemporaryDirectory(prefix="gongbang-hermes-turn-") as folder:
            answer, _ = hermes[1](text, Path(folder), None)
            return answer

    if room is not None and engine in ("Codex CLI","Hermes"):
        binding = [ident, screen, agent["duty"], agent["runnerProfile"], provider, auth,
                   agent.get("write"), _project_identity(project), AGENT_SECURITY_RULES]
        if review_duty:
            binding.append(review_duty)
        if data_only:
            binding.append({"dataOnly": True})
        if revision:
            binding.append({"permissionRevision": revision})
    if hermes and room is not None:
        route_binding, invoke = hermes
        answer = room.reply(engine, [binding, route_binding], history, build_prompt, invoke,
                            followup=followup, context=context)
    elif room is not None and engine == "Codex CLI":
        answer = codex_room_reply(room,binding,history,build_prompt,env,followup=followup,context=context)
    else:
        answer = (ephemeral_hermes if hermes else reply)(build_prompt(history) if room is not None else prompt)
    return {"text":answer,"agent":agent["name"],"engine":engine}

