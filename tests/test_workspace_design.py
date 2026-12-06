"""Compare key screen landmarks against the authored prototype at the same viewport."""
from pathlib import Path
import shutil
import tempfile
import unittest

from test_project_ui import browser_output, CHROME


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(CHROME and shutil.which("node"), "Chromium and Node required")
class WorkspaceDesignTest(unittest.TestCase):
    def test_directory_and_overview_match_reference_layout(self):
        # Measure actual browser layout so placeholder cards or a replacement sidebar fail.
        measure = """
const pause=()=>new Promise(done=>setTimeout(done,25));
(async()=>{
  const screen=location.hash.slice(1);
  const selectors=screen==='projects'?['aside','header','h1','.filters','#cards','.art','.info']:
    ['aside','header','h1','.network','.node','.wire','.work-table'];
  for(let n=0;n<160;n++){
    if(selectors.every(sel=>document.querySelector(sel)) &&
       (document.querySelector('.with-agent')||document.querySelector('.desk-columns')))break;
    await pause();
  }
  const rect=sel=>{const box=document.querySelector(sel).getBoundingClientRect();return [box.x,box.y,box.width,box.height]};
  const measurements=Object.fromEntries(selectors.map(sel=>[sel,rect(sel)]));
  if(screen==='projects' && !document.querySelector('#cards .art canvas'))throw Error('project artwork');
  parent.postMessage({version:document.body.dataset.version,screen,measurements},'*');
})().catch(e=>parent.postMessage({error:e.message},'*'));
"""
        api = """
window.fetch=async(path,options={})=>{
  const names=['project-a','project-b','project-c'];
  const hosts=[{id:'mac',name:'Mac',online:true},{id:'mini',name:'미니 PC',online:true}];
  const data={
    '/api/projects':hosts.map((host,i)=>({host:host.id,projects:i?[]:names})),
    '/api/project-services':names.map(name=>({host:'mac',name,running:true})),
    '/api/operations':{projects:[]}, '/api/hosts':hosts,'/api/catalog/settings':{name:'소유자'},
    '/api/assistant':{agent:null,sessions:[]}
  };
  return new Response(JSON.stringify(data[path]));
};
"""
        compare = """
const results={};onmessage=({data})=>{
  if(data.error){document.querySelector('output').textContent='FAIL '+data.error;return}
  results[data.screen+'-'+data.version]=data.measurements;
  if(Object.keys(results).length!==4)return;
  try{
    for(const screen of ['projects','overview']){
      const ref=results[screen+'-reference'], live=results[screen+'-live'];
      for(const selector of Object.keys(ref)){
        // Vertical content lengths change with real projects, account names and controls.
        // Compare horizontal tracks for every landmark and the main title/header baseline.
        const axes=selector==='header'||selector==='aside'?[0,1,2,3]:
          selector==='h1'?[0,1,3]:selector==='.filters'?[0,1]:[0,2];
        for(const axis of axes)if(Math.abs(ref[selector][axis]-live[selector][axis])>6)
          throw Error([screen,selector,axis,ref[selector],live[selector]].join(' '));
      }
    }
    document.querySelector('output').textContent='PASS';
  }catch(e){document.querySelector('output').textContent='FAIL '+e.message}
};
"""
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            reference, live = work / "reference", work / "live"
            reference.mkdir()
            live.mkdir()
            prototype = ROOT / "design/prototype"
            ref_html = (prototype / "index.html").read_text().replace("../../style.css", "style.css")
            for module in prototype.glob("*.js"):
                if module.name != "workbench.js":
                    shutil.copy(module, reference)
            # The directory and overview do not mount the source editor.
            ref_html = ref_html.replace('src="workbench.js"></script>', '>window.closeWorkbench=()=>{};</script>')
            src = ROOT / "live"
            for filename in ("studio.js", "project_ops.js", "personal_live.js", "studio-icons.svg"):
                shutil.copy(src / filename, live)
            for stylesheet in src.glob("*.css"):
                shutil.copy(stylesheet, live)
            live_html = (src / "studio.html").read_text().split('<script src="/runtime_live.js">')[0]
            live_html = live_html.replace('href="/', 'href="') + '<script>'+api+'</script>'
            for name in ('project_ops', 'personal_live', 'studio'):
                live_html += f'<script src="{name}.js"></script>'
            live_html += '</body></html>'
            for folder, text in ((reference, ref_html), (live, live_html)):
                shutil.copy(ROOT / "style.css", folder)
                (folder / "index.html").write_text(text.replace('<body>', f'<body data-version="{folder.name}">')
                                                  .replace('</head>', '<style>html{overflow-y:scroll}</style></head>')
                                                  .replace('</body>', '<script>'+measure+'</script></body>'))
            outer = '<output></output><script>'+compare+'</script>'
            for page in ("projects", "overview"):
                for version in ("reference", "live"):
                    outer += f'<iframe width="1440" height="900" src="{version}/index.html#{page}"></iframe>'
            index = work / "index.html"
            index.write_text(outer)
            self.assertEqual(browser_output(index.as_uri(), work / "chrome", ["PASS"]).strip(), "PASS")
