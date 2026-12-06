"""Check restored catalog arrangements and controls at desktop and phone widths."""
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import CHROME, browser_output

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(CHROME and shutil.which("node"), "requires Chromium and Node")
class CatalogLayout(unittest.TestCase):
    def test_tools_agents_profile_at_two_widths(self):
        fixture = """
const main=document.querySelector('.studio-view');
const copy={id:'fixture',name:'테스트 스킬',kind:'skill',content:'fixture',placements:[]};
const local={id:'mac',name:'Mac',items:[],warnings:[],managed:{},online:true};
let settings={name:'사용자',providers:{},engines:{}};
const system={system:true,id:'s',type:'dialogue',name:'화면 담당',engine:'Hermes',duty:'화면 관리'};
const worker={system:false,id:'w',type:'worker',name:'작업 담당',engine:'Codex CLI',duty:'문서 작성'};
async function api(path,body){
  if(path.endsWith('/marketplace'))return {items:[]};
  if(path.endsWith('/tools'))return {tools:[copy],hosts:[local]};
  if(path.endsWith('/agents'))return {agents:[system,worker],screens:['도구'],bindings:{도구:'s'},providers:{},engines:{}};
  if(path.endsWith('/settings')){
    if(body?.name)settings.name=body.name;
    if(body?.provider)settings.providers[body.provider]={method:body.method,ref:body.ref};
    return settings;
  }
  throw Error(path);
}
function showAccountName(name){document.title=name;}
"""
        checks = """
const test=(v,s)=>{if(!v)throw Error(s)}, button=(p,s)=>[...p.querySelectorAll('button')].find(b=>b.textContent===s);
const tick=()=>new Promise(r=>setTimeout(r,0));
function fits(){test(document.documentElement.scrollWidth<=innerWidth,'overflow '+innerWidth)}
async function run(){
 await renderCatalog('tools',main); await tick(); fits();
 const toolbar=main.querySelector('.toolbar'), kinds=main.querySelector('.tool-kinds');
 test(toolbar.querySelector('[aria-label="설치 위치"]')&&toolbar.querySelector('[type=search]')&&kinds,'tools toolbar');
 button(kinds,'MCP 서버').click();test(!main.querySelector('.tool-results article'),'wrong type filter');
 button(kinds,'스킬').click();test(main.querySelector('.tool-results article'),'missing skill');
 const host=toolbar.querySelector('select');host.value='mac';host.onchange();
 test(!main.querySelector('.tool-results article'),'uninstalled item treated as installed');
 await renderCatalog('agents',main);fits();
 test(main.querySelector('.registry-filters button[aria-pressed=true]').textContent==='시스템 에이전트','system tab');
 test(!button(main.querySelector('article'),'삭제'),'fixed role deletion');
 button(main,'작업 에이전트').click();test(button(main.querySelector('article'),'설정'),'worker settings');
 await renderCatalog('settings',main);fits();
 const form=main.querySelector('#account-profile');form.querySelector('input').value='테스트 이름';form.requestSubmit();await tick();
 test(settings.name==='테스트 이름'&&document.title===settings.name,'inline profile save');
 button(main,'인증 방식 설정').click();test(main.querySelector('dialog[open]'),'credential dialog');
 main.querySelector('dialog[open] select').value='env';main.querySelector('dialog[open] select').onchange();
 main.querySelector('dialog[open] input').value='FIXTURE_KEY';main.querySelector('dialog[open] form').requestSubmit();await tick();
 test(settings.providers.OpenAI.ref==='FIXTURE_KEY','credential save');
}
run().then(()=>parent.postMessage('PASS '+innerWidth,'*')).catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.message,'*'));
"""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for p in [ROOT / "style.css", *sorted((ROOT / "live").glob("*.css"))]:
                shutil.copy2(p, work / p.name)
            links = ''.join('<link rel="stylesheet" href="'+p+'">' for p in
                            ("style.css","studio-ui.css","design-layout.css","catalog-room.css") if (work/p).exists())
            html = ('<!doctype html><meta charset=utf-8>'+links+
                    '<main style="min-width:0;grid-column:1/-1"><section id="app"><div class="studio-view"></div></section></main><script>'+
                    fixture+(ROOT / "live/catalog_live.js").read_text()+checks+'</script>')
            (work / "catalog.html").write_text(html)
            page=work/"index.html"
            page.write_text('<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'+
                            ''.join(f'<iframe src="catalog.html" width="{width}" height="850"></iframe>' for width in (390,1200)))
            verdict=browser_output(page.as_uri(),work/"profile",["PASS 390","PASS 1200"])
            self.assertIn("PASS 390",verdict)
            self.assertIn("PASS 1200",verdict)
