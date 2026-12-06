"""Source-derived project structure and separately stored owner architecture plans."""
from contextlib import closing, contextmanager
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess

import files
import insights
import project_groups as groups
import project_ops as ops
import workspace_files as workspace
from project_developer import SENSITIVE

KINDS={'service','database','cache','host','client','repository','external'}
PLAN_ID=re.compile(r'plan-[0-9a-f]{32}')
MAX_NODES=750
MAX_EDGES=2500
LABELS={'server':'서버','ios':'iOS 앱','docs':'문서','local':'원본 폴더'}
HOSTS={'mini':'미니 PC','mac':'Mac'}


def collect(path,allowed,source_check,analyze,ext,mode):
    """Static bounded data only. This function also runs in the fixed mini-host reader."""
    sources,documents,swift,calls,declared=[],[],[],[],[]
    blobs={}
    next_app=False
    count=size=0
    limited=False
    protected=oversized=unreadable=0
    with_fd=os.dup(path) if isinstance(path,int) else os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        identity=os.fstat(with_fd)
        workflows=[]
        try:
            metadata=os.open('.github',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=with_fd)
            try:
                actions=os.open('workflows',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=metadata)
                try:
                    with os.scandir(actions) as entries:
                        for entry in entries:
                            if (entry.name.endswith(('.yaml','.yml')) and allowed(entry.name)
                                    and entry.is_file(follow_symlinks=False) and not source_check.search(entry.name)):
                                workflows.append(entry.name)
                            if len(workflows)>=16:
                                limited=True
                                break
                finally: os.close(actions)
            finally: os.close(metadata)
        except OSError:
            pass
        for folder,dirs,names,fd in os.fwalk('.',dir_fd=with_fd,follow_symlinks=False):
            count+=1+len(dirs)+len(names)
            if count>12000:
                limited=True
                break
            if folder!='.' and any(m in dirs or m in names for m in ('.git','ci-key-location','Upload.plist')):
                dirs[:]=[]
                continue
            dirs[:]=sorted(d for d in dirs if allowed(d) and not source_check.search(d))
            for name in sorted(names):
                if not allowed(name) or source_check.search(name):
                    continue
                rel=(Path(folder)/name).as_posix()
                typ=Path(name).suffix.lower()
                if mode=='architecture' and typ not in ('.js','.jsx','.mjs','.cjs','.ts','.tsx') and rel!='package.json':
                    continue
                if (len(rel)>380 or
                        not (typ in ext or typ in ('.md','.rst','.swift','.yaml','.yml') or rel=='package.json')):
                    continue
                if len(sources)>=350 or size>6*1024*1024:
                    limited=True
                    break
                try:
                    stream=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
                    with os.fdopen(stream,'rb') as f:
                        info=os.fstat(f.fileno())
                        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
                            continue
                        if info.st_size>160*1024:
                            oversized+=1
                            limited=True
                            continue
                        data=f.read(160*1024+1)
                    if len(data)>160*1024:
                        oversized+=1
                        limited=True
                        continue
                    size+=len(data)
                    raw=data.decode()
                except (UnicodeError,OSError):
                    unreadable+=1
                    limited=True
                    continue
                if source_check.search(raw):
                    protected+=1
                    limited=True
                    continue
                sources.append(rel)
                if typ in ext:
                    blobs[rel]=raw
                if typ in ('.md','.rst') or typ in ('.yaml','.yml') and re.search(r'^(?:openapi|swagger):',raw,re.M):
                    documents.append(rel)
                if typ in ('.yaml','.yml') and rel in documents:
                    declared.extend((rel,m[1]) for m in re.finditer(r'^\s{2}(/[-\w./:{}]+)\s*:\s*$',raw,re.M))
                if typ=='.swift':
                    if re.search(r'@main\b|\b(?:struct|class)\s+\w+\s*:\s*(?:\w+\.)?(?:View|App)\b',raw):
                        swift.append(rel)
                if typ in ('.swift','.ts','.tsx','.js','.jsx','.mjs','.py'):
                    code=re.sub(r'/\*.*?\*/|^[ \t]*(?://|#)[^\n]*',' ',raw,flags=re.S|re.M)
                    calls.extend((rel,m[1]) for m in re.finditer(
                        r"""(?:\bfetch\(\s*|\baxios\.(?:get|post|put|patch|delete)\(\s*|\bURL\(string:\s*|\.path\s*=\s*)["'](/[-\w./:{}]+)["']""",code))
                if rel=='package.json':
                    try: manifest=json.loads(raw)
                    except ValueError: manifest={}
                    next_app=isinstance(manifest,dict) and any(isinstance(manifest.get(k),dict) and 'next' in manifest[k]
                                                               for k in ('dependencies','devDependencies'))
            if len(sources)>=350 or size>6*1024*1024:
                break
        graph=analyze(blobs,next_app,mode)
        return dict(identity=[str(identity.st_dev),str(identity.st_ino)],pages=graph['pages'],routes=graph['routes'],
                    imports=graph['imports'],stores=graph['browserStorage'],docs=documents,swift=swift,calls=calls[:2500],
                    declared=declared[:2500],files=sources,protected=protected,oversized=oversized,unreadable=unreadable,nextApp=next_app,workflows=sorted(workflows),partial=limited or graph['truncated'] or len(calls)>2500 or len(declared)>2500)
    finally:
        os.close(with_fd)


def analyze_blobs(blobs,next_app,mode):
    stores,_,_=insights.frontend_models(blobs)
    if mode=='architecture':
        return dict(pages=[],imports=[],routes=[],browserStorage=stores,truncated=False)
    edges=insights.imports(blobs,blobs)
    routes=insights.http_routes(blobs)
    return dict(pages=insights.next_pages(blobs) if next_app else [],imports=edges[:2500],routes=routes,
                browserStorage=stores,truncated=len(edges)>2500 or len(routes)>=1000)


def local(path,mode='flow'):
    if not path or not path.is_dir() or path.resolve()!=path:
        raise ValueError('원본 폴더를 확인할 수 없습니다.')
    with files.directory_fd(path) as fd:
        return collect(fd,workspace.allowed,SENSITIVE,analyze_blobs,insights.EXT,mode)


def remote(name, run,mode):
    # The remote project never supplies Python modules, shell fragments or working directories.
    code=Path(insights.__file__).read_text().split('if __name__ == "__main__":')[0]
    filters={k:sorted(getattr(workspace,k)) for k in ('SKIP','PRIVATE_NAMES','PRIVATE_SUFFIX','BINARY_SUFFIX')}
    code+='\nimport stat\n'+'\n'.join(k+'=set('+repr(v)+')' for k,v in filters.items())
    code+='\n'+inspect.getsource(workspace.allowed)+'\n'+inspect.getsource(collect)
    code+='\n'+inspect.getsource(analyze_blobs).replace('insights.','')
    code+="\np=host_project_root()/sys.argv[1]\nif p.resolve()!=p or not p.is_dir(): sys.exit(1)\n"
    code+='print(json.dumps(collect(p,allowed,re.compile('+repr(SENSITIVE.pattern)+',re.I),analyze_blobs,EXT,sys.argv[2])))'
    try:
        return json.loads(run('mini',['python3','-I','-c',code,name,mode],timeout=25))
    except (ValueError,OSError,subprocess.SubprocessError):
        raise ValueError('미니 PC에서 등록된 원본 프로젝트를 확인할 수 없습니다.') from None


def safe(value,limit=180):
    return isinstance(value,str) and 0<len(value)<=limit and not any(ord(c)<32 or ord(c)==127 for c in value) and not SENSITIVE.search(value)


def key(*parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:24]


class Graph:
    def __init__(self):
        self.nodes={}
        self.edges={}
        self.partial=False
        self.coverage=dict(files=0,imports=0,routes=0,protected=0,oversized=0,unreadable=0)

    def node(self,scope,kind,name,label,detail=''):
        if not safe(name,512) or not safe(label):
            return None
        ident='actual-'+key(scope,kind,name)
        if ident not in self.nodes:
            if len(self.nodes)>=MAX_NODES:
                self.partial=True
                return None
            item=dict(id=ident,label=label,kind=kind)
            if scope: item['group']=scope
            if safe(detail,512): item['detail']=detail
            self.nodes[ident]=item
        return ident

    def edge(self,a,b,label):
        if a and b and (a,b,label) not in self.edges:
            if len(self.edges)>=MAX_EDGES:
                self.partial=True
                return
            self.edges[a,b,label]=dict(source=a,target=b,label=label)

    def take(self,items,limit):
        if len(items)>limit: self.partial=True
        return items[:limit]


@contextmanager
def target(host,name,run,mode):
    groups.key(name)
    if host=='mini':
        evidence=remote(name,run,mode)
        yield host,name,key(*evidence['identity']),name,[({'name':name,'label':name},None,evidence)]
        return
    if host not in ('group','mac'):
        raise ValueError('등록된 프로젝트의 호스트를 확인하세요.')
    with groups.role_lock('workspace/'+groups.key(name),False):
        with groups.database() as con:
            group=groups.group(con,name)
            member=con.execute('SELECT group_name FROM members WHERE member_key=?',(groups.key(name),)).fetchone()
        if group:
            if group['directory']:
                group,path=groups.physical_group(name)
                info=path.stat()
                identity=key(str(path),info.st_dev,info.st_ino)
                members=[(m,path/m['folder'],None) for m in group['members']]
            else:
                identity=key(sorted(m['repository'] for m in group['members']))
                members=[]
                for m in group['members']:
                    path=groups.root()/m['name']
                    valid=(groups.repository(path) or '').casefold()==m['repository'].casefold()
                    members.append((m,path if valid else None,None))
            yield 'group',name,identity,group['title'],members
        elif host=='group' or member:
            raise ValueError('그룹의 대표 프로젝트를 선택하세요.')
        else:
            path=groups.root()/name
            spec=ops.get(name)
            if not spec and (not path.is_dir() or path.resolve()!=path):
                raise ValueError('등록된 프로젝트를 찾을 수 없습니다.')
            identity=key('managed',spec['claim']) if spec and spec.get('claim') else key(str(path),path.stat().st_dev,path.stat().st_ino)
            yield 'mac',name,identity,name,[({'name':name,'label':name},path,None)]


def configured(g,group,member,component,spec):
    repo=member.get('repository') or (spec or {}).get('repository')
    if repo and groups.REPOSITORY.fullmatch(repo):
        g.edge(component,g.node(group,'repository',repo,repo),'원본 저장소')
    workflow=member.get('workflow')
    if workflow and safe(workflow):
        g.edge(component,g.node(group,'workflow',workflow,workflow,'GitHub Actions · 등록된 워크플로'),'워크플로 설정')
    if not spec or member.get('kind') in ('ios','docs','local'):
        return
    if spec.get('framework') in ops.FRAMEWORKS:
        g.edge(component,g.node(group,'framework','framework',ops.FRAMEWORKS[spec['framework']]),'프레임워크 설정')
    def environment(env,conf):
        target_host=conf.get('target')
        if target_host not in HOSTS: return
        envnode=g.node(group,'environment','env/'+env,env,'등록된 배포 설정')
        g.edge(component,envnode,'배포 설정')
        g.edge(envnode,g.node('','host',target_host,HOSTS[target_host]),'배포 대상')
        if conf.get('resource')=='postgres' or conf.get('schemaContainer'):
            g.edge(envnode,g.node(group,'database',env+'/pg','PostgreSQL','등록된 데이터베이스 연결'),'DB 설정')
        if conf.get('cache')=='redis':
            g.edge(envnode,g.node(group,'cache',env+'/redis','Redis','등록된 캐시 연결'),'캐시 설정')
        if conf.get('container') and safe(conf['container']):
            g.edge(envnode,g.node(group,'service',env+'/service',conf['container'],'등록된 서비스 컨테이너'),'서비스 설정')
        if safe(conf.get('branch'),100):
            g.edge(envnode,g.node(group,'branch',conf['branch'],conf['branch']),'대상 브랜치')
    environment('기본 환경',spec)
    for env,conf in spec.get('environments',{}).items():
        if env in ('staging','production') and isinstance(conf,dict):environment(env,conf)


def evidence_nodes(g,mode,scope,component,data,endpoints,references):
    g.partial|=bool(data.get('partial'))
    for field in ('protected','oversized','unreadable'):
        g.coverage[field]+=data.get(field,0)
    for field in ('files','imports','routes'):
        g.coverage[field]+=len(data[field])
    for store in data['stores']:
        g.edge(component,g.node(scope,'storage',store['kind'],store['kind'],'브라우저 저장소 · '+store['path']),'소스에서 사용')
        yield
    if mode=='architecture':
        if data.get('nextApp'):
            g.edge(component,g.node(scope,'client','next','Next.js','원본 package.json에 선언된 웹 앱'),'웹 앱 구성')
        for workflow in data.get('workflows',[]):
            g.edge(component,g.node(scope,'workflow',workflow,workflow,'.github/workflows/'+workflow),'워크플로 파일')
        return
    docs=set(data['docs'])
    views=set(data['swift'])
    def file(path):
        kind='document' if path in docs else 'file'
        return g.node(scope,kind,path,Path(path).name,path)
    pages={}
    for page in data['pages']:
        pages[page['path']]=g.node(scope,'page',page['path'],page['path'],page['file'])
        g.edge(component,pages[page['path']],'페이지')
        g.edge(pages[page['path']],file(page['file']),'페이지 소스')
        yield
    for page in data['pages']:
        for url in page.get('links',[]):g.edge(pages.get(page['path']),pages.get(url),'페이지 이동')
    for route in data['routes']:
        label=route['method']+' '+route['path']
        api=g.node(scope,'route',label,label,route['handler']+' · '+route['file'])
        g.edge(component,api,'HTTP 경로')
        g.edge(api,file(route['file']),'처리 함수')
        if api:endpoints.setdefault(route['path'],set()).add((scope,api))
        yield
    for path,url in data['calls']:
        references.append((scope,file(path),url,'요청 경로 일치'))
        yield
    for path,url in data['declared']:
        references.append((scope,file(path),url,'명세 경로 일치'))
        yield
    for edge in data['imports']:
        g.edge(file(edge['source']),file(edge['target']),'import')
        yield
    for path in data['files']:
        role='문서' if path in docs else 'Swift 화면·진입점' if path in views else '소스 파일'
        g.edge(component,file(path),role)
        yield


def discovered(host,title,members,mode):
    g=Graph()
    root=g.node('','project','project',title)
    source_host=g.node('','host','mini' if host=='mini' else 'mac',HOSTS['mini' if host=='mini' else 'mac'])
    g.edge(root,source_host,'소스 위치')
    systems=[]
    for member,path,data in g.take(members,12):
        name=member['name']
        scope=name
        comp=g.node(scope,'component',name,member['label'],LABELS.get(member.get('kind'),'프로젝트 소스'))
        g.edge(root,comp,'구성 요소')
        if mode=='architecture':
            configured(g,scope,member,comp,ops.get(name) if host!='mini' else None)
        systems.append((scope,comp,path,data))
    endpoints,references,streams={},[],[]
    for scope,comp,path,data in systems:
        try:
            if data is None: data=local(path,mode)
        except (ValueError,OSError,subprocess.SubprocessError):
            g.partial=True
            continue
        streams.append(evidence_nodes(g,mode,scope,comp,data,endpoints,references))
    # Share the global budget across components instead of truncating each type.
    while streams:
        active=[]
        for stream in streams:
            try:
                next(stream)
                active.append(stream)
            except StopIteration:
                pass
        streams=active
    for scope,source,url,label in references:
        others={node for member,node in endpoints.get(url,()) if member!=scope}
        if len(others)==1:g.edge(source,others.pop(),label)
    return g


def validate_plan(body,actual):
    if not isinstance(body,dict) or set(body)!={'revision','nodes','edges'} or type(body['revision']) is not int or body['revision']<0:
        raise ValueError('계획의 현재 버전과 전체 변경 내용을 확인하세요.')
    nodes,edges=body['nodes'],body['edges']
    if not isinstance(nodes,list) or len(nodes)>80 or not isinstance(edges,list) or len(edges)>160:
        raise ValueError('계획의 노드와 연결 개수를 확인하세요.')
    ids=set(actual.nodes)
    for node in nodes:
        if (not isinstance(node,dict) or set(node)!={'id','label','kind'} or not isinstance(node['id'],str)
                or not PLAN_ID.fullmatch(node['id']) or node['id'] in ids or not safe(node['label'],100)
                or not node['label'].strip() or not isinstance(node['kind'],str) or node['kind'] not in KINDS):
            raise ValueError('계획 노드의 식별자, 이름, 종류를 확인하세요.')
        ids.add(node['id'])
    seen=set()
    for edge in edges:
        if (not isinstance(edge,dict) or set(edge)-{'source','target','label'} or
                not all(isinstance(edge.get(k),str) and edge[k] in ids for k in ('source','target')) or
                edge['source']==edge['target'] or (edge.get('label','')!='' and not safe(edge['label'],100))):
            raise ValueError('현재 프로젝트 그래프 안의 서로 다른 노드를 연결하세요.')
        ident=edge['source'],edge['target'],edge.get('label','')
        if ident in seen or ident in actual.edges:
            raise ValueError('같은 연결이 이미 있습니다.')
        seen.add(ident)
    return nodes,edges


def request(method,parts,body,run):
    if parts[:2]!=['api','project-graphs']:
        return None
    if len(parts)!=5 or parts[4] not in ('flow','architecture') or (method!='GET' and (method!='POST' or parts[4]!='architecture')):
        raise ValueError('프로젝트 그래프 요청을 확인하세요.')
    mode=parts[4]
    with target(parts[2],parts[3],run,mode) as (host,name,identity,title,members):
        actual=discovered(host,title,members,mode)
        nodes,edges=[],[]
        revision=0
        if mode=='architecture':
            directory=ops.data_dir()
            directory.mkdir(mode=0o700,parents=True,exist_ok=True)
            with closing(sqlite3.connect(directory/'project-graphs.sqlite',timeout=10)) as con,con:
                con.execute('CREATE TABLE IF NOT EXISTS plans(host TEXT,name TEXT,identity TEXT,revision INTEGER,plan TEXT, PRIMARY KEY(host,name))')
                if method=='POST': con.execute('BEGIN IMMEDIATE')
                row=con.execute('SELECT revision,plan FROM plans WHERE host=? AND name=? AND identity=?',(host,name,identity)).fetchone()
                if row: revision=row[0];nodes,edges=json.loads(row[1])
                if method=='POST':
                    previous_ids={n['id'] for n in nodes}
                    previous_edges=edges
                    nodes,edges=validate_plan(body,actual)
                    if revision!=body['revision']: raise ValueError('다른 창에서 구조 계획이 변경되었습니다. 다시 불러오세요.')
                    present=set(actual.nodes)|{n['id'] for n in nodes}
                    deleted=previous_ids-present
                    missing=[e for e in previous_edges if not ({e['source'],e['target']}<=present)
                             and not deleted.intersection((e['source'],e['target']))]
                    if len(edges)+len(missing)>160:
                        raise ValueError('기존 미확인 연결을 포함한 계획의 연결 한도에 도달했습니다.')
                    edges=edges+missing
                    revision+=1
                    con.execute('INSERT OR REPLACE INTO plans VALUES(?,?,?,?,?)',(host,name,identity,revision,json.dumps([nodes,edges])))
        ids=set(actual.nodes)|{n['id'] for n in nodes}
        valid=[e for e in edges if e['source'] in ids and e['target'] in ids]
        summary=(f'구성 요소 {len(members)}개 · 원본 소스의 경로와 참조' if mode=='flow' else
                 f'구성 요소 {len(members)}개 · 등록된 구성과 소스 근거. 실행 상태는 모니터링에서 확인하세요.')
        if mode=='flow':
            coverage=actual.coverage
            shown=sum(e['label']=='import' for e in actual.edges.values())
            routes=sum(e['label']=='처리 함수' for e in actual.edges.values())
            summary+=(f" · 확인한 파일 {coverage['files']}개 · import {shown}/{coverage['imports']}개"
                      f" · HTTP 처리 경로 {routes}/{coverage['routes']}개")
            for field,label in (('protected','민감 정보 보호로'),('oversized','크기 한도로'),('unreadable','읽기 제한으로')):
                if coverage[field]:summary+=f" · {label} 제외된 파일 {coverage[field]}개"
        if len(valid)!=len(edges):
            summary+=' 원본에서 아직 확인되지 않은 계획 연결 '+str(len(edges)-len(valid))+'개를 보관 중입니다.'
        return dict(nodes=list(actual.nodes.values())+[dict(n,origin='plan') for n in nodes],
                    edges=list(actual.edges.values())+[dict(e,origin='plan') for e in valid],
                    revision=revision,partial=actual.partial or len(valid)!=len(edges),summary=summary)
