from contextlib import ExitStack
import json
import os
import re
import subprocess
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_project_ui import CHROME, ROOT, browser_output

sys.path.insert(0,str(ROOT/'live'))
import client_preview as preview
import project_groups as groups


class ClientPreviewTest(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.temp=Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.root=self.temp/'Developer'/'sample'
        self.root.mkdir(parents=True)
        self.stack.enter_context(patch.dict(os.environ,GONGBANG_DATA=str(self.temp/'state'),
                                            GONGBANG_IMPORT_ROOTS=str(self.root.parent)))
        self.stack.enter_context(patch.object(groups,'root',return_value=self.temp/'managed'))
        groups.save('sample',dict(revision=0,title='Fixture',directory=str(self.root)),local=True)

    def get(self):
        return preview.request('GET',['api','project-preview','group','sample'],{})

    def post(self,page):
        return preview.request('POST',['api','project-preview','mac','sample'],{'page':page})

    def setup_client(self):
        self.write('package.json',json.dumps({'dependencies':{'next':'1','react':'18'}}))
        self.write('app/page.tsx',"import Link from 'next/link'; export default ()=> <Link href='/note'>Go</Link>")
        self.write('app/note/page.tsx',"export default ()=> <button onClick={e=>{localStorage.setItem('test','yes');e.currentTarget.textContent='saved'}}>note</button>")
        self.write('app/layout.tsx',"import './layout.css'; export default ({children})=><html><body><main>{children}</main></body></html>")
        self.write('app/layout.css','main{color:rgb(1, 2, 3)}')
        modules=self.root/'node_modules'
        modules.mkdir()
        for dependency in ('react','react-dom','scheduler'):
            shutil.copytree(ROOT/'frontend'/'node_modules'/dependency,modules/dependency)

    def write(self,file,text):
        dest=self.root/file
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text(text)

    def test_server_only_and_nested_git_are_not_scanned_for_preview(self):
        self.write('server.py','pass')
        self.write('unbound/.git/HEAD','ref')
        self.write('unbound/private.html','private')
        with patch.object(preview.files,'source_file',wraps=preview.files.source_file) as reads:
            self.assertEqual(self.get()['kind'],'none')
            self.assertEqual([call.args[2]['path'] for call in reads.call_args_list],['package.json'])
        with self.assertRaises(ValueError): self.post('../unbound/private.html')
        with self.assertRaises(ValueError): preview.request('GET',['api','project-preview','mac','../other'],{})
        with self.assertRaises(ValueError): preview.request('GET',['api','project-preview','mini','sample'],{})
        self.write('index.html','One')
        first=self.get()
        self.assertEqual(first['pages'],['index.html'])
        self.write('index.html','Two')
        second=self.get()
        self.assertNotEqual(first['revision'],second['revision'])
        self.write('other.html','Three')
        third=self.get()
        self.assertNotEqual(second['revision'],third['revision'])
        (self.root/'other.html').unlink()
        self.assertEqual(second['revision'],self.get()['revision'])

    def test_group_html_matches_selected_registered_checkouts(self):
        project=self.root.parent/'bundle'
        project.mkdir()
        for name in ('web','unbound'):
            path=project/name
            subprocess.run(['git','init','-q',path],check=True)
            subprocess.run(['git','-C',path,'remote','add','origin','https://github.com/example/'+name+'.git'],check=True)
            (path/'index.html').write_text(name)
        groups.save('web',dict(revision=0,title='Bundle',directory=str(project),members=[
            dict(name='web',folder='web',kind='server',repository='example/web')]))
        route=['api','project-preview','group','web']
        data=preview.request('GET',route,{})
        self.assertEqual(data['pages'],['web/index.html'])
        (project/'web'/'index.html').write_text('changed')
        self.assertNotEqual(preview.request('GET',route,{})['revision'],data['revision'])

    @unittest.skipUnless(preview.binary() and Path('/usr/bin/sandbox-exec').exists(),'Mac preview compiler required')
    def test_source_revision_live_build_scope_and_server_only_fallback(self):
        self.setup_client()
        self.write('misc/private.ts','-----BEGIN PRIVATE KEY-----')
        info=self.get()
        self.assertEqual((info['kind'],info['pages']),('client',['/','/note']))
        doc=self.post('/')
        self.assertNotIn('PRIVATE KEY',doc['html'])
        self.assertEqual(doc['revision'],info['revision'])
        self.write('app/note/page.tsx','export default ()=><section>change-now</section>')
        self.assertNotEqual(self.get()['revision'],info['revision'])
        self.assertIn('change-now',self.post('/note')['html'])
        self.write('secrets/server.ts','"use server"; export const get=()=>42;')
        self.write('app/note/page.tsx',"import {get} from '../../secrets/server'; export default ()=><p>{get()}</p>")
        with self.assertRaises(ValueError): self.post('/note')
        self.write('app/note/page.tsx','export default async function Page(){return <p>server</p>}')
        self.assertNotIn('/note',self.get()['pages'])

    @unittest.skipUnless(preview.binary() and Path('/usr/bin/sandbox-exec').exists(),'Mac preview compiler required')
    def test_compiler_cannot_bundle_outside_dependency_symlink_or_run_project_scripts(self):
        self.setup_client()
        outside=self.temp/'external.js'
        outside.write_text('export default "should-not-be-bundled"')
        target=self.root/'node_modules'/'linked-package'
        target.mkdir()
        (target/'index.js').symlink_to(outside)
        self.write('app/page.tsx',"import data from 'linked-package'; export default ()=><b>{data}</b>")
        self.write('next.config.mjs',"import fs from 'node:fs';fs.writeFileSync("+json.dumps(str(self.temp/'modified'))+",'yes')")
        with self.assertRaises(ValueError): self.post('/')
        self.assertFalse((self.temp/'modified').exists())

    @unittest.skipUnless(CHROME,'Chromium required')
    def test_outer_frame_blocks_navigation_by_the_untrusted_page(self):
        import html
        doc=preview.document("setTimeout(()=>location.replace('data:text/html,unexpected'),50)",'')
        nonce=re.search(r"script-src 'nonce-([^']+)'",doc)[1]
        watch='<script nonce="'+nonce+'">document.addEventListener("securitypolicyviolation",e=>{if(e.violatedDirective==="frame-src")top.postMessage("PASS","*")})</script>'
        doc=doc.replace('</head>',watch+'</head>',1)
        parent=self.temp/'policy.html'
        parent.write_text('<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script>'+
                          '<iframe sandbox="allow-scripts" srcdoc="'+html.escape(doc,quote=True)+'"></iframe>')
        self.assertEqual(browser_output(parent.as_uri(),self.temp/'chrome',['PASS']).strip(),'PASS')

    @unittest.skipUnless(CHROME and preview.binary() and Path('/usr/bin/sandbox-exec').exists(),'Mac Chromium required')
    def test_opaque_browser_render_click_storage_and_csp(self):
        self.setup_client()
        self.write('app/Probe.tsx',"""
          import {useEffect} from 'react';
          export default function Probe(){useEffect(()=>{
            (async()=>{try{
              const link=document.querySelector('a'); if(link.textContent!=='Go')throw Error('missing Link');
              link.click(); await new Promise(r=>setTimeout(r,100));
              const button=document.querySelector('button');button.click();
              if(button.textContent!=='saved'||localStorage.getItem('test')!=='yes')throw Error('state');
              if(getComputedStyle(document.querySelector('main')).color!=='rgb(1, 2, 3)')throw Error('css');
              let opaque=false;try{void top.document}catch(e){opaque=true}
              if(!opaque)throw Error('origin');
              window.addEventListener('securitypolicyviolation',e=>{if(e.violatedDirective==='connect-src')top.postMessage('PASS','*')},{once:true});
              await fetch('https://preview.invalid/unreachable').catch(()=>{});
            }catch(e){top.postMessage('FAIL '+e.message,'*')}})();
          },[]);return null}
        """)
        self.write('app/page.tsx',"import Link from 'next/link';import Probe from './Probe';export default ()=><><Probe/><Link href='/note'>Go</Link></>")
        result=self.post('/')
        # Mimic the studio's sandboxed srcdoc, including the production inner frame.
        shell=self.temp/'preview.html'
        import html
        shell.write_text('<output></output><script>onmessage=e=>document.querySelector("output").textContent=e.data</script>'+
                         '<iframe sandbox="allow-scripts" srcdoc="'+html.escape(result['html'],quote=True)+'"></iframe>')
        self.assertEqual(browser_output(shell.as_uri(),self.temp/'chrome',['PASS']).strip(),'PASS')


if __name__=='__main__':
    unittest.main()
