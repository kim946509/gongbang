"""Build a bounded, browser-only preview of a registered Mac Next.js app directory."""
from collections import OrderedDict
from contextlib import contextmanager
import hashlib
import html
import itertools
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import tempfile
import threading

import files
import project_groups as groups
import workspace_files as workspace

CODE = ('.tsx','.ts','.jsx','.js','.mjs','.cjs','.css','.json')
PAGE = re.compile(r'((?:src/)?app)/((?:[^/]+/)*)page\.(?:tsx|jsx|js|ts)$')
MAX_TOTAL = 6*1024*1024
MAX_OUTPUT = 24*1024*1024
BUILDS = threading.BoundedSemaphore(2)
CACHE = OrderedDict()
CACHE_LOCK = threading.Lock()
UNSUPPORTED = re.compile(r"""['"](?:server-only|next/(?:headers|server|cache)|node:[^'"]+)['"]|^\s*['"]use server['"]|\bexport\s+default\s+async\b""",re.M)


def binary():
    custom=os.environ.get("GONGBANG_PREVIEW_ESBUILD")
    if custom:
        path=Path(custom)
        return path.resolve() if path.is_absolute() and path.is_file() and os.access(path,os.X_OK) else None
    installed = Path.home()/'Library/Application Support/Gongbang/runtimes/preview-esbuild'
    development = Path(__file__).resolve().parents[1]/'frontend/node_modules/@esbuild/darwin-arm64/bin/esbuild'
    for tool in (installed,development):
        if tool.is_file() and not tool.is_symlink() and os.access(tool,os.X_OK):
            return tool.resolve()
    return None


@contextmanager
def project_root(host, name):
    key = groups.key(name)
    if host=='group':
        with groups.role_lock('workspace/'+key,False):
            config,path=groups.physical_group(name)
            yield path,config
    elif host=='mac':
        with groups.role_lock(key,False):
            path=groups.member_directory(name) or groups.root()/name
            if path.resolve()!=path or not path.is_dir():
                raise ValueError('등록된 Mac 작업 폴더를 확인하세요.')
            yield path,None
    else:
        raise ValueError('Mac 원본 프로젝트에서 사용할 수 있는 미리보기입니다.')


def route(file):
    match=PAGE.fullmatch(file)
    if not match:
        return None
    parts=match[2].strip('/').split('/') if match[2] else []
    if any(not re.fullmatch(r'[\w.-]+|\([\w-]+\)',part) or part.startswith(('_','.')) for part in parts):
        return None
    return '/'+ '/'.join(part for part in parts if not part.startswith('('))


def snapshot(root):
    with files.directory_fd(root) as fd:
        identity=files.directory_identity(fd)
    def read(name):
        return files.source_file(root,'read',{'path':name},permit_part=workspace.allowed,
                                 permit_directory=workspace.regular_dir,check_content=workspace.text_check,expected_identity=identity)
    try:
        manifest=json.loads(read('package.json')['text'])
    except (OSError,ValueError):
        manifest={}
    deps=any(isinstance(manifest,dict) and isinstance(manifest.get(k),dict) and 'next' in manifest[k]
             for k in ('dependencies','devDependencies'))
    names=list(itertools.islice(workspace.visible_names(root,identity=identity),2501))
    html_pages=sorted(name for name in names if name.endswith(('.html','.htm')))
    source,size={},0
    revision=hashlib.sha256(identity.encode())
    if not deps and not html_pages:
        return dict(kind='none',revision=revision.hexdigest(),pages=[],
                    message='이 프로젝트는 실행 중인 개발 서버에서 미리 볼 수 있습니다.'), {}, {}, None
    if len(names)>2500:
        raise ValueError('파일 목록이 미리보기 한도를 초과했습니다. 개발 서버에서 실행하세요.')
    html_assets={'.html','.htm','.css','.js','.mjs'}
    for name in names:
        # Restrict framework resolution to client source; exclude test/config/data trees.
        eligible=(deps and name.endswith(CODE) and
                  (not name.endswith('.json') or name in ('package.json','tsconfig.json','jsconfig.json')) and
                  not name.startswith(('public/','tests/','test/','docs/','server/','scripts/','app/api/','src/app/api/')) and
                  not re.search(r'(?:^|/)(?:[^/]+\.config|[^/]+\.(?:test|spec))\.[cm]?[jt]sx?$',name))
        html_asset=bool(html_pages) and Path(name).suffix in html_assets
        if not (eligible or html_asset):
            continue
        revision.update(name.encode()+b'\0')
        try:
            data=read(name)
        except (ValueError,OSError):
            # Unreadable/credential-bearing files are never copied into a bundle.
            # An import that needs one will fail in the isolated compiler.
            revision.update(b'skipped\0')
            continue
        revision.update(data['revision'].encode())
        size+=len(data['text'].encode())
        if size>MAX_TOTAL or len(source)>=500:
            raise ValueError('소스가 미리보기 한도를 초과했습니다. 개발 서버에서 실행하세요.')
        if eligible:
            source[name]=data['text']
    pages={url:p for p in source if (url:=route(p)) is not None and not UNSUPPORTED.search(source[p])} if deps else {}
    modules=root/'node_modules'
    if pages:
        modules_ready=modules.is_dir() and modules.resolve()==modules
        if modules_ready:
            info=modules.stat()
            revision.update(str((info.st_dev,info.st_ino,info.st_mtime_ns)).encode())
    else:
        modules_ready=False
    kind='client' if pages else 'html' if html_pages else 'none'
    status=dict(kind=kind,revision=revision.hexdigest(),pages=sorted(pages if pages else html_pages))
    if pages and (not modules_ready or not binary() or not Path('/usr/bin/sandbox-exec').exists()):
        status['kind']='none'
        status['pages']=[]
        status['message']='클라이언트 미리보기에 필요한 Mac 빌드 도구 또는 프로젝트 패키지가 없습니다.'
    elif kind=='none':
        status['message']='이 프로젝트는 실행 중인 개발 서버에서 미리 볼 수 있습니다.'
    return status,source,pages,modules


LINK = """
import React from 'react';
export default function Link({href,as,replace,scroll,shallow,prefetch,locale,legacyBehavior,passHref,onClick,children,...rest}){
 const url=typeof href==='string'?href:href?.pathname;
 return <a {...rest} href={'#'+(url||'')} onClick={event=>{event.preventDefault();onClick?.(event);window.__previewGo(url)}}>{children}</a>
}
"""
NAV = """
import {useSyncExternalStore} from 'react';
const subscribe=callback=>{window.addEventListener('preview-route',callback);return ()=>window.removeEventListener('preview-route',callback)};
export const usePathname=()=>useSyncExternalStore(subscribe,()=>window.__previewPath);
export const useRouter=()=>({push:window.__previewGo,replace:window.__previewGo,back:window.__previewBack,refresh:()=>{}});
"""
BOOT = """
import React from 'react';
import {createRoot} from 'react-dom/client';
const routes=ROUTES;
let path=INITIAL;
const previous=[];
const root=createRoot(document.getElementById('preview-root'));
window.__previewGo=url=>{
 if(typeof url!=='string')return;
 const target=url.split(/[?#]/)[0].replace(/\\/+$/,'')||'/';
 if(!Object.hasOwn(routes,target) || target===path)return;
 previous.push(path);path=target;draw();
};
window.__previewBack=()=>{if(previous.length){path=previous.pop();draw()}};
document.addEventListener('click',e=>{
 const a=e.target.closest?.('a');if(!a)return;
 const ref=a.getAttribute('href')||'';e.preventDefault();
 if(ref.startsWith('/') && !ref.startsWith('//'))window.__previewGo(ref);
});
function draw(){window.__previewPath=path;window.dispatchEvent(new Event('preview-route'));const components=routes[path];
 let view=React.createElement(components[components.length-1],{key:path});
 for(let i=components.length-2;i>=0;i--)view=React.createElement(components[i],{},view);
 root.render(view);
}
draw();
"""
STORAGE = """
for(const name of ['RTCPeerConnection','webkitRTCPeerConnection'])Object.defineProperty(window,name,{value:undefined});
for(const name of ['localStorage','sessionStorage']){
 const values=new Map();
 Object.defineProperty(window,name,{value:{
 get length(){return values.size},key:i=>[...values.keys()][i]??null,
 getItem:k=>values.get(String(k))??null,setItem:(k,v)=>values.set(String(k),String(v)),
 removeItem:k=>values.delete(String(k)),clear:()=>values.clear()}});
}
"""


def compile_sources(temp,source,pages,page,modules,tool):
    # Generated entry points live in their own directory. No package scripts,
    # Next config, project tsconfig or plugin code runs in the host process.
    tree=temp/'source'
    tree.mkdir()
    (temp/'node_modules').symlink_to(modules,target_is_directory=True)
    names={}
    routes={}
    for url,file in pages.items():
        framework=PAGE.fullmatch(file)[1]
        folders=[d for d in Path(file).parents if d.as_posix()==framework or framework+'/' in d.as_posix()+'/']
        layouts=[candidate for folder in reversed(folders) for ext in ('tsx','jsx','js','ts')
                 if (candidate:=(folder/('layout.'+ext)).as_posix()) in source]
        chain=[]
        for member in [*layouts,file]:
            if member not in names:
                names[member]='C'+str(len(names))
            chain.append(names[member])
        routes[url]=chain
    for name,body in source.items():
        if name.endswith('.json') or name.startswith('node_modules/') or not workspace.allowed(Path(name).name):
            continue
        dest=tree/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        if Path(name).stem=='layout' and name in names:
            body=re.sub(r'<(/?)(html|body)(?=[\s>])',r'<\1div',body)
        dest.write_text(body)
    tool_dir=temp/'entry'
    tool_dir.mkdir()
    (tool_dir/'link.jsx').write_text(LINK)
    (tool_dir/'navigation.js').write_text(NAV)
    imports='\n'.join('import '+symbol+' from '+json.dumps('../source/'+file)+';' for file,symbol in names.items())
    config='{'+','.join(json.dumps(url)+':['+','.join(chain)+']' for url,chain in routes.items())+'}'
    (tool_dir/'entry.jsx').write_text(imports+'\n'+BOOT.replace('INITIAL',json.dumps(page)).replace('ROUTES',config))
    (tree/'tsconfig.json').write_text(json.dumps({'compilerOptions':{'baseUrl':'.','paths':{'@/*':['./src/*','./*']}}}))
    assets=temp/'built'
    assets.mkdir()
    args=[str(tool),'entry/entry.jsx','--bundle','--preserve-symlinks','--minify','--jsx=automatic','--platform=browser',
          '--define:process.env.NODE_ENV="production"','--outdir=built','--metafile=inputs.json',
          '--alias:next/link=./entry/link.jsx','--alias:next/navigation=./entry/navigation.js',
          '--log-level=error','--log-limit=1','--legal-comments=none']
    args+=['--loader:'+ext+'=dataurl' for ext in ('.woff2','.woff','.jpg','.jpeg','.png','.webp','.gif','.svg','.ttf')]
    ancestors={str(parent) for path in (temp,tool,modules) for parent in path.parents}
    metadata=' '.join('(literal '+json.dumps(name)+')' for name in sorted(ancestors))
    policy=('(version 1)(deny default)(allow sysctl-read)(allow process-exec (literal '+json.dumps(str(tool))+'))'
        '(allow file-read-metadata '+metadata+')(allow file-read* (literal "/") (literal "/dev/null") (subpath "/usr/lib") '
        '(subpath "/System/Library") (literal '+json.dumps(str(tool))+') (subpath '+json.dumps(str(temp))+') '
        '(subpath '+json.dumps(str(modules))+'))(allow file-write* (subpath '+json.dumps(str(temp))+') (literal "/dev/null"))')
    try:
        proc=subprocess.run(['/usr/bin/sandbox-exec','-p',policy,*args],cwd=temp,env={'HOME':str(temp),'TMPDIR':str(temp),
                            'PATH':'/usr/bin:/bin','GOMAXPROCS':'2'},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=25)
    except subprocess.TimeoutExpired:
        raise ValueError('미리보기 빌드 시간이 초과되었습니다.') from None
    if proc.returncode:
        raise ValueError('클라이언트 번들을 만들 수 없습니다. 서버 기능이나 추가 빌드 설정이 필요한 페이지는 개발 서버에서 실행하세요.')
    report=json.loads((temp/'inputs.json').read_text())
    for file in report['inputs']:
        actual=(temp/file).resolve()
        if tree in actual.parents:
            original=source.get(str(actual.relative_to(tree)), '')
            if UNSUPPORTED.search(original) or re.search(r'\bprocess\.env\.(?!NODE_ENV\b|NEXT_PUBLIC_)\w+', original):
                raise ValueError('서버 전용 소스를 사용하는 페이지입니다. 실행 중인 개발 서버에서 확인하세요.')
        if ((temp not in actual.parents and modules not in actual.parents) or not actual.is_file() or actual.stat().st_nlink!=1):
            raise ValueError('프로젝트 외부 파일을 미리보기에 포함할 수 없습니다.')
    js=assets/'entry.js'
    css=assets/'entry.css'
    if js.stat().st_size+(css.stat().st_size if css.is_file() else 0)>MAX_OUTPUT:
        raise ValueError('생성된 클라이언트 번들이 미리보기 크기 제한을 초과했습니다.')
    return js.read_text(),css.read_text() if css.is_file() else ''


def document(js,css):
    nonce=secrets.token_urlsafe(24)
    policy=(f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; "
            "img-src data:; font-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'; ")
    def header(frames):
        return ('<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="x-dns-prefetch-control" content="off">'
                '<meta http-equiv="Content-Security-Policy" content="script-src \'unsafe-inline\'">'
                '<meta http-equiv="Content-Security-Policy" content="'+policy+
                'frame-src '+frames+'"><meta name="referrer" content="no-referrer"><meta name="viewport" content="width=device-width,initial-scale=1">')
    def script(value):
        return '<script nonce="'+nonce+'">'+re.sub(r'</script',r'<\\/script',value,flags=re.I)+'</script>'
    css=re.sub(r'</style',r'<\\/style',css,flags=re.I)
    inner=header("'none'")+'<style>body{margin:0}'+css+'</style></head><body><div id="preview-root"></div>'+script(STORAGE)+script(js)+'</body></html>'
    return (header('about:')+'<style>html,body,iframe{width:100%;height:100%;margin:0;border:0;display:block}</style></head><body>'+
            '<iframe title="클라이언트 페이지" sandbox="allow-scripts" referrerpolicy="no-referrer" srcdoc="'+html.escape(inner,quote=True)+'"></iframe></body></html>')


def group_html(root, config):
    # Use the same list/read mapping as the static iframe. An undeclared nested
    # checkout is excluded even if its paths look like frontend assets.
    names=workspace.workspace_action('GET',['files'],{},config,root)
    pages=sorted(name for name in names if name.lower().endswith(('.html','.htm')))
    if not pages:
        return None
    revision=hashlib.sha256(str(config['revision']).encode())
    size=0
    for name in names:
        if not name.lower().endswith(('.html','.htm','.css','.js','.mjs')):
            continue
        revision.update(name.encode()+b'\0')
        try:
            item=workspace.workspace_action('POST',['read'],{'path':name},config,root)
        except (ValueError,OSError):
            revision.update(b'skipped\0')
            continue
        revision.update(item['revision'].encode())
        size+=len(item['text'].encode())
        if size>MAX_TOTAL:
            raise ValueError('HTML 소스가 미리보기 한도를 초과했습니다.')
    return dict(kind='html',pages=pages,revision=revision.hexdigest())


def request(method,parts,body):
    if parts[:2]!=['api','project-preview']:
        return None
    if method not in ('GET','POST') or len(parts)!=4 or not isinstance(body,dict):
        raise ValueError('미리보기 요청을 확인하세요.')
    with project_root(*parts[2:]) as (root,config):
        status,source,pages,modules=snapshot(root)
        if method=='GET' and status['kind']!='client' and config and config.get('mode')!='local':
            status=group_html(root,config) or status
        if method=='GET':
            return status
        page=body.get('page')
        if set(body)!={'page'} or not isinstance(page,str) or page not in pages or status['kind']!='client':
            raise ValueError('사용 가능한 클라이언트 페이지를 선택하세요.')
        key=(str(root),status['revision'],page)
        with CACHE_LOCK:
            result=CACHE.get(key)
        if result is None:
            if not BUILDS.acquire(timeout=5):
                raise ValueError('다른 페이지를 빌드 중입니다. 잠시 후 다시 시도해 주세요.')
            try:
                with tempfile.TemporaryDirectory(prefix='gongbang-preview-') as folder:
                    js,css=compile_sources(Path(folder).resolve(),source,pages,page,modules,binary())
                result=document(js,css)
                with CACHE_LOCK:
                    CACHE[key]=result
                    while len(CACHE)>3:
                        CACHE.popitem(last=False)
            finally:
                BUILDS.release()
        return {'page':page,'revision':status['revision'],'html':result}
