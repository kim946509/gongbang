"""Check the live IDE layout and editor actions in Chrome at desktop and phone widths."""
from pathlib import Path
import shutil
import tempfile
import unittest
from test_project_ui import CHROME, ROOT, browser_output


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class SourceIdeBrowser(unittest.TestCase):
    def test_layout_dock_tabs_and_unsaved_preview(self):
        helpers = (ROOT / 'live/studio.js').read_text().split('async function projectList(')[0]
        checks = r"""
const files={'index.html':'<h1>disk</h1><link rel="stylesheet" href="site.css">','site.css':'h1{color:red}','src/demo.py':'print(1)'};
const terminalCalls=[],paths=[];
async function api(path,body){
 paths.push(path);
 if(path.endsWith('/files'))return Object.keys(files);
 if(path.endsWith('/read'))return {text:files[body.path],revision:'original'};
 if(path.endsWith('/save')){files[body.path]=body.text;return {revision:'saved'};}
 if(path.startsWith('/api/terminal/')){terminalCalls.push(body);return {available:true,active:false,message:'테스트 연결 대기'};}
 throw Error(path);
}
const tick=()=>new Promise(r=>setTimeout(r,0));
const check=(ok,message)=>{if(!ok)throw Error(message);};
const q=s=>document.querySelector(s);
const click=async(selector,button)=>{[...q(selector).querySelectorAll('button')].find(b=>b.textContent===button).click();await tick();};
(async()=>{
 const area=q('#editor');await sourceWorkbench('/api/projects/mac/demo/',area);
 const frame=q('.source-ide-layout'),tree=q('.ide-files'),center=q('.ide-center'),chat=q('.ide-chat');
 const b=n=>n.getBoundingClientRect();
 if(innerWidth>1030){
  check(b(tree).right<=b(center).left+1 && b(center).right<=b(chat).left+1,'desktop column placement');
  check(getComputedStyle(center).backgroundColor==='rgb(25, 25, 25)' && getComputedStyle(chat).backgroundColor==='rgb(34, 35, 34)','dark editor and original IDE sidebar');
 }else{
  check(b(tree).bottom<=b(center).top+1 && b(center).bottom<=b(chat).top+1,'stacked mobile IDE');
  check(b(frame).right<=innerWidth+1,'mobile horizontal spill');
 }
 const surface=q('.interactive-terminal');
 check(q('.ide-terminal').open && surface && surface.querySelector('input[type=password]') && getComputedStyle(surface).paddingTop==='0px','native dock and padding');
 check(terminalCalls.length===1 && !terminalCalls[0] && surface.textContent.includes('이메일로 확인 코드 받기') && surface.querySelector('form').hidden && !surface.querySelector('iframe'),'owner gate in dock');
 await click('.ide-tree','site.css');
 function input(text){const mirror=q('textarea[aria-label="소스 편집"]');mirror.value=text;mirror.dispatchEvent(new Event('input'));}
 input('h1 {color:rgb(7,81,31)}');
 const toggle=q('.ide-explorer-toggle'),content=q('.cm-content'),openTab=q('.ide-file-tab [aria-pressed=true]'),dock=q('.ide-terminal');
 const before=b(center),requests=paths.length;
 check(toggle.type==='button' && toggle.getAttribute('aria-controls')===tree.id &&
       toggle.getAttribute('aria-expanded')==='true','accessible explorer disclosure');
 toggle.focus();toggle.click();
 check(document.activeElement===toggle,'explorer activation keeps keyboard focus');
 await tick();
 check(tree.hidden && tree.getClientRects().length===0 && toggle.getAttribute('aria-expanded')==='false' &&
       toggle.ariaLabel==='파일 탐색기 펼치기','collapsed tree and disclosure state '+JSON.stringify([tree.hidden,tree.getClientRects().length,toggle.ariaLabel]));
 check(q('.cm-content')===content && content.textContent.includes('rgb(7,81,31)') &&
       q('.ide-file-tab [aria-pressed=true]')===openTab && openTab.hasAttribute('data-dirty'),'edited buffer survived');
 check(dock===q('.ide-terminal') && dock.open && q('.interactive-terminal')===surface &&
       terminalCalls.length===1 && requests===paths.length,'no remount or API fetch');
 check(innerWidth>1030 ? b(center).width>before.width+100 : b(center).top<before.top-30,'space reclaimed');
 toggle.click();await tick();
 check(!tree.hidden && toggle.getAttribute('aria-expanded')==='true' && surface===q('.interactive-terminal') &&
       q('.ide-tree [aria-current=page]')?.title==='site.css','restore selected file');
 await click('.file-tabs','index.html');input('<h1>unsaved</h1><link rel="stylesheet" href="site.css">');
 await click('.source-actions','미리보기');const dialog=q('dialog');
 const preview=dialog.querySelector('iframe');
 const waitFrame=()=>new Promise((resolve,reject)=>{
  let count=0;const loop=setInterval(()=>{if(preview.srcdoc.includes('unsaved') && preview.srcdoc.includes('data:text/css;base64,')){clearInterval(loop);resolve();}
   else if(++count>40){clearInterval(loop);reject(Error('preview did not use open buffers'));}},20);
 });await waitFrame();
 await click('dialog','모바일');check(preview.style.width==='390px','preview width');dialog.close();await tick();
 check(files['index.html'].includes('disk'),'preview wrote host file');
 await click('.source-actions','저장');check(files['index.html'].includes('unsaved'),'save current file');
 await click('.ide-tree','demo.py');check(q('.ide-path>span').textContent.includes('src　›　demo.py'),'breadcrumbs');
 q('[aria-label="src/demo.py 닫기"]').click();check(!q('[aria-label="src/demo.py 닫기"]'),'per-file close');
 const full=q('.source-actions button:last-child');
 async function toggleFullscreen(){
  full.click();
  for(let n=0;n<100 && full.disabled;n++)await new Promise(done=>setTimeout(done,20));
  check(!full.disabled,'fullscreen request pending');
 }
 await toggleFullscreen();
 check(document.fullscreenElement===frame || frame.classList.contains('ide-expanded'),'full screen');
 await toggleFullscreen();check(!document.fullscreenElement && !frame.classList.contains('ide-expanded'),'exit full screen');
 area.dispatchEvent(new Event('studio:dispose'));
 area.replaceChildren();paths.length=0;const base='/api/project-groups/aligned/workspace/';
 await sourceWorkbench(base,area,{project:'aligned',host:'group',directory:'/Developer/native-root'});
 check(q('.ide-files>b').textContent==='native-root' && paths.includes(base+'files') && paths.includes(base+'read') &&
       paths.includes('/api/terminal/group/aligned') && !paths.some(path=>path.startsWith('/api/projects/')),'physical root source and dock');
 input('group content');await click('.source-actions','저장');check(paths.includes(base+'save'),'physical root save');
 area.dispatchEvent(new Event('studio:dispose'));
 parent.postMessage('PASS '+innerWidth,'*');
})().catch(error=>parent.postMessage('FAIL '+innerWidth+' '+error.message,'*'));
"""
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            root = ROOT / 'live'
            html = (root / 'studio.html').read_text()
            styles = ''.join('<style>' + (root / n).read_text() + '</style>' for n in ('ui-components.css',))
            styles += '<style>' + (ROOT / 'style.css').read_text() + '</style>'
            styles += '<style>' + html.split('<style>')[1].split('</style>')[0] + '</style>'
            for name in ('studio-ui.css', 'design-layout.css', 'project-views.css', 'source-ide.css'):
                if (root / name).exists():
                    styles += '<style>' + (root / name).read_text() + '</style>'
            scripts = ''.join(f'<script src="{(root / n).as_uri()}"></script>' for n in ('source_editor.js','project_preview.js','terminal_live.js'))
            (folder/'frame.html').write_text('<!doctype html><meta charset="utf-8">'+styles+'<main id="app"><div class="desk-columns"><div id="editor" class="panel"></div><section class="panel screen-chat"></section></div></main><p id="err"></p>'+scripts+'<script>'+helpers+'\n'+checks+'</script>')
            outer = '<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'
            for width in (390, 1200):
                outer += f'<iframe allowfullscreen style="width:{width}px;height:1100px" src="frame.html"></iframe>'
            page = folder/'index.html'
            page.write_text(outer)
            verdict = browser_output(page.as_uri(),folder/'profile',['PASS 390','PASS 1200'])
            self.assertIn('PASS 390',verdict)
            self.assertIn('PASS 1200',verdict)
