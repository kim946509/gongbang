"""Recover a mounted project explorer after the owner selects its root on the Mac."""
import shutil
import tempfile
import unittest
from pathlib import Path

from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which('node'), 'Chromium and Node required')
class FolderAccessUiTest(unittest.TestCase):
    def test_denial_cancel_grant_and_read_in_place(self):
        studio = ROOT / 'live'
        helpers = (studio / 'studio.js').read_text().split('async function projectList(')[0]
        checks = """
let allowed=false, requests=0, terminals=0;
const base='/api/project-groups/atlas/';
window.renderTerminal=()=>terminals++;
async function api(address,body){
  if(address===base+'workspace/files'){
    if(allowed)return ['docs/source.md'];
    throw Object.assign(Error('권한 필요'),{code:'folder_permission'});
  }
  if(address===base+'authorize-root' && JSON.stringify(body)==='{}'){requests++;return {status:'pending'}}
  if(address===base+'folder-access'){
    if(!requests)return {status:'idle'};
    if(requests===1)return {status:'cancelled',message:'폴더 선택을 취소했습니다.'};
    allowed=true;return {status:'approved'};
  }
  if(address===base+'workspace/read' && body.path==='docs/source.md')return {text:'actual source',revision:'one'};
  throw Error('Unexpected '+address);
}
const assert=(v,m)=>{if(!v)throw Error(m)};
async function waitFor(test){for(let i=0;i<160;i++){if(test())return;await new Promise(r=>setTimeout(r,25));}throw Error('timed out');}
(async()=>{
 const area=document.querySelector('#editor');
 await sourceWorkbench(base+'workspace/',area,{directory:'/Developer/atlas',members:[{folder:'docs'}]});
 const q=s=>area.querySelector(s);
 const choose=q('.ide-source-notice button');
 assert(choose && !choose.hidden && q('.ide-editor').hidden && q('.ide-tree').textContent.includes('docs'),'missing recovery view');
 assert(terminals===0,'terminal opened without a readable source');
 choose.click();
 await waitFor(()=>q('.ide-source-notice').textContent.includes('취소') && !choose.disabled);
 choose.click();
 await waitFor(()=>q('.ide-source-notice').hidden);
 assert(q('.cm-content').textContent==='actual source' && q('.ide-tree button').title==='docs/source.md','actual files after consent');
 assert(terminals===1 && requests===2 && !q('.ide-editor').hidden,'dock or editor not recovered');
 area.dispatchEvent(new Event('studio:dispose'));
 document.querySelector('output').textContent='PASS';
})().catch(e=>document.querySelector('output').textContent='FAIL '+e.message);
"""
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            page=folder/'index.html'
            page.write_text(f'<meta charset="utf-8"><output></output><div id="app"><div id="editor"></div></div><p id="err"></p><script src="{(studio/"source_editor.js").as_uri()}"></script><script>{helpers}\n{checks}</script>')
            self.assertEqual(browser_output(page.as_uri(),folder/'chrome',['PASS']).strip(),'PASS')
