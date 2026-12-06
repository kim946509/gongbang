"""Owner-confirmed registration of an existing Mac development directory."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import unicodedata

import agent_permissions
import catalog_live as catalog
import folder_import
import project_groups as groups


IGNORE = {'node_modules', 'vendor', 'target', 'build', 'dist', 'Pods', 'DerivedData', '__pycache__', 'venv'}
SCREEN = '프로젝트'
TTL = 1800
LIMIT = 25000


def _candidate(path):
    if any(unicodedata.category(c) == "Cc" for c in str(path)):
        raise ValueError("프로젝트의 원본 폴더 경로를 확인해 주세요.")
    directory = Path(path)
    roots = folder_import.roots()
    root = next((base for base in roots if base in directory.parents),None)
    error = '허용된 개발 경로 아래의 실제 프로젝트 폴더를 선택해 주세요.'
    if not root or directory in roots:
        raise ValueError(error)
    parts = directory.relative_to(root).parts
    if any(part.startswith('.') or part in IGNORE for part in parts):
        raise ValueError(error)
    flags = os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    fd = os.open(root,flags)
    try:
        for part in parts:
            try:
                child = os.open(part,flags,dir_fd=fd)
            except OSError:
                raise ValueError(error) from None
            os.close(fd)
            fd = child
        stat = os.fstat(fd)
    finally:
        os.close(fd)
    name = re.sub(r'\s+', '-', unicodedata.normalize('NFC', directory.name))
    groups.key(name)
    return dict(name=name, directory=str(directory), device=str(stat.st_dev), inode=str(stat.st_ino))


def find_candidates(query, *, ssd=False):
    """Read directory names only, within the server's configured development roots."""
    if not isinstance(query, str) or not 0 < len(query) <= 2048 or any(ord(c)<32 for c in query):
        raise ValueError('프로젝트 폴더 이름이나 절대 경로를 확인해 주세요.')
    if '/' in query:
        if not query.startswith(('/', '~/')) or '..' in Path(query).parts:
            raise ValueError('허용된 개발 경로 아래의 절대 경로를 입력해 주세요.')
        return [_candidate(Path(query).expanduser())]
    groups.key(re.sub(r'\s+', '-', query))
    wanted = unicodedata.normalize('NFC', query).casefold()
    found = {}
    remaining = LIMIT
    def walk(directory, fd, depth, max_depth):
        nonlocal remaining
        with os.scandir(fd) as entries:
            for entry in entries:
                remaining -= 1
                if remaining < 0:
                    raise ValueError('검색 범위가 큽니다. 프로젝트의 절대 경로를 알려 주세요.')
                if (entry.name.startswith('.') or entry.name in IGNORE or
                        not entry.is_dir(follow_symlinks=False)):
                    continue
                path = directory / entry.name
                if unicodedata.normalize('NFC', entry.name).casefold() == wanted:
                    try:
                        found[str(path)] = _candidate(path)
                    except (ValueError, FileNotFoundError, PermissionError):
                        continue
                    if len(found)>8:
                        raise ValueError('동일한 폴더가 여러 곳에 있습니다. 절대 경로를 알려 주세요.')
                elif depth < max_depth:
                    try:
                        child = os.open(entry.name, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW, dir_fd=fd)
                    except OSError:
                        continue
                    try:
                        # Repositories are projects, not containers of unrelated projects.
                        try:
                            os.stat('.git', dir_fd=child, follow_symlinks=False)
                        except FileNotFoundError:
                            walk(path, child, depth + 1, max_depth)
                    except (PermissionError, FileNotFoundError):
                        pass
                    finally:
                        os.close(child)
    bases = [root for root in folder_import.roots() if not ssd or
             (Path('/Volumes') in root.parents or any(part.casefold()=='ssd' for part in root.parts))]
    # Prefer projects directly under a development root. Search category folders
    # only if all direct lookups miss; an explicit path can select a nested twin.
    for max_depth in (1, 2, 4):
        for base in bases:
            try:
                fd = os.open(base, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            except OSError:
                continue
            try:
                walk(base, fd, 1, max_depth)
            except (PermissionError, FileNotFoundError):
                pass
            finally:
                os.close(fd)
        if found:
            break
    return [found[path] for path in sorted(found)]


def contextual_candidates(query, question, history, ssd):
    # “해당 경로” refers to a location the owner named in this room.
    if "/" not in query and re.search(r"(?:해당|그|이)\s*경로|거기",question):
        import directory_chat
        roots=folder_import.roots()
        locations=directory_chat.location(question,history,roots)
        if locations!=roots:
            hits=directory_chat.scan(locations,"find",query)
            if hits.partial and not hits.found:
                raise ValueError("지정한 개발 경로를 모두 확인할 수 없습니다. 원본 폴더를 확인해 주세요.")
            return [_candidate(path) for path in hits.found]
    return find_candidates(query,ssd=ssd)


def registered_name(candidate):
    """Match the registered original even if the owner chose a different project name."""
    with groups.database() as con:
        row = con.execute("""SELECT w.primary_name,w.directory,l.device,l.inode
            FROM workspaces w JOIN local_roots l USING(primary_name)
            WHERE w.directory=? OR (l.device=? AND l.inode=?)
            ORDER BY (w.directory=?) DESC LIMIT 1""",
            (candidate['directory'],candidate['device'],candidate['inode'],candidate['directory'])).fetchone()
    if row is None:
        return None
    if row['directory']!=candidate['directory']:
        # Alternate spelling on case-insensitive macOS volumes must still resolve
        # to the same live root before we report a current registration.
        try:
            bound = _candidate(row['directory'])
        except (ValueError,OSError):
            return None
        if (bound['device'],bound['inode'])!=(candidate['device'],candidate['inode']):
            return None
    if (row['device'],row['inode']) != (candidate['device'],candidate['inode']):
        raise ValueError('등록한 원본 폴더가 바뀌었습니다. 작업 경로를 다시 확인해 주세요.')
    return row['primary_name']


def register_candidate(candidate):
    actual = _candidate(candidate['directory'])
    if actual != candidate:
        raise ValueError('확인한 원본 폴더가 바뀌었습니다. 다시 찾아 주세요.')
    name, directory = actual['name'], actual['directory']
    existing = registered_name(actual)
    if existing is not None:
        return dict(name=existing,directory=directory,created=False)
    groups.save(name, {'revision':0, 'title':Path(directory).name, 'directory':directory}, local=True,
                expected_identity=(actual['device'],actual['inode']))
    return dict(name=name,directory=directory,created=True)


# Match an owner command as a whole sentence. Quotes in a document or model text
# never reach this parser. In particular, negations and embedded instructions
# must not be interpreted as approval of an earlier proposal.
END = r'(?:해\s*(?:줘요?|주세요|주실래요)|해주세요|해줄래|해줘|하자|하라고|하고\s*싶어(?:요)?|해|줘요?|주세요|자)?'
ACTION = r'(?:추가|등록|연결|찾아|찾기|찾아봐|검색)' + END
ITEM = r'(?P<item>`[^`\n]+`|"[^"\n]+"|\'[^\'\n]+\'|[^\s`"\']+)'
COMMANDS = [re.compile(pattern, re.I) for pattern in (
    rf'{ITEM}(?:을|를)\s+(?:공방\s*)?프로젝트(?:로|에)?\s*{ACTION}',
    rf'(?:기존\s+)?{ITEM}\s+(?:프로젝트|원본\s*폴더|폴더)(?:를|을|로|으로|에)?\s*{ACTION}',
    rf'(?:기존\s+)?(?:프로젝트|원본\s*폴더|폴더)(?:로|에|를)?\s+{ITEM}\s+{ACTION}',
    rf'(?P<item>/[^\s]+|~/[^\s]+)\s+{ACTION}',
    rf'(?:register|find|add)\s+(?:the\s+)?project\s+{ITEM}',
)]
YES = re.compile(r'(?:(?:응|네|예|좋아|그래|확인|yes|ok)[,\s]*)?(?:(?:그걸|이걸|그거|이거|그\s*(?:폴더|프로젝트)(?:를)?|이\s*폴더(?:를)?)\s*)?(?:(?:공방\s*)?프로젝트(?:로|에)?\s*)?(?:등록|추가|연결)'+END, re.I)
LOCATION = re.compile(r'(?:이미\s*)?(?:내\s*)?(?:맥(?:의|에)?\s*)?(?:ssd|developer|개발)(?:\s*(?:개발\s*)?폴더)?(?:\s*(?:내|안|아래))?\s*(?:에|에서)?\s*(?:있(?:어(?:요)?|을\s*거(?:야|예요)|습니다)|찾아\s*(?:봐|줘|주세요))?', re.I)
CANCEL = {'취소','취소해줘','취소해 줘','아니','아니요','그만','cancel','no'}


ACK_SUFFIX = re.compile(r'실행\s*권한\s*줄게[.!]?\s*(?:(?:너가|네가)\s*그걸\s*하는\s*역할인데\s*권한이\s*없으면\s*어떡해)?[.!?]?')


def parse(question, active=False):
    value = question.strip().strip('.!?。').strip()
    if not value:
        return None
    if value.lower() in CANCEL and active:
        return 'cancel', '', False
    approval, _, suffix = value.partition('. ')
    if ((not suffix or ACK_SUFFIX.fullmatch(suffix)) and YES.fullmatch(approval) and
            (active or re.search(r'그걸|이걸|그거|이거|그\s*폴더|이\s*폴더', approval)) or
            active and value.lower() in {'응','네','예','그래','좋아','확인','yes','ok'}):
        return 'confirm', '', False
    # A conversational location hint can supply the target even if an older
    # version of the project chat asked for a path without creating a proposal.
    hint = re.fullmatch(r"(?:(?:이름은?\s*)?(?:적절히|적절하게|알아서)\s*(?:이름\s*)?(?:지어\s*)?(?:주고|줘)[,. ]*)?"
                        r"(?:연결할|등록할|추가할)\s*(?:기존\s*)?([\w.-]+?)\s*폴더(?:가|는)?\s*"
                        r"(?:있을\s*거(?:야|예요)|있어(?:요)?|찾아\s*줘)(?:[. ,]+(?:해당|그)\s*경로에)?", value, re.I)
    if hint:
        return "find",hint[1],False
    if active and LOCATION.fullmatch(value):
        return 'location', '', 'ssd' in value.lower()
    ssd = False
    # A trailing location sentence narrows the search without contributing a target.
    parts = re.split(r'[.!?](?:\s+|(?=이미))|\n+', value, maxsplit=1)
    if len(parts)==2 and LOCATION.fullmatch(parts[1].strip()):
        value = parts[0].strip()
        ssd = 'ssd' in parts[1].lower()
    if re.fullmatch(r'(?:기존\s*)?프로젝트(?:를|로)?\s*'+ACTION, value):
        return 'ask', '', False
    for command in COMMANDS:
        match = command.fullmatch(value)
        if match:
            item = match['item'].strip('`"\'')
            if item in {'이','그','그걸','그거','이걸','이거','새','기존','새로운','프로젝트'}:
                return None
            return 'find', item, ssd
    if active and value.startswith(('/', '~/', '`/', '"/')):
        return 'find', value.strip('`"'), False
    if active and re.fullmatch(r'[1-8](?:번)?', value):
        return 'select', int(value[0])-1, False
    return None


def _prior_owner_target(history):
    # Old replies, model-supplied paths and client context are not evidence.
    # Only the immediately preceding owner exchange can identify a candidate.
    recent = [body for role,body in reversed(history) if role=='user']
    if recent and (parse(recent[0]) or (None,))[0]=='confirm':
        recent.pop(0)
    ssd = False
    if recent:
        location = parse(recent[0], active=True)
        if location and location[0]=='location':
            ssd = location[2]
            recent.pop(0)
    target = parse(recent[0]) if recent else None
    if target and target[0]=='find':
        return ('find',target[1],ssd or target[2])
    return None


def handle(kind, session, request_id, question, *, before_handle=None, history=()):
    """Route an authenticated owner's original turn. Return a finished chat reply or None."""
    if kind not in ('screen', 'manager') or not all(isinstance(v,str) and v for v in (session,request_id,question)):
        raise ValueError('프로젝트 등록 대화를 확인해 주세요.')
    data = groups.ops.data_dir()
    if not (data/'project-registration.sqlite').exists() and not parse(question):
        return None
    data.mkdir(mode=0o700,parents=True,exist_ok=True)
    with closing(sqlite3.connect(data/'project-registration.sqlite',timeout=30)) as con, con:
        con.execute('CREATE TABLE IF NOT EXISTS pending(kind TEXT,room TEXT,state TEXT,expires REAL,PRIMARY KEY(kind,room))')
        con.execute('CREATE TABLE IF NOT EXISTS receipts(kind TEXT,room TEXT,token TEXT,reply TEXT,expires REAL,PRIMARY KEY(kind,room,token))')
        con.execute('BEGIN IMMEDIATE')
        now=time.time()
        con.execute('DELETE FROM receipts WHERE expires<=?',(now,))
        con.execute('DELETE FROM pending WHERE expires<=?',(now,))
        key=(kind,session)
        cached=con.execute('SELECT reply FROM receipts WHERE kind=? AND room=? AND token=?',(*key,request_id)).fetchone()
        if cached:
            return json.loads(cached[0])
        row=con.execute('SELECT state FROM pending WHERE kind=? AND room=? AND expires>?',(*key,time.time())).fetchone()
        state=json.loads(row[0]) if row else {}
        action=parse(question,bool(state))
        if not action and state and not state['query'] and groups.NAME.fullmatch(question.strip()):
            action=('find',question.strip(),False)
        con.execute('DELETE FROM pending WHERE kind=? AND room=?',key)
        if not action:
            return None
        verb,item,ssd=action
        if before_handle is not None:
            before_handle()
        with catalog.database() as access:
            ident=catalog.system_agents(access)[SCREEN]
            agent=catalog.get(access,'agents',ident)['name']
            next_state=None
            try:
                agent_permissions.require_permission('screen.consult',screen=SCREEN,agent_id=ident,con=access)
                revision=agent_permissions.require_permission('project.register',screen=SCREEN,agent_id=ident,con=access)
                agent_permissions.require_permission('folder.find',screen=SCREEN,agent_id=ident,con=access)
                if kind=='manager':
                    delegate_revision=agent_permissions.require_permission('manager.delegate',
                        agent_id=agent_permissions.REPRESENTATIVE,con=access)
                    revision=[revision,delegate_revision]
                if kind=='screen' and verb=='confirm' and not state:
                    recovered = _prior_owner_target(history)
                    if recovered:
                        verb,item,ssd = recovered  # Look up afresh, never approve on this turn.
                if verb=='cancel':
                    reply='프로젝트 등록 요청을 취소했습니다.'
                elif verb in ('confirm','select'):
                    if state.get('agent')!=ident or state.get('revision')!=revision or not state.get('options'):
                        reply='먼저 등록할 프로젝트의 이름이나 절대 경로로 원본 폴더를 다시 찾아 주세요.'
                    elif verb=='confirm' and len(state['options'])==1:
                        result=register_candidate(state['options'][0])
                        reply=('원본 폴더를 프로젝트로 등록했습니다.' if result['created'] else '이미 같은 원본 폴더가 등록되어 있습니다.')+'\n'+result['directory']
                    elif verb=='select' and item<len(state['options']):
                        next_state,reply=_review(dict(state,options=[state['options'][item]]))
                    else:
                        next_state=state
                        reply=_offer(state['options'])
                else:
                    query=item if verb=='find' else state.get('query','') if verb=='location' else ''
                    options=contextual_candidates(query,question,history,ssd) if query else []
                    next_state,reply=_review(dict(query=query,options=options,revision=revision,agent=ident))
            except ValueError as exc:
                reply=str(exc)
            except OSError:
                reply='원본 폴더를 확인할 수 없습니다. Mac에서 개발 경로와 접근 권한을 확인해 주세요.'
            if next_state is not None:
                con.execute('INSERT INTO pending VALUES(?,?,?,?)',(*key,json.dumps(next_state),time.time()+TTL))
            result=dict(agent=agent,text=reply)
            con.execute('INSERT INTO receipts VALUES(?,?,?,?,?)',(*key,request_id,json.dumps(result),now+86400))
            return result


def _review(state):
    options = state['options']
    if not options:
        reply = ('허용된 개발 폴더에서 같은 이름을 찾지 못했습니다. 원본 폴더의 절대 경로를 알려 주세요.'
                 if state['query'] else '등록할 기존 프로젝트의 폴더 이름이나 절대 경로를 알려 주세요.')
        return state,reply
    if len(options)==1:
        name=registered_name(options[0])
        if name is not None:
            return None, '이미 같은 원본 폴더가 등록되어 있습니다.\n'+name+' · '+options[0]['directory']
    return state,_offer(options)


def _offer(options):
    if len(options)==1:
        return ('Mac 원본 폴더를 찾았습니다.\n'+options[0]['directory']+
                '\n공방에 이 폴더를 프로젝트로 등록할까요? 원본 파일은 그대로 사용합니다.')
    return '같은 이름의 원본 폴더가 여러 개입니다. 등록할 번호를 선택해 주세요.\n'+'\n'.join(
        f"{i}. {option['directory']}" for i,option in enumerate(options,1))
