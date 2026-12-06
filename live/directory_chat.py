"""Read directory names in the owner's configured Mac development roots."""
from collections import deque
from dataclasses import dataclass
import os
from pathlib import Path
import re
import unicodedata

import agent_permissions as grants
import catalog_live as catalog
import files
import folder_import
import workspace_files


NOUN = r"(?:폴더|디렉터리|디렉토리|folder|directory)"
PLACE = re.compile(r"해당\s*경로|그\s*(?:경로|위치)|거기|그곳|그\s*아래")
LOOK = re.compile(r"있(?:는|을|나|어|지|을까)|찾|확인|검색|살펴|존재|어디|look|check|find",re.I)
LIST = re.compile(r"목록|리스트|어떤|보여|나열|list|뭐가|무엇이",re.I)
NAME = r"([\w-][\w.-]{0,80}?)"
NAMED = [
    re.compile(r"(?<![\w.-])[`'\"“]?" + NAME + r"[`'\"”]?\s*(?:이라는|라는)?\s*" + NOUN,re.I),
    re.compile(NOUN+r"\s+[`'\"“]?"+NAME+r"[`'\"”]?(?:이|가|을|를)?(?=\s|$)",re.I),
    re.compile(r"(?:find|check)\s+(?:the\s+)?"+NOUN+r"\s+"+NAME+r"(?:\s|$)",re.I),
]
GENERIC = {"개발","기존","프로젝트","하위","원본","해당","경로","경로에","그","이","내","현재","아래","하위의",
           "있는","어떤","전체","모든","여기","맥","mac","ssd","developer","project","the"}
SECRET_DIR = re.compile(r"credential|passwd|password|secret|private.?key|keychain|(?:^|[-_.])(?:auth|private|customers?|contacts?|backups?|sessions?)(?:[-_.]|$)|연락처|개인정보|고객명단",re.I)
EXCLUDE = {"library","applications","system","users","documents","downloads","desktop","pictures","music","movies","personal"}
LIMIT = 25000


def visible(name):
    return (workspace_files.allowed(name) and name.casefold() not in EXCLUDE
            and not SECRET_DIR.search(name) and not any(sign in name for sign in ('`','@')))


def intent(question):
    if not isinstance(question,str) or len(question)>2500:
        return None
    if (not re.search(NOUN,question,re.I) and not re.search(r"개발\s*경로|developer\s*경로|해당\s*경로",question,re.I)
            or re.search(r"(?:등록|추가|연결)(?!할)|생성|만들|삭제|이동해|복사|파일\s*목록|https?://",question,re.I)):
        return None
    if LIST.search(question) and not LOOK.search(question):
        return "list",""
    if not LOOK.search(question):
        return None
    names=[]
    for pattern in NAMED:
        for match in pattern.finditer(question):
            value=match[1]
            if (value.casefold() not in GENERIC and not LOOK.search(value) and not LIST.search(value)
                    and value.casefold() not in ("폴더","경로의","해당경로","경로에서","경로에","안에")):
                names.append(value)
        if names:
            break
    if len(set(names))>1:
        return "ambiguous",""
    if names:
        return "find", names[0]
    if LIST.search(question):
        return "list",""
    return "check",""


def paths_in(text):
    # Never expand variables, resolve a symlink, or use a path supplied by an assistant.
    matches=re.findall(r"""[`"'“]((?:/|~/)[^`"'”\n]+)[`"'”]|(?<![\w./~])((?:/|~/)[^\s,`"'”!?()]+)""",text)
    return [a or re.sub(r"(?:에서|에는|에도|에|의)$","",b) for a,b in matches]


def location(question,history,roots):
    terms=paths_in(question)
    if not terms and PLACE.search(question):
        previous=next((body for role,body in reversed(history) if role=="user"),"")
        terms=paths_in(previous)
        filters=question+" "+previous
    else:
        filters=question
    if ".." in Path(question.strip()).parts or re.search(r"(?:^|\s|[`'\"(])\.\./",filters):
        raise ValueError("설정한 개발 루트 안의 경로를 선택해 주세요.")
    if len(set(terms))>1:
        raise ValueError("확인할 개발 폴더 경로 하나를 지정해 주세요.")
    if terms:
        path=Path(terms[0]).expanduser()
        matching=[root for root in roots if path==root or root in path.parents]
        if not matching:
            raise ValueError("이 경로는 설정된 Mac 개발 루트에 속하지 않습니다.")
        base=max(matching,key=lambda entry:len(entry.parts))
        if any(not visible(part) for part in path.relative_to(base).parts):
            raise ValueError("일반 프로젝트 개발 폴더를 선택해 주세요.")
        return [path]
    if re.search(r"(?<!\w)ssd|외장",filters,re.I):
        return [root for root in roots if Path("/Volumes") in root.parents or any(part.casefold()=="ssd" for part in root.parts)]
    return roots


def display(path,roots):
    if Path("/Volumes") in path.parents:
        return str(path)
    home=Path.home()
    if path.is_relative_to(home):
        return "~/"+str(path.relative_to(home))
    root=max((r for r in roots if path.is_relative_to(r)),key=lambda p:len(p.parts))
    return f"루트 {roots.index(root)+1} ({root.name})"+("/"+str(path.relative_to(root)) if path!=root else "")


@dataclass
class Result:
    found: list
    partial: bool=False


def scan(bases,operation,name):
    result=Result([])
    folded=unicodedata.normalize("NFC",name).casefold()
    pending=deque((base,0) for base in bases)
    budget=LIMIT
    for_depth=None
    while pending:
        directory,depth=pending.popleft()
        if for_depth is not None and depth>for_depth:
            break
        try:
            with files.directory_fd(directory) as fd:
                if operation=="check" or (operation=="find" and folded==unicodedata.normalize("NFC",directory.name).casefold()):
                    result.found.append(directory)
                    continue
                if depth and not workspace_files.regular_dir(fd):
                    continue
                with os.scandir(fd) as entries:
                    for entry in entries:
                        budget-=1
                        if budget<0:
                            result.partial=True
                            return result
                        if not visible(entry.name) or not entry.is_dir(follow_symlinks=False):
                            continue
                        path=directory/entry.name
                        if operation=="list" or unicodedata.normalize("NFC",entry.name).casefold()==folded:
                            result.found.append(path)
                            if operation=="find":
                                for_depth=depth
                            if len(result.found)>=100:
                                result.partial=True
                                return result
                        elif operation=="find" and depth<3 and for_depth is None:
                            pending.append((path,depth+1))
        except OSError:
            result.partial=True
    return result


def handle(kind,question,history=(),*,screen=None,role=None,actor=None,index=None):
    parsed=intent(question)
    if not parsed:
        return None
    operation,name=parsed
    with catalog.database() as con:
        if kind=="manager":
            if actor:
                delegation=grants.require_permission("manager.delegate",agent_id=grants.REPRESENTATIVE,con=con)
                grants.require_permission("folder.find",agent_id=grants.REPRESENTATIVE,con=con)
                ident=actor["id"]
                screen=actor["screen"]
                grants.require_permission("project.consult",agent_id=ident,screen=screen,index=index,con=con)
                who,engine=actor["name"],actor["engine"]
            else:
                from manager_room import MANAGER, MANAGER_ENGINE
                ident=grants.REPRESENTATIVE
                who,engine=MANAGER,MANAGER_ENGINE
        elif kind=="screen":
            ident=catalog.system_agents(con)[screen]
            grants.require_permission("screen.consult",agent_id=ident,screen=screen,con=con)
            agent=catalog.get(con,"agents",ident)
            who,engine=agent["name"],agent["engine"]
        else:
            ident=grants.personal_actor(role)
            agent=catalog.get(con,"agents",ident)
            if agent:
                grants.require_permission("chat.reply",agent_id=ident,con=con)
            who,engine=(agent["name"],agent["engine"]) if agent else (role,"Codex CLI")
        revision=grants.require_permission("folder.find",agent_id=ident,screen=screen,index=index,con=con)
    def reply(text):
        return {"agent":who,"engine":engine,"text":text}
    if operation=="ambiguous":
        return reply("찾을 프로젝트 폴더 이름 하나를 지정해 주세요.")
    if name and not visible(name):
        raise ValueError("일반 프로젝트 개발 폴더 이름을 지정해 주세요.")
    roots=folder_import.roots()
    bases=location(question,history,roots)
    if not bases:
        return reply("요청한 위치에 연결된 Mac 개발 루트가 없습니다.")
    if operation=="check" and not (paths_in(question) or PLACE.search(question)):
        return reply("확인할 폴더 이름이나 설정한 개발 루트 아래의 경로를 알려 주세요.")
    result=scan(bases,operation,name)
    with catalog.database() as con:
        if grants.require_permission("folder.find",agent_id=ident,screen=screen,index=index,con=con)!=revision:
            raise ValueError("담당 권한이 변경되었습니다. 폴더 확인을 다시 요청해 주세요.")
        if kind=="manager" and actor:
            if grants.require_permission("manager.delegate",agent_id=grants.REPRESENTATIVE,con=con)!=delegation:
                raise ValueError("공방 대표의 권한이 변경되었습니다. 폴더 확인을 다시 요청해 주세요.")
    if result.found:
        verb="하위 폴더" if operation=="list" else "확인한 폴더"
        entries=sorted({display(path,roots) for path in result.found})
        text=verb+f" {len(entries)}개\n\n"+"\n".join("- `"+p+"`" for p in entries)
    else:
        text="확인한 범위에 해당하는 폴더가 없습니다."
    if operation=="find":
        text+="\n\n최대 네 단계까지 찾고, 이름이 일치하는 가장 가까운 단계의 결과를 표시합니다."
    if result.partial:
        text+="\n\n접근할 수 없는 폴더가 있거나 조회 한도에 도달해 일부만 확인했습니다."
    return reply(text)
