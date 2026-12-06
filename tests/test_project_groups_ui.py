"""Exercise project group editing, switching and iOS run links in two Chrome viewports."""
import shutil
import tempfile
import unittest
from pathlib import Path
from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class ProjectGroupBrowser(unittest.TestCase):
    def test_group_editor_and_repository_tabs(self):
        studio = (ROOT / 'live/studio.js').read_text()
        helpers = studio.split('const inks=')[0]
        styles = (ROOT / 'live/studio.html').read_text().split('<style>')[1].split('</style>')[0]
        checks = r"""
const base='/api/project-groups',calls=[];
const candidates=['studio','manual','studio-copy','taken','other'].map(name=>({name,repository:'owner/'+(name==='studio-copy'?'studio':name)}));
const existing={primary:'taken',title:'다른 그룹',revision:4,members:['taken','other'].map(name=>({name,label:name,repository:'owner/'+name,kind:'docs'}))};
let groups=[existing],rev=10,routed=0,fail=false,imported=false;
const copy=value=>JSON.parse(JSON.stringify(value));
async function api(path,body){
  calls.push([path,copy(body ?? null)]);
  if(path===base)return copy({groups,candidates});
  if(path===base+'/discover-root')return {directory:body.directory,folders:[
    {folder:'studio-server',repository:'owner/studio'},{folder:'phone',repository:'owner/phone'},
    {folder:'phone-worktree',repository:'owner/phone'}]};
  if(path===base+'/studio/runs/ios-src')return {repository:'owner/ios-src',workflow:'testflight.yml',branch:'main',
    workflowUrl:'https://github.com/owner/ios-src/actions/workflows/testflight.yml',runs:[
      {number:7,attempt:2,conclusion:'success',displayTitle:'Beta',url:'https://github.com/owner/ios-src/actions/runs/10',headSha:'1234567890'},
      {displayTitle:'<img onerror=bad>',url:'https://github.com/unrelated/repo/actions/runs/7'},
      {displayTitle:'주소 없음',url:'javascript:bad()'}]};
  if(path!==base+'/studio' || !body)throw Error('unexpected '+path);
  if(fail)throw Error('다른 창에서 그룹이 변경되었습니다.');
  groups=groups.filter(g=>g.primary!=='studio');
  if(body.members.length)groups.push({primary:'studio',title:body.title,directory:body.directory,revision:++rev,members:copy(body.members)});
  return {group:groups.find(g=>g.primary==='studio')||null,revision:rev};
}
async function renderFolderImport(dialog,opts){
  if(!dialog.open||opts.mode!=='github')throw Error('nested import');
  const checkout={name:'ios-src',repository:'owner/ios-src'};
  candidates.push(checkout);imported=true;await opts.onCreated(checkout);
}
async function route(){routed++;}
window.confirm=()=>true;
const tick=()=>new Promise(r=>setTimeout(r,0));
const check=(ok,why)=>{if(!ok)throw Error(why)};
const b=(parent,label)=>[...parent.querySelectorAll('button')].find(n=>n.textContent===label);
const f=(parent,label)=>[...parent.querySelectorAll('input,select')].find(n=>n.ariaLabel===label);
function set(field,value){field.value=value;field.dispatchEvent(new Event(field.tagName==='SELECT'?'change':'input'));}
(async()=>{
 const app=document.querySelector('main'), groupsApi=window.ProjectGroups;
 let dialog=await groupsApi.edit(app,'studio');
 const title='통합 날씨',primary=f(dialog,'대표 작업 폴더'),extra=f(dialog,'추가할 저장소');
 check(primary.value==='studio' && ![...extra.options].some(o=>['studio-copy','taken','other'].includes(o.value)),'candidate overlap');
 set(f(dialog,'그룹 이름'),title);
 const first=dialog.querySelector('fieldset');set(f(first,'표시 이름'),'대표 서비스');set(f(first,'저장소 역할'),'ios');
 set(f(first,'GitHub 워크플로 파일 (선택)'),'old.yml');set(f(first,'저장소 역할'),'server');
 b(dialog,'저장').click();await tick();check(!routed && dialog.querySelector('[role=status]').textContent.includes('하나 이상'),'minimum members');
 b(dialog,'저장소 가져오기').click();await tick();check(imported && extra.value==='ios-src' && f(dialog,'그룹 이름').value===title && f(first,'표시 이름').value==='대표 서비스','import preserved draft');
 b(dialog,'그룹에 추가').click();let ios=[...dialog.querySelectorAll('fieldset')].at(-1);set(f(ios,'저장소 역할'),'ios');set(f(ios,'표시 이름'),'iOS 앱');set(f(ios,'GitHub 워크플로 파일 (선택)'),'testflight.yml');set(f(ios,'실행 기록 브랜치 (선택)'),'main');
 set(extra,'manual');b(dialog,'그룹에 추가').click();let manual=[...dialog.querySelectorAll('fieldset')].at(-1);set(f(manual,'저장소 역할'),'docs');
 const db=dialog.getBoundingClientRect();check(db.left>=0 && db.right<=innerWidth && dialog.scrollWidth<=dialog.clientWidth+1,'dialog width');
 b(dialog,'저장').click();await tick();
 let stored=groups.find(g=>g.primary==='studio');
 check(routed===1 && stored.title===title && stored.members.length===3 && stored.members[0].workflow==='' && stored.members[1].branch==='main','create payload');
 const nav=document.createElement('div');app.append(nav);groupsApi.switcher(nav,stored,stored.members[1],'deploy');
 check(nav.querySelector('[aria-current]').textContent==='iOS 앱','selected member');
 check([...nav.querySelectorAll('a')].map(a=>a.hash).join(',')==='#project/mac/studio/deploy,#project/mac/ios-src/deploy,#project/mac/manual/files','role-specific links');
 const work=document.createElement('div');app.append(work);
 await groupsApi.deployment(work,stored,stored.members[1]);
 check(work.innerText.includes('#7') && work.innerText.includes('시도 2') && work.innerText.includes('성공') && work.innerText.includes('TestFlight'),'GitHub run state');
 check(!work.querySelector('img') && work.querySelectorAll('a').length===2 && [...work.querySelectorAll('a')].every(a=>a.rel.includes('noopener')),'safe run links');
 const count=calls.length;await groupsApi.deployment(work,stored,stored.members[2]);check(count===calls.length,'docs fetched workflows');
 dialog=await groupsApi.edit(app,'ios-src');
 check(f(dialog,'대표 작업 폴더').disabled && f(dialog,'대표 작업 폴더').value==='studio','member edits its group');
 b([...dialog.querySelectorAll('fieldset')].at(-1),'그룹에서 제외').click();
 set(f(dialog,'그룹 이름'),'새 이름');fail=true;b(dialog,'저장').click();await tick();
 check(dialog.open && f(dialog,'그룹 이름').value==='새 이름' && !b(dialog,'다시 불러오기').hidden && calls.at(-1)[1].revision===stored.revision,'conflicting update lost draft');
 fail=false;b(dialog,'저장').click();await tick();stored=groups.find(g=>g.primary==='studio');
 check(stored.title==='새 이름' && stored.members.length===2 && candidates.some(c=>c.name==='manual'),'detached source');
 location.hash='project/mac/ios-src/deploy';
 dialog=await groupsApi.edit(app);set(f(dialog,'편집할 그룹'),'studio');
 b(dialog,'그룹 해제').click();await tick();const payload=calls.at(-1)[1];
 check(!groups.some(g=>g.primary==='studio') && groups.some(g=>g.primary==='taken') && payload.members.length===0 && payload.revision===stored.revision && candidates.length===6 && location.hash==='#projects','non-destructive grouping and safe return');
 dialog=await groupsApi.edit(app,'studio');
 set(f(dialog,'공통 작업 폴더 (선택)'),'/Developer/physical');
 b(dialog,'하위 Git 저장소 찾기').click();await tick();
 check(f(dialog,'실제 하위 폴더').value==='studio-server' && b(dialog,'저장소 가져오기').hidden,'native main binding');
 set(f(dialog,'추가할 저장소'),'phone');b(dialog,'그룹에 추가').click();
 const phone=[...dialog.querySelectorAll('fieldset')].at(-1);set(f(phone,'저장소 역할'),'ios');
 check(f(phone,'실제 하위 폴더').value==='phone','explicit worktree binding');
 b(dialog,'저장').click();await tick();stored=groups.find(g=>g.primary==='studio');
 check(stored.directory==='/Developer/physical' && stored.members[1].folder==='phone' && stored.members[1].repository==='owner/phone','native-only folder saved');
 nav.replaceChildren();groupsApi.switcher(nav,stored,'phone','files');groupsApi.switcher(nav,stored,'phone','terminal');
 check(!nav.children.length,'physical source and terminal must have no repository switcher');
 groupsApi.switcher(nav,stored,'phone','git');
 check(nav.querySelector('[aria-current]').hash==='#project/mac/studio/git/phone','canonical member route');
 parent.postMessage('PASS '+innerWidth,'*');
})().catch(error=>parent.postMessage('FAIL '+innerWidth+' '+error.message,'*'));
"""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            sheets = [ROOT/'style.css', ROOT/'live/studio-ui.css', ROOT/'live/project-groups.css']
            style = '<style>' + styles + '</style>' + ''.join(f'<link rel="stylesheet" href="{p.as_uri()}">' for p in sheets)
            script = (ROOT/'live/project_groups.js').as_uri()
            (folder/'content.html').write_text(f'<meta charset="utf-8">{style}<main id="app"></main><p id="err"></p><script src="{script}"></script><script>{helpers}\n{checks}</script>')
            page = folder/'index.html'
            page.write_text('<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>' +
                            ''.join(f'<iframe style="width:{width}px;height:1000px" src="content.html"></iframe>' for width in (390,1200)))
            result=browser_output(page.as_uri(),folder/'profile',['PASS 390','PASS 1200'])
            self.assertIn('PASS 390',result)
            self.assertIn('PASS 1200',result)
