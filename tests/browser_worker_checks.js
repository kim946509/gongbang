'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const os=require('node:os');
const net=require('node:net');
const {RoomBrowser,publicIP,webURL,resolvePublic,connectProxy}=require('../live/browser_worker.js');
async function network(){
  for(const ip of ['0.0.0.0','127.0.0.1','10.2.3.4','192.168.1.1','169.254.169.254','100.64.0.1','192.0.2.2','::1','::ffff:127.0.0.1','fd01::123','fe80::1','2001:db8::1','2002::1','64:ff9b::1','ff02::1'])assert.equal(publicIP(ip),false,ip);
  for(const ip of ['1.1.1.1','2606:4700:4700::1111'])assert.equal(publicIP(ip),true,ip);
  for(const raw of ['http://example.com','file:///etc/hosts','https://2130706433','https://127.1:443','https://[::1]/','https://public.test','https://www.example.com:8443','https://foo:pass@example.org'])assert.throws(()=>webURL(raw));
  await assert.rejects(()=>resolvePublic('example.org',async()=>[{address:'8.8.8.8'},{address:'10.0.0.1'}]));
  const proxy=await connectProxy();
  async function connect(host,secret){
    const auth=Buffer.from(proxy.user+':'+secret).toString('base64');
    return new Promise((resolve,reject)=>{const sock=net.connect(proxy.port,'127.0.0.1',()=>sock.write(
      'CONNECT '+host+':443 HTTP/1.1\r\nHost: '+host+'\r\nProxy-Authorization: Basic '+auth+'\r\n\r\n'));
      sock.once('data',d=>{resolve(d.toString().split(' ')[1]);sock.destroy();});sock.once('error',reject);});
  }
  assert.equal(await connect('example.org','wrong'),'407');
  try{assert.equal(await connect('127.0.0.1',proxy.pass),'403');}finally{proxy.close();}
}
const page='https://www.instagram.com/';
const html=`<!doctype html><title>Workshop</title>
<a href="/guide/">Guide</a><a href="https://example.org/">Elsewhere</a><a href="/login/">Sign In</a>
<label>Draft <input id="entry"></label>
<dialog open role="dialog"><h2>Create new post</h2>
<a href="/workshopuser/">workshopuser</a>
<img style="width:120px;height:120px" src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAuMB6t5pYXQAAAAASUVORK5CYII=">
<input id="media" type="file"><textarea aria-label="Write a caption"></textarea>
<button id="next" onclick="this.hidden=true">Next</button>
<button id="share" onclick="document.body.dataset.shared='yes'">Share</button></dialog>`;
async function chrome(){
  const b=new RoomBrowser();
  const media=await fs.mkdtemp(path.join(await fs.realpath(os.tmpdir()),'gb-staged-fixture-'));
  process.env.GONGBANG_BROWSER_MEDIA_DIR=media;
  let profile;
  try{
    await b.start();profile=b.home;
    const normal=b.event.bind(b);
    b.event=e=>{
      if(e.method==='Fetch.requestPaused'&&e.params.resourceType==='Document'&&e.params.request.url.startsWith(page)){
        // Fulfill this synthetic document inside the test's attached CDP client. No HTTP fixture listener.
        const body=e.params.request.url===page?html:'<!doctype html><title>Guide</title><p>Second page</p>';
        b.page('Fetch.fulfillRequest',{requestId:e.params.requestId,responseCode:200,
          responseHeaders:[{name:'Content-Type',value:'text/html; charset=utf-8'}],body:Buffer.from(body).toString('base64')}).catch(()=>{});
      }else normal(e);
    };
    const nav=()=>b.page('Page.navigate',{url:page});
    await b.page('Page.navigate',{url:page+'guide/'});
    assert.equal((await b.op({op:'links'})).passages,undefined);
    b.publicReading=true;
    assert.deepEqual((await b.op({op:'links'})).passages,['Second page']);
    await b.op({op:'scroll',dy:40});
    assert.equal((await b.op({op:'links'})).passages,undefined);
    await nav();
    const frame=await b.op({op:'frame'});assert.equal(frame.origin,new URL(page).origin);assert.equal(frame.width,1000);assert.match(frame.image,/^data:image\/jpeg;base64,/);
    const evaluate=async expr=>(await b.page('Runtime.evaluate',{expression:expr,returnByValue:true})).result.value;

    await evaluate("document.querySelector('#entry').focus()");
    await assert.rejects(()=>b.op({op:'text',text:'no',expectedOrigin:'https://example.org'}));
    assert.equal(await evaluate('entry.value'),'');
    await b.op({op:'text',text:'hello',expectedOrigin:new URL(page).origin});assert.equal(await evaluate('entry.value'),'hello');
    assert.equal((await b.op({op:'composeState'})).canShare,false);
    const upload=path.join(media,'fixture.png');
    await fs.writeFile(upload,Buffer.from('plain fixture'),{mode:0o600});
    await assert.rejects(()=>b.op({op:'chooseMedia',path:upload}));
    await fs.writeFile(upload,Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAuMB6t5pYXQAAAAASUVORK5CYII=','base64'));
    await fs.symlink(upload,path.join(media,'link.png'));
    await assert.rejects(()=>b.op({op:'chooseMedia',path:path.join(media,'link.png')}));
    await b.op({op:'chooseMedia',path:upload,expectedOrigin:new URL(page).origin});
    assert.equal(await evaluate('document.querySelector("#media").files[0].name'),'fixture.png');
    await b.op({op:'caption',text:'Caption A'});assert.equal(await evaluate('document.querySelector("textarea").value'),'Caption A');
    const first=await b.op({op:'composeState'});assert.equal(first.canShare,true);
    assert.ok(!JSON.stringify(first).includes('workshopuser'));assert.ok(!JSON.stringify(first).includes('Caption A'));
    await evaluate("document.querySelector('textarea').value='Edited by owner'");
    await assert.rejects(()=>b.op({op:'share',composeToken:first.composeToken}));
    await b.op({op:'next'});
    const second=await b.op({op:'composeState'});
    await b.op({op:'share',composeToken:second.composeToken});
    assert.equal(await evaluate('document.body.dataset.shared'),'yes');
    await assert.rejects(()=>b.op({op:'share',composeToken:second.composeToken}));
    await b.op({op:'chooseMedia',path:upload,expectedOrigin:new URL(page).origin});
    await evaluate("document.querySelector('h2').innerText='Create story';document.querySelector('#share').innerText='Share to your story'; document.querySelector('textarea').remove()");
    const story=await b.op({op:'composeState'});assert.equal(story.kind,'story');assert.equal(story.canShare,true);
    await evaluate("document.querySelector('#share').innerText='Send to'");
    assert.equal((await b.op({op:'composeState'})).canShare,false);
    await assert.rejects(()=>b.op({op:'share',composeToken:story.composeToken}));
    await evaluate("document.querySelector('#share').innerText='Your story'; delete document.body.dataset.shared");
    const approvedStory=await b.op({op:'composeState'});
    await b.op({op:'share',composeToken:approvedStory.composeToken});assert.equal(await evaluate('document.body.dataset.shared'),'yes');
    await evaluate('document.querySelector("dialog").remove()');
    const links=await b.op({op:'links'});assert.deepEqual(links.links.map(l=>l.label),['Guide']);
    await b.op({op:'scroll',dy:100});await assert.rejects(()=>b.op({op:'follow',linkId:links.links[0].id}));
    const relisted=await b.op({op:'links'});
    await b.op({op:'follow',linkId:relisted.links[0].id});assert.equal((await b.op({op:'links'})).title,'Guide');
    await nav();assert.deepEqual(await b.op({op:'links'}),{sensitive:true,title:'',links:[]});
    await evaluate('document.querySelector("dialog").remove()');
    assert.deepEqual(await b.op({op:'links'}),{sensitive:true,title:'',links:[]});
  }finally{await b.close();await fs.rm(media,{force:true,recursive:true});}
  await assert.rejects(()=>fs.stat(profile));
}
(async()=>{await network();if(process.argv[2]==='chrome')await chrome();})().catch(e=>{console.error(e);process.exitCode=1;});
