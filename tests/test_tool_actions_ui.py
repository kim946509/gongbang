"""Check installed cards and the install dialog against the native catalog contract."""
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import CHROME, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"), "requires Chromium and Node")
class CatalogToolActions(unittest.TestCase):
    def test_marketplace_select_install_remove_and_cancel(self):
        code = (Path(__file__).resolve().parents[1]/"live/catalog_live.js").read_text()
        fixture = """
const sample={name:'Sample',kind:'plugin',engine:'Codex CLI',selector:'sample@qa',target:'plugin/sample@qa',
              revision:'version',path:'qa',source:'',version:'1',description:''};
let installed=false,operations=[];
async function api(path,body){
  if(path==='/api/catalog/tools')return {tools:[],hosts:[{id:'mac',name:'Mac',warnings:[],items:[],managed:{},online:true}]};
  if(path.endsWith('/marketplace')){
    const match=(body.mode==='installed')===installed && (!body.query || 'sample@qa'.includes(body.query));
    return {items:match?[{...sample,operation:installed?'remove':'install',state:installed?'installed':'absent'}]:[],count:+match};
  }
  if(path.endsWith('/native')&&body.target===sample.target&&body.revision===sample.revision){
    operations.push(body.action);installed=body.action==='install';return {};
  }
  throw Error(path);
}
"""
        checks = """
const root=document.querySelector('main'), qs=s=>root.querySelector(s);
const find=(root,text)=>[...root.querySelectorAll('button')].find(b=>b.textContent===text);
const wait=async f=>{for(let i=0;i<100;i++){if(f())return;await new Promise(r=>setTimeout(r,10))}throw Error('missing '+f)};
async function run(){
  renderCatalog('tools',root);await wait(()=>find(root,'도구 설치'));
  find(root,'도구 설치').click();
  const picker=qs('dialog [aria-label="설치할 플러그인"]');
  await wait(()=>picker.options.length===2);
  if(picker.value)throw Error('implicit install target');
  picker.value=sample.selector;find(qs('dialog[open]'),'설치').click();
  await wait(()=>qs('.catalog-card')&&find(qs('.catalog-card'),'삭제'));
  find(qs('.catalog-card'),'삭제').click();find(qs('dialog[open]'),'취소').click();
  if(!installed||operations.length!==1)throw Error('cancel mutated profile');
  find(qs('.catalog-card'),'삭제').click();find(qs('dialog[open]'),'삭제').click();
  await wait(()=>!qs('.catalog-card')&&!qs('dialog[open]'));
  if(operations.join()!=='install,remove')throw Error('wrong operations');
}
run().then(()=>document.querySelector('output').textContent='PASS').catch(e=>document.querySelector('output').textContent='FAIL '+e.message);
"""
        with tempfile.TemporaryDirectory() as directory:
            work=Path(directory)
            page=work/"tools.html"
            page.write_text('<meta charset="utf-8"><main></main><output></output><script>'+fixture+code+checks+'</script>')
            self.assertEqual(browser_output(page.as_uri(),work/"chrome",["PASS"]).strip(),"PASS")

    def test_named_candidate_refresh_and_source_resolution(self):
        root=Path(__file__).resolve().parents[1]/'live'
        checks=r"""
const area=document.querySelector('main'),seen=[];let entries=[];
function el(tag,text,parent){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;parent?.append(n);return n}
function btn(parent,text,onClick){const b=el('button',text,parent);b.onclick=onClick;return b}
async function api(path,body){
 if(path!=='/api/discovery/tools')throw Error(path);
 if(body){seen.push(body);if(body.action==='resolve')entries=entries.map(row=>({...row,repository:body.repository}));else throw Error('unexpected change')}
 return entries;
}
const tick=()=>new Promise(resolve=>setTimeout(resolve,25));
const button=text=>[...area.querySelectorAll('button')].find(b=>b.textContent===text);
(async()=>{
 await renderDiscovery('tools',area);
 entries=[{id:'a'.repeat(32),name:'eli5',repository:'',description:'어려운 개념을 쉽게 설명합니다.'}];
 area.querySelector('.catalog-candidates').dispatchEvent(new Event('studio:candidates-changed'));await tick();
 const card=area.querySelector('.catalog-card');
 if(card.querySelector('a')||!card.textContent.includes('출처 미확인')||!card.textContent.includes('어려운 개념')||button('카탈로그에 추가'))throw Error('unverified candidate');
 card.querySelector('input').value='example/eli5';button('출처 연결').click();await tick();
 if(seen.length!==1||seen[0].id!=='a'.repeat(32)||!button('카탈로그에 추가')||area.querySelector('.catalog-card a').href!=='https://github.com/example/eli5')throw Error('source association');
 document.querySelector('output').textContent='PASS';
})().catch(e=>document.querySelector('output').textContent='FAIL '+e.message);
"""
        with tempfile.TemporaryDirectory() as directory:
            work=Path(directory);page=work/'candidate.html'
            page.write_text('<meta charset="utf-8"><main></main><output></output>'+
                            f'<script src="{(root/"discovery.js").as_uri()}"></script><script>'+checks+'</script>')
            self.assertEqual(browser_output(page.as_uri(),work/'profile',['PASS']).strip(),'PASS')
