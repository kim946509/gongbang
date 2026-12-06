import shutil
import tempfile
import unittest
from pathlib import Path

from test_project_ui import browser_output, CHROME, ROOT


@unittest.skipUnless(CHROME and shutil.which('node'),'requires Chromium')
class DevServicesUITests(unittest.TestCase):
    def test_preview_of_selected_ready_service_and_settings(self):
        script = r"""
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const original=setTimeout;window.setTimeout=(fn,time,...args)=>original(fn,time===2500?45:time,...args);
const expect=(x,reason)=>{if(!x)throw Error(reason)};
async function until(fn,reason){for(let i=0;i<120;i++){if(fn())return;await wait(10)}throw Error(reason)}
function el(tag,text,parent){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;parent?.append(e);return e}
function btn(p,t,f){const b=el('button',t,p);b.type='button';b.onclick=f;return b}
const area=document.querySelector('main');let serviceState='stopped', reads=0,saved,changes=[], release,gate=false,orphan=null;
const base='https://preview.invalid', front=base+'/client', apiUrl=base+'/api-docs';
const definitions=[{name:'frontend',member:'ui',command:'npm run dev',port:3000,hostPort:0,url:front},
 {name:'backend',member:'server',command:'',port:8080,hostPort:0,url:apiUrl}];
async function api(path,body){
 if(path.startsWith('/api/project-views/')){if(body){saved=body;return {revision:8,devServices:body.devServices}}return {revision:7,devServices:definitions}}
 expect(path==='/api/dev-services/group/sample','wrong service path');
 if(orphan!==null){
   if(body){expect(body.name==='retired'&&body.action==='stop','orphan stop only');orphan=false;return {}}
   reads++;return {services:orphan?[{name:'retired',state:'ready',owned:true,ready:true,running:true,url:front,stale:true}]:[]};
 }
 if(body){changes.push(body);if(body.name==='frontend')serviceState=body.action==='stop'?'stopped':'starting';return {}}
 reads++;
 if(gate)await new Promise(resolve=>release=resolve);
 return {services:[{name:'backend',state:'external',ready:true,running:true,owned:false,url:apiUrl,logs:'external'},
 {name:'private',state:'ready',ready:true,owned:true,scope:'local-loopback',url:'http://127.0.0.1:3000/',logs:''},
 {name:'frontend',state:serviceState,ready:serviceState==='ready',running:['ready','starting'].includes(serviceState),owned:serviceState!=='stopped',url:front,logs:'<img alt="untrusted">'}]};
}
const button=(p,t)=>[...p.querySelectorAll('button')].find(e=>e.textContent===t);
const row=t=>[...area.querySelectorAll('.dev-service-row')].find(e=>e.querySelector('strong').textContent===t);
const frame=()=>area.querySelector('iframe');
(async()=>{
 const options={url:base+'/default',dev:{services:definitions,endpoint:'/api/dev-services/group/sample'}};
 await renderWorkspacePreview('/workspace/',area,options);await until(()=>row('frontend'),'inventory');
 expect(!changes.length && frame().src===options.url,'read only initial render');
 expect(button(row('backend'),'중지').disabled && button(row('backend'),'재시작').disabled,'external lifecycle');
 expect(button(row('private'),'미리보기').disabled,'device loopback');
 expect(!row('frontend').querySelector('img')&&row('frontend').querySelector('pre').textContent.includes('<img'),'safe logs');
 button(row('frontend'),'실행 후 미리보기').click();await until(()=>row('frontend').textContent.includes('시작 중'),'start pending');
 expect(changes.length===1&&changes[0].name==='frontend'&&changes[0].action==='start'&&frame().src===options.url,'only selected started');
 expect(button(row('frontend'),'실행').disabled&&button(row('frontend'),'재시작').disabled,'no repeated launch while starting');
 serviceState='ready';await until(()=>frame().src===front,'auto show when ready');
 const held=frame(),count=reads;await until(()=>reads>count,'poll again');expect(held===frame(),'poll preserves iframe');
 button(row('backend'),'미리보기').click();await until(()=>frame().src===apiUrl,'specific swagger');
 button(area,'기본 미리보기로').click();await until(()=>frame().src===options.url,'recover URL mode');
 button(row('frontend'),'중지').click();await until(()=>!button(row('frontend'),'실행').disabled,'stopped');
 button(row('frontend'),'실행 후 미리보기').click();await until(()=>row('frontend').textContent.includes('시작 중'),'second pending');
 button(row('backend'),'미리보기').click();serviceState='ready';await wait(110);expect(frame().src===apiUrl,'later choice wins');
 gate=true;await until(()=>release,'in-flight poll');area.dispatchEvent(new Event('studio:dispose'));release();const after=reads;await wait(120);
 expect(reads===after&&!frame(),'disposed poll');
 ProjectDevServices.configure(area,{project:'sample',preferences:{revision:7,devServices:definitions},members:[{name:'ui'},{name:'server'}]});
 const form=area.querySelector('dialog[open] form');const fields=form.querySelectorAll('.dev-service-fields fieldset');
 expect(fields[0].querySelector('[name=devMember]').value==='ui'&&fields[1].querySelector('[name=devMember]').value==='server','keep member binding');
 button(fields[1],'서비스 제외').click();button(form,'저장').click();await until(()=>saved,'saved');
 expect(Object.keys(saved).sort().join()==='devServices,revision'&&saved.revision===7&&saved.devServices.length===1,'CAS service only');
 orphan=true;gate=false;area.replaceChildren();
 const end=ProjectDevServices.panel(area,{endpoint:'/api/dev-services/group/sample',services:[],launchPreview:true},()=>{});
 await until(()=>row('retired'),'discover remaining execution after last definition removed');
 expect(button(row('retired'),'실행').disabled&&button(row('retired'),'재시작').disabled&&button(row('retired'),'미리보기').disabled&&
   !button(row('retired'),'중지').disabled,'stale owned service is stop-only');
 button(row('retired'),'중지').click();await until(()=>!row('retired'),'orphan stopped');const idle=reads;
 await wait(140);expect(reads===idle,'empty state is not polled');end();
 parent.postMessage('PASS','*');
})().catch(e=>parent.postMessage('FAIL '+e.message,'*'));
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            assets=''.join(f'<script src="{(ROOT/"live"/name).as_uri()}"></script>' for name in ('project_views.js','dev_services.js','project_preview.js'))
            page=root/'preview.html'
            page.write_text('<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="frame-src \'none\'"><main></main>'+assets+'<script>'+script+'</script>')
            for width in (390,1200):
                with self.subTest(width=width):
                    outer=root/'outer.html';outer.write_text(f'<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script><iframe width="{width}" height="900" src="preview.html"></iframe>')
                    self.assertEqual(browser_output(outer.as_uri(),root/f'p{width}',['PASS']).strip(),'PASS')
