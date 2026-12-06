"""Test the event-driven office in headless Chromium, including native reduced motion."""
import json
from pathlib import Path
import re
import shlex
import shutil
import tempfile
import unittest
from unittest.mock import patch

import test_project_ui as browser

LIVE=Path(__file__).resolve().parents[1]/'live'
PROJECT=dict(kind='project',id='project-b',name='Atlas 담당',screen='project/mac/atlas',
             host='mac',project='atlas',title='Atlas',duty='프로젝트 상태 확인')
AGENTS=[dict(kind='screen',id=str(i),name=f'담당 {i}',screen=f'화면 {i}',duty=f'역할 {i}') for i in range(15)]+[PROJECT]

@unittest.skipUnless(browser.CHROME and shutil.which('node'),'Chromium and Node required')
class OfficeTest(unittest.TestCase):
    def check(self,reduced,width,operations=False,peer_only=False):
        with tempfile.TemporaryDirectory() as tmp:
            temp=Path(tmp)
            chrome=temp/'chrome'
            flags=['--force-prefers-reduced-motion'] if reduced else []
            chrome.write_text('#!/bin/sh\nexec '+shlex.join([browser.CHROME,*flags])+' "$@"\n')
            chrome.chmod(0o700)
            script=(LIVE/'manager_office.js').read_text().replace("'/manager-characters.png'",json.dumps((LIVE/'manager-characters.png').as_uri()))
            page=temp/'index.html'
            checks=r"""
(async()=>{
const assert=(c,m)=>{if(!c)throw Error(m)};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const agents=AGENTS;
const host=document.querySelector('main');
const project=agents.at(-1);
const subject=OPERATIONS?agents.at(-2):project;
const history=sessionStorage.getItem('office-test-completed');
if(history){
 const reopened=renderManagerOffice(host,agents,JSON.parse(history));
 if(OPERATIONS){
   const select=host.querySelector('select');
   select.value=[...select.options].find(o=>o.text.includes('공방 운영팀')).value;
   select.dispatchEvent(new Event('change'));
 }
 const worker=host.querySelector('.manager-office-target[data-agent-id="'+subject.id+'"]');
 assert(worker?.dataset.phase==='idle','reload restores completed job without replay');
 await wait(80);assert(worker.dataset.phase==='idle','restored employee stays idle');
 reopened.dispose();document.querySelector('output').textContent='PASS';return;
}
let office=renderManagerOffice(host,agents,[],{name:'공방 대표',engine:'Codex CLI',duty:'요청을 접수해 담당에게 위임합니다.'});
const pager=()=>host.querySelector('.manager-office-floor');
const target=id=>host.querySelector('[data-agent-id="'+id+'"].manager-office-target');
const captain=()=>host.querySelector('.manager-office-target[data-role="representative"]');
const badge=()=>host.querySelector('.manager-office-badge').textContent;
const chip=name=>[...host.querySelectorAll('.manager-office-chip')].find(b=>b.textContent.includes(name));
const plate=node=>node?.querySelector('.manager-office-nameplate');
const pos=node=>[parseFloat(node.style.left),parseFloat(node.style.top)];
async function until(predicate,label){for(let i=0;i<440;i++){if(predicate())return;await wait(16)}throw Error(label)}
function selectFloor(fragment){
 const option=[...pager().options].find(o=>o.text.includes(fragment));assert(option,'team '+fragment);
 pager().value=option.value;pager().dispatchEvent(new Event('change'));
}
if(PEER_ONLY){
 const first={id:'custom-one',kind:'custom',screen:'agent/custom-one',name:'편집 담당',duty:'문서 편집'};
 const peer={...first,id:'custom-two',screen:'agent/custom-two',name:'검토 담당'};
 const staff=[...agents,first,peer];
 const from={id:6,kind:'delegated',status:'running',runId:'exchange',screen:first.screen,agentId:first.id,text:'설명 검토'};
 const request={...from,id:7,kind:'peer_request',sender:first,recipient:peer,agentId:peer.id,text:'용어 확인'};
 const reply={...request,id:8,kind:'peer_reply',sender:peer,recipient:first,agentId:first.id,text:'용어 검토 완료'};
 office.update(staff,[from,request]);
 const exchange=host.querySelector('.manager-office-exchange');
 assert(pager().selectedOptions[0].text.includes('사용자 에이전트팀') && target(peer.id),'custom peer on correct floor');
 assert(exchange.textContent.includes('협업 요청')&&exchange.querySelector('div').textContent==='편집 담당→검토 담당','request direction');
 await until(()=>target(peer.id).dataset.phase==='working','peer at desk');
 office.update(staff,[from,request,reply]);
 if(!REDUCED){
   await until(()=>target(peer.id).dataset.phase==='to-peer','starts report to peer');
   await until(()=>target(peer.id).dataset.phase==='handoff','reaches lead');
   const [px,py]=pos(target(peer.id)),[lx,ly]=pos(target(first.id));
   assert(Math.abs(px-lx)<12&&Math.abs(py-ly)<5,'peer reports at lead desk');
   await until(()=>target(peer.id).dataset.phase==='idle','peer returns');
 }
 assert(exchange.querySelector('div').textContent==='검토 담당→편집 담당'&&exchange.textContent.includes('동료 보고'),'reply direction');
 exchange.querySelector('button').click();
 assert(host.querySelector('.manager-office-details').textContent.includes('용어 검토 완료')&&badge()==='완료','select actual reporter');
 const request2={...request,id:9,sender:project,recipient:peer,text:'프로젝트 확인'};
 const error={...request2,id:10,kind:'error',sender:peer,recipient:project,text:'호출 실패'};
 office.update(staff,[from,request,reply,request2,error]);
 assert(exchange.textContent.includes('협업 오류')&&badge()==='실패','failed consultation never displays as report');
 exchange.querySelector('button:last-child').click();
 assert(pager().selectedOptions[0].text.includes('프로젝트팀')&&chip(project.name).getAttribute('aria-pressed')==='true','cross-floor recipient');
 office.dispose();document.querySelector('output').textContent='PASS';return;
}
assert(matchMedia('(prefers-reduced-motion: reduce)').matches===REDUCED,'Chromium motion setting');
assert(document.documentElement.clientWidth===WIDTH,'actual viewport');
assert(host.scrollWidth<=host.clientWidth && host.querySelector('canvas').clientWidth>200,'viewport fit');
function luminance(css){
  const c=css.match(/[\d.]+/g).slice(0,3).map(Number).map(n=>n/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
  return c[0]*.2126+c[1]*.7152+c[2]*.0722;
}
const bg=luminance(getComputedStyle(host).backgroundColor);
for(const n of host.querySelectorAll('.manager-office-chip-state,.manager-office-credit')){
  const fg=luminance(getComputedStyle(n).color);
  assert((bg+.05)/(fg+.05)>4.5,'contrast: '+n.className);
}
assert(pager().selectedOptions[0].text.includes('프로젝트팀'),'project team default');
assert(chip(project.name) && plate(target(project.id))?.textContent===project.name,'project employee and label');
assert(plate(captain())?.textContent==='공방 대표' && chip('공방 대표'),'suited representative has a persistent nameplate and roster entry');
captain().click();
assert(badge().includes('Codex CLI') && host.querySelector('.manager-office-details').textContent.includes('담당에게 위임'),'server-provided representative role and engine');
function checkLabels(){
 const stage=host.querySelector('.manager-office-stage').getBoundingClientRect();
 const positions=[];
 for(const target of host.querySelectorAll('.manager-office-target')){
   const name=plate(target).getBoundingClientRect(),body=target.getBoundingClientRect();
   assert(name.width>20 && name.height>8 && name.top>=body.bottom-1,'name below character');
   assert(name.left>=stage.left-1 && name.right<=stage.right+1 && name.bottom<=stage.bottom+1,'unclipped nameplate');
   assert(!positions.some(b=>name.left<b.right-1 && name.right>b.left+1 && name.top<b.bottom-1 && name.bottom>b.top+1),'readable separate nameplates');
   positions.push(name);
 }
}
checkLabels();
selectFloor('공방 운영팀');
assert([...pager().options].filter(o=>o.text.includes('공방 운영팀')).length===1,'single operations floor');
const operationsStaff=agents.filter(a=>a.kind!=='project');
assert(operationsStaff.every(a=>target(a.id)) && !target(project.id),'every operations employee shares the floor');
assert(new Set(operationsStaff.map(a=>pos(target(a.id)).join())).size===operationsStaff.length,'distinct operations seats');
assert(chip(agents[0].name) && plate(target(agents[0].id))?.textContent===agents[0].name,'screen agents and names');
assert(plate(captain())?.textContent==='공방 대표','representative present on operations floor');
checkLabels();
if(!OPERATIONS)selectFloor('프로젝트팀');
const person=()=>target(subject.id);
const task={id:2,kind:'delegated',screen:subject.screen,agent:subject.name,text:'Git 변경 내용 확인',status:'running',runId:'one'};
const rest=pos(person());
office.update(agents,[task]);
assert(host.querySelector('.manager-office-details').textContent.includes(task.text),'actual assignment');
if(REDUCED)assert(person().dataset.phase==='working','reduced motion seats directly');
else await until(()=>person().dataset.phase==='to-desk','walk to desk');
await until(()=>person().dataset.phase==='working','arrives at assigned desk');
const desk=pos(person());assert(desk.join()!==rest.join(),'worker at own desk');
const report={...task,id:3,kind:'result',text:'확인한 수정 파일 한 개'};
office.update(agents,[task,report]);
const phases=[];
if(!REDUCED){
 await until(()=>{
   const phase=person().dataset.phase;
   if(phase==='handoff'){
     const [x,y]=pos(person()),[cx,cy]=pos(captain());
     assert(Math.abs(x-cx)<15 && Math.abs(y-cy)<7,'hands report to the representative');
     checkLabels();
   }
   if(phase!=='working' && phase!==phases.at(-1))phases.push(phase);
   return phase==='idle';
 },'handoff and return');
 assert(phases.join(',')==='to-representative,handoff,returning,idle','real work completed through handoff: '+phases);
}else assert(person().dataset.phase==='idle','reduced motion skips handoff walk');
assert(host.querySelector('.manager-office-details').textContent.includes(report.text),'persisted report');
assert(pos(person()).join()===rest.join(),'returns to original lounge');
office.update(agents,[task,report]);assert(person().dataset.phase==='idle','poll does not replay handoff');
office.dispose();office=renderManagerOffice(host,agents,[task,report]);
if(OPERATIONS)selectFloor('공방 운영팀');
assert(person()?.dataset.phase==='idle','reopened historical results stay idle');
const next={id:4,kind:'delegated',screen:agents[6].screen,runId:'two',status:'running',text:'저장소 확인'};
office.update(agents,[task,report,next]);
assert(chip(agents[6].name)?.getAttribute('aria-pressed')==='true'&&pager().selectedOptions[0].text.includes('공방 운영팀'),'new system assignment navigates to correct floor');
office.update(agents,[task,report,next,{...next,id:5,kind:'error',text:'호스트 연결 실패',status:'failed'}]);
assert(host.querySelector('.manager-office-details').textContent.includes('호스트 연결 실패'),'failure');
office.update(agents,[task,report,{...next,status:'interrupted'}]);
assert(host.querySelector('.manager-office-details').textContent.includes('중단'),'interrupted is not still active');
selectFloor('프로젝트팀');
assert(chip(project.name) && !chip(agents[6].name),'manual navigation');
const fileImage=new Image();fileImage.src=ATLAS;await fileImage.decode();
assert(fileImage.naturalHeight===576&&fileImage.naturalWidth===112,'actual character atlas');
office.dispose();assert(!host.children.length,'disposed');
sessionStorage.setItem('office-test-completed',JSON.stringify([task,report]));location.reload();
})().catch(e=>document.querySelector('output').textContent='FAIL '+e.message);
"""
            checks=checks.replace('AGENTS',json.dumps(AGENTS,ensure_ascii=False)).replace('REDUCED',json.dumps(reduced)).replace('OPERATIONS',json.dumps(operations)).replace('WIDTH',str(width)).replace('ATLAS',json.dumps((LIVE/'manager-characters.png').as_uri())).replace('PEER_ONLY',json.dumps(peer_only))
            studio=(LIVE/'studio.html').read_text()
            styles=''
            for match in re.finditer(r'<style>(.*?)</style>|<link rel="stylesheet" href="/([\w.-]+\.css)"',studio,re.S):
                inline,filename=match.groups()
                if inline is not None:
                    styles+=inline
                else:
                    directory=LIVE.parent if filename=='style.css' else LIVE
                    styles+=(directory/filename).read_text()
            checks+='\nnew MutationObserver(()=>parent.postMessage(document.querySelector("output").textContent,"*")).observe(document.querySelector("output"),{childList:true});'
            page.write_text('<!doctype html><meta charset=utf-8><style>'+styles+'body{display:block;margin:0}.manager-office-host{display:block;width:100%;padding:0}</style><main class="manager-office-host"></main><output></output><script>'+script+'</script><script>'+checks+'</script>')
            outer=temp/'frame.html'
            outer.write_text('<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script><iframe width="'+str(width)+'" height="900" src="index.html"></iframe>')
            with patch.object(browser,'CHROME',str(chrome)):
                self.assertIn('PASS',browser.browser_output(outer.as_uri(),temp/'profile',['PASS']))

    def test_desktop_event_driven_walk(self):
        self.check(False,680)

    def test_full_operations_floor_walk(self):
        self.check(False,620,operations=True)

    def test_phone_reduced_motion(self):
        self.check(True,360)

    def test_peers_report_to_requesting_employee(self):
        for width,reduced in ((620,False),(360,True)):
            with self.subTest(width=width):
                self.check(reduced,width,peer_only=True)
