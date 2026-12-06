"""Run the live project-list entry and workspace wizard at desktop and phone widths."""
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class WorkspaceWizardBrowser(unittest.TestCase):
    def test_multi_single_managed_and_folder_picker(self):
        live=ROOT/'live'
        studio=(live/'studio.js').read_text().split('function readHosts(')[0]
        checks=r"""
const calls=[],saved=[];
let outcome='cancelled',failOnce=true;
const inventory={projects:[],hosts:[{id:'mac',label:'Mac',resources:[]}],frameworks:[{id:'web',label:'웹'}]};
async function api(path,body){
 calls.push([path,body]);
 if(path==='/api/projects'||path==='/api/project-services')return [];
 if(path==='/api/operations')return inventory;
 if(path==='/api/project-groups')return {groups:[],candidates:[]};
 if(path==='/api/local-folders')return {roots:['/dev']};
 if(path.endsWith('/folder-choice'))return {status:'pending'};
 if(path.endsWith('/folder-choice-status'))return {status:outcome};
 if(path.endsWith('/discover-root'))return {directory:body.directory,folders:[{folder:'api',repository:'team/api'}]};
 if(path.endsWith('/prepare/workspace')){
   saved.push(body);if(failOnce){failOnce=false;throw Error('일시적인 연결 오류')}return {group:{primary:body.name}};
 }
 throw Error(path);
}
const q=(p,s)=>p.querySelector(s);
const button=(p,label)=>[...p.querySelectorAll('button')].find(b=>b.textContent===label);
const input=(parent,name,value,event='input')=>{const field=q(parent,'[name="'+name+'"]');field.value=value;field.dispatchEvent(new Event(event));return field};
const tick=()=>new Promise(r=>setTimeout(r,0));
const assert=(ok,why)=>{if(!ok)throw Error(why)};
async function wait(fn,why){for(let i=0;i<125;i++){if(fn())return;await new Promise(r=>setTimeout(r,20))}throw Error(why)}
(async()=>{
 await projectList(main);
 function start(){button(main,'＋ 새 프로젝트').click();return q(main,'dialog[open] form')}
 let form=start();assert(form.elements.layout.value==='single' && form.elements.locationMode.value==='managed','managed default');
 input(form,'layout','multi','change');
 assert(form.elements.locationMode.value==='folder' && form.elements.locationMode.disabled,'shared root for multi');
 input(form,'name','team-studio');input(form,'directory','/dev/team-studio');input(form,'previewUrl','https://demo.example/web');await tick();
 assert(form.innerText.includes('/dev'),'allowed root');
 const choose=button(form,'Mac에서 공통 폴더 선택');
 choose.click();await tick();button(form,'상태 확인 중지').click();assert(!choose.disabled,'stopped');
 choose.click();await wait(()=>!choose.disabled,'native cancel');
 assert(form.innerText.includes('폴더 선택을 취소했습니다'),'cancel feedback');
 outcome='approved';choose.click();await wait(()=>!choose.disabled,'picker approved');
 assert(form.innerText.includes('공통 폴더를 선택했습니다'),'approved feedback');
 button(form,'다음').click();const memberRows=()=>[...form.querySelectorAll('[name=memberFolder]')].map(f=>f.closest('fieldset'));
 let rows=memberRows();
 assert(rows.length===2 && rows[0].offsetWidth>0,'two visible members');
 button(form,'기존 하위 Git 저장소 찾기').click();await tick();
 input(rows[0],'memberMode','existing','change');input(rows[0],'memberExisting','api','change');
 assert(rows[0].querySelector('[name=memberRepository]').value==='team/api','origin discovery');
 input(rows[1],'memberFolder','ios');input(rows[1],'memberRepository','team/ios');input(rows[1],'memberKind','ios','change');
 input(rows[1],'memberWorkflow','testflight.yml');input(rows[1],'memberBranch','main');
 button(form,'저장소 추가').click();let third=memberRows().at(-1);
 input(third,'memberMode','import','change');input(third,'memberFolder','docs');input(third,'memberRepository','team/docs');input(third,'memberKind','docs','change');
 button(form,'개발 서비스 추가').click();input(form,'devName','api');input(form,'devMember','api','change');input(form,'devPort','8080');
 button(form,'다음').click();assert(form.innerText.includes('team/ios')&&form.innerText.includes('team/docs')&&form.innerText.includes('/dev/team-studio'),'review');
 assert(form.getBoundingClientRect().right<=innerWidth,'mobile layout');
 button(form,'프로젝트 만들기').click();await tick();assert(form.isConnected&&form.innerText.includes('일시적인 연결 오류'),'retry permitted');
 button(form,'프로젝트 만들기').click();await tick();
 assert(location.hash==='#project/mac/team-studio/files' && saved.length===2 && JSON.stringify(saved[0])===JSON.stringify(saved[1]),'retry');
 assert(saved[0].previewUrl==='https://demo.example/web','workspace preview url');
 assert(saved[0].devServices[0].member==='api'&&saved[0].devServices[0].port===8080,'group service binding');
 assert(saved[0].members.map(m=>m.mode).join()==='existing,new,import' && saved[0].members[1].workflow==='testflight.yml' &&
        saved[0].members[1].branch==='main','multi payload');
 form=start();input(form,'locationMode','folder','change');input(form,'name','one');input(form,'directory','/dev/one');
 button(form,'다음').click();const first=form.querySelector('fieldset>legend').parentElement;
 input(first,'memberFolder','code');input(first,'memberRepository','team/one');
 button(form,'다음').click();button(form,'프로젝트 만들기').click();await tick();
 assert(saved[2].members.length===1 && saved[2].layout==='single' && location.hash==='#project/mac/one/files','single custom root');
 form=start();input(form,'locationMode','local','change');button(form,'기존 폴더 선택').click();await tick();
 assert(main.querySelector('dialog[aria-label="기존 폴더 그대로 열기"][open]'),'open existing root in place');
 parent.postMessage('PASS '+innerWidth,'*');
})().catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.message,'*'));
"""
        with tempfile.TemporaryDirectory() as tmp:
            temp=Path(tmp)
            html=(live/'studio.html').read_text()
            css='<style>'+html.split('<style>')[1].split('</style>')[0]+'</style>'
            for file in (ROOT/'style.css',live/'studio-ui.css',live/'project-groups.css'):
                css+=f'<link rel="stylesheet" href="{file.as_uri()}">'
            js=''.join(f'<script src="{(live/n).as_uri()}"></script>' for n in ('dev_services.js','project_ops.js','personal_live.js','project_groups.js'))
            (temp/'wizard.html').write_text('<!doctype html><meta charset="utf-8">'+css+'<main id="app"></main><p id="err"></p>'+js+
                                             '<script>'+studio+'\n'+checks+'</script>')
            outer=temp/'index.html'
            outer.write_text('<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'+
                             ''.join(f'<iframe style="width:{w}px;height:900px" src="wizard.html"></iframe>' for w in (390,1200)))
            verdict=browser_output(outer.as_uri(),temp/'profile',['PASS 390','PASS 1200'])
            self.assertIn('PASS 390',verdict)
            self.assertIn('PASS 1200',verdict)
