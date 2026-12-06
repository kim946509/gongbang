import concurrent.futures
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_project_ui import browser_output, CHROME, ROOT

sys.path.insert(0, str(ROOT / "live"))
import project_views as views


class ProjectViewStorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, GONGBANG_DATA=temp.name, GONGBANG_ORIGIN="https://studio.example")
        env.start()
        self.addCleanup(env.stop)
        self.route = ["api", "project-views", "mac", "샘플"]

    def write(self, rev=0, tabs=None, url=""):
        return views.request("POST", self.route, {"revision": rev, "hiddenTabs": tabs or [], "previewUrl": url})

    def test_reset_keeps_monotonic_revision_and_isolation(self):
        self.assertFalse(views.request("GET", self.route, {})["configured"])
        saved = self.write(0, ["preview", "git"], "https://demo.example:8443/page?q=cat#r")
        self.assertEqual(saved, views.request("GET", self.route, {}))
        self.assertEqual(saved["hiddenTabs"], ["git", "preview"])
        self.assertTrue(saved["configured"])
        for host, name in [("mini", "샘플"), ("mac", "other")]:
            state = views.request("GET", ["api", "project-views", host, name], {})
            self.assertEqual(state, {"revision":0, "configured":False, "hiddenTabs":[], "previewUrl":""})
        with self.assertRaisesRegex(ValueError, "다른 창"):
            self.write(0, ["info"])
        reset = views.request("POST", self.route, {"revision":1, "reset":True})
        self.assertEqual(reset, {"revision":2, "configured":False, "hiddenTabs":[], "previewUrl":""})
        with self.assertRaisesRegex(ValueError, "다른 창"):
            self.write(0)
        self.assertEqual(self.write(2)["revision"], 3)
        self.assertTrue(self.write(3)["configured"])

    def test_address_and_tab_mutations_are_independent(self):
        def edit(rev, **change):
            return views.request("POST", self.route, {"revision":rev, **change})
        first = edit(0, previewUrl="https://preview.example/diary")
        self.assertFalse(first["configured"])
        tabs = edit(1, hiddenTabs=["architecture"])
        self.assertEqual(tabs["previewUrl"], first["previewUrl"])
        with self.assertRaisesRegex(ValueError, "다른 창"):
            edit(1, previewUrl="")
        reset = edit(2, resetTabs=True)
        self.assertEqual(reset, {**first, "revision":3})
        edit(3, hiddenTabs=["flow"])
        cleared = edit(4, previewUrl="")
        self.assertEqual(cleared, {"revision":5,"configured":True,"hiddenTabs":["flow"],"previewUrl":""})

    def test_parallel_writers_only_one_succeeds(self):
        def attempt(tab):
            try:
                self.write(tabs=[tab])
                return True
            except ValueError as exc:
                self.assertIn("다른 창", str(exc))
                return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(attempt, ["git", "erd"]), [True, False])

    def test_request_and_origin_validation(self):
        self.assertIsNone(views.request("GET", ["api","other"], {}))
        for host, project in [("group","ok"), ("mac","../other"), ("mac",""), ("mini","a/b")]:
            with self.assertRaises(ValueError):
                views.request("GET", ["api","project-views",host,project], {})
        for address in ["javascript:alert(1)", "/a", "//demo.example", "https://user:pw@demo.example",
                        "https://@demo.example", "https://STUDIO.example.:443/page",
                        "https://studio.example:bad/path", "https://x\\@studio.example",
                        "https://%73tudio.example/", "https://bad.exam\nple", "http://0177.1",
                        "http://[::1%25lo0]/", "https://[::1]bad/", "https://faß.example/"]:
            with self.subTest(address=address), self.assertRaises(ValueError):
                self.write(url=address)
        for body in [{"revision":False, "reset":True}, {"revision":0,"reset":False},
                     {"revision":0,"hiddenTabs":["bad"],"previewUrl":""},
                     {"revision":0,"hiddenTabs":["git","git"],"previewUrl":""}]:
            with self.assertRaises(ValueError):
                views.request("POST", self.route, body)
        self.assertEqual(views.preview_url("http://localhost:8181/"), "http://localhost:8181/")
        self.assertEqual(views.preview_url("https://studio.example:8080/path"), "https://studio.example:8080/path")


@unittest.skipUnless(CHROME and shutil.which("node"), "requires Chromium and Node")
class ProjectViewDialogTests(unittest.TestCase):
    def test_project_tabs_and_external_preview(self):
        script = r"""
const path='/api/project-views/mac/'+encodeURIComponent('샘플');
const requests=[], blank={revision:0,configured:false,hiddenTabs:[],previewUrl:''};
let state={...blank},saved,fail=false;
async function api(url,body) {
  if (url!==path) throw Error('route');
  requests.push(body);
  if (!body) return state;
  if(fail) throw Error('다른 창에서 바뀜');
  if(body.revision!==state.revision)throw Error('stale');
  const pair=Object.keys(body).sort().join(',');
  if(pair==='resetTabs,revision')state={...state,configured:false,hiddenTabs:[]};
  else if(pair==='hiddenTabs,revision')state={...state,configured:true,hiddenTabs:body.hiddenTabs};
  else if(pair==='previewUrl,revision')state={...state,previewUrl:body.previewUrl};
  else throw Error('mixed settings');
  return state={...state,revision:state.revision+1};
}
const tick=()=>new Promise(r=>setTimeout(r,10)), assert=(v,s)=>{if(!v)throw Error(s)};
(async()=>{
  const root=document.querySelector('main'), tabs=['files','terminal','preview','architecture'];
  const q=s=>root.querySelector(s),button=text=>[...root.querySelectorAll('button')].find(x=>x.textContent===text);
  const edit=()=>ProjectViews.edit(root,'mac','샘플',state,result=>saved=result,tabs,['preview']);
  const address=()=>ProjectViews.editAddress(root,'mac','샘플',state,result=>saved=result);
  await ProjectViews.load('mac','샘플');assert(requests.length===1&&!requests[0],'fetch');
  assert(!ProjectViews.visible('preview',state,['preview']),'automatic hidden');
  edit();
  assert(q('dialog').open && q('input[value=files]').checked && !q('input[value=preview]').checked,'initial choices');
  assert(!q('input[type=url]')&&q('input[value=architecture]')&&!q('input[value=git]')&&q('dialog').getBoundingClientRect().right<=innerWidth,'eligible tabs in modal');
  q('input[value=preview]').click();q('input[value=terminal]').click();
  button('저장').click();await tick();
  assert(!q('dialog')&&saved.hiddenTabs.join(',')==='terminal'&&!('previewUrl' in requests.at(-1)),'saved visibility alone');
  address();assert(q('input[type=url]')&&!q('fieldset')&&button('기본값 복원').hidden,'address-only modal');
  q('input[type=url]').value='https://user:pw@example.com';button('저장').click();await tick();
  assert(!q('input[type=url]').validity.valid&&requests.length===2,'credentials refused');
  q('input[type=url]').value='https://preview.example/demo';q('input[type=url]').dispatchEvent(new Event('input',{bubbles:true}));
  button('저장').click();await tick();
  assert(saved.previewUrl.endsWith('/demo')&&saved.hiddenTabs.join(',')==='terminal'&&!('hiddenTabs' in requests.at(-1)),'address preserved tabs');
  edit();fail=true;button('저장').click();await tick();assert(q('dialog').open&&q('[role=status]').textContent.includes('다른 창'),'stale save');
  fail=false;state={...state,revision:3,hiddenTabs:['git','terminal']};button('최신 설정 불러오기').click();await tick();
  q('input[value=files]').click();button('저장').click();await tick();
  assert(saved.hiddenTabs.includes('git')&&saved.hiddenTabs.includes('files')&&requests.at(-1).revision===3,'hidden ineligible preserved');
  edit();button('기본값 복원').click();assert(q('input[value=files]').checked&&q('input[value=preview]').checked,'reset draft with active URL');button('취소').click();await tick();
  assert(saved.configured,'cancel retains changes');
  edit();button('기본값 복원').click();button('저장').click();await tick();assert(!saved.configured&&requests.at(-1).resetTabs===true&&saved.previewUrl.endsWith('/demo'),'persist reset keeps URL');
  address();q('input[type=url]').value='';button('저장').click();await tick();assert(!saved.previewUrl&&!ProjectViews.visible('preview',saved,['preview']),'cleared URL');
  parent.postMessage('PASS '+innerWidth,'*');
})().catch(e=>parent.postMessage('FAIL '+innerWidth+' '+e.stack,'*'));
"""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            js = (ROOT / "live/project_views.js").as_uri()
            css = (ROOT / "live/project-views.css").as_uri()
            (work / "frame.html").write_text(f'<meta charset="utf-8"><link rel="stylesheet" href="{css}"><main></main>'
                                            f'<script src="{js}"></script><script>{script}</script>')
            page = work / "checks.html"
            page.write_text('<output></output><script>onmessage=e=>document.querySelector("output").append(e.data+" ")</script>'
                            + ''.join(f'<iframe width="{w}" height="760" src="frame.html"></iframe>' for w in (390,1200)))
            out = browser_output(page.as_uri(), work/"chrome", ["PASS 390","PASS 1200"])
            self.assertIn("PASS 390", out)
            self.assertIn("PASS 1200", out)
