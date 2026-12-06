// Shared, room-scoped composer. Raw upload bytes and previews stay out of draft storage.
window.ChatComposer = (() => {
  const limit=4*1024*1024;
  const empty=()=>({mentions:[],attachments:[]});
  const recentKey='studio-recent-mention-ids';
  function recent(){try{return JSON.parse(localStorage.getItem(recentKey))||[]}catch{return []}}
  const key=(scope,id)=>'studio-composer-v1:'+JSON.stringify([scope,id||'']);
  const rows=(metadata,name)=>Array.isArray(metadata?.[name])?metadata[name]:[];
  const fields=metadata=>{
    const mentions=rows(metadata,'mentions').map(m=>m.id),attachmentIds=rows(metadata,'attachments').map(a=>a.id);
    return {...(mentions.length?{mentions}:{}),...(attachmentIds.length?{attachmentIds}:{})};
  };
  function node(parent,tag,text,cls){
    const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;parent.append(n);return n;
  }
  function button(parent,text,label,click){
    const b=node(parent,'button',text);b.type='button';b.ariaLabel=b.title=label;b.onclick=click;return b;
  }
  function isImage(a){return /^(image|png|jpe?g|webp)(\/|$)/i.test(a.kind||a.mime||'') && /\.(png|jpe?g|webp)$/i.test(a.name)}
  function badges(parent,metadata,kind,room){
    if(!rows(metadata,'mentions').length&&!rows(metadata,'attachments').length)return;
    const list=node(parent,'div',undefined,'chat-message-extras');
    for(const m of rows(metadata,'mentions'))node(list,'span','@'+m.name,'chat-mention');
    for(const item of rows(metadata,'attachments')){
      const link=node(list,room?'a':'span',undefined,'chat-file');
      if(room){
        link.href='/api/chat-attachments/'+encodeURIComponent(item.id)+'?'+new URLSearchParams({kind,room});
        if(isImage(item)){const img=node(link,'img');img.alt='';img.loading='lazy';img.src=link.href;link.target='_blank';link.rel='noopener noreferrer'}
        else link.download=item.name;
      }
      node(link,'span',item.name);
    }
  }
  function clear(scope,id){try{sessionStorage.removeItem(key(scope,id))}catch{}}
  function mount(input,bar,{scope,room='',change,attachMenu,closeMenu=()=>{}}){
    const parent=input.parentElement;
    let storageKey=key(scope,room),draft,uploads=0,revision=0,roster,rosterRead,loadId=0,activeIndex=0,query=null;
    const previews=new Map();
    function load(){try{const obj=JSON.parse(sessionStorage.getItem(storageKey));return {mentions:rows(obj,'mentions'),attachments:rows(obj,'attachments'),chosen:!!obj?.chosen||!!obj?.mentions?.length}}catch{return empty()}}
    draft=load();
    const tray=node(parent,'div',undefined,'chat-composer-tray');parent.insertBefore(tray,input);
    const notice=node(tray,'small');notice.setAttribute('role','status');
    const chips=node(tray,'div',undefined,'chat-composer-chips');
    const tools=node(bar,'div',undefined,'chat-composer-tools');bar.prepend(tools);
    const picker=node(parent,'input');picker.type='file';picker.multiple=true;picker.hidden=true;
    picker.accept='image/png,image/jpeg,image/webp,application/pdf,text/*,.json,.log,.yaml,.yml,.md,.toml,.csv,.xml,.kt,.swift,.py,.js,.ts,.jsx,.tsx,.go,.rs,.java,.sql,.css,.html,.c,.cpp,.h,.rb,.sh';
    const plus=button(attachMenu||tools,attachMenu?'파일 첨부':'＋','파일 첨부',()=>{closeMenu();if(!input.disabled)picker.click()});
    const help=node(tray,'span','파일당 4 MiB, 최대 4개. 이미지는 Codex 비전이 읽습니다. PDF는 처음 12쪽에서 최대 12,000자를 읽습니다.','chat-file-help');
    help.id='attach-help-'+crypto.randomUUID();plus.title=help.textContent;plus.setAttribute('aria-describedby',help.id);
    const at=button(tools,'@','담당자 멘션',()=>{if(input.disabled)return;input.focus();if(menu.hidden)open('');else close()});
    const menu=node(parent,'div',undefined,'chat-mention-popup');menu.hidden=true;
    const search=node(menu,'input');search.type='search';search.placeholder='담당자 검색';search.ariaLabel='멘션할 담당자 검색';
    const list=node(menu,'div');list.setAttribute('role','listbox');list.ariaLabel='멘션할 담당자';
    list.id='mention-list-'+crypto.randomUUID();at.setAttribute('aria-controls',list.id);at.setAttribute('aria-expanded','false');
    search.setAttribute('role','combobox');search.setAttribute('aria-controls',list.id);search.setAttribute('aria-expanded','true');
    input.setAttribute('aria-autocomplete','list');
    const note=node(menu,'small');note.setAttribute('role','status');
    const typed=()=>{const pos=input.selectionStart;return input.value.slice(0,pos).match(/(?:^|\s)@([^\s@]{0,80})$/)};
    function close(){menu.hidden=true;query=null;loadId++;at.setAttribute('aria-expanded','false');input.removeAttribute('aria-activedescendant');input.removeAttribute('aria-controls')}
    function persist(){try{if(draft.chosen||draft.attachments.length||draft.mentions.length)sessionStorage.setItem(storageKey,JSON.stringify(draft));else sessionStorage.removeItem(storageKey)}catch{}}
    function revoke(id){const url=previews.get(id);if(url)URL.revokeObjectURL(url);previews.delete(id)}
    function draw(){
      chips.replaceChildren();
      const chip=(item,mention)=>{
        const box=node(chips,'span',undefined,mention?'chat-mention':'chat-file');
        if(!mention&&previews.has(item.id)){const img=node(box,'img');img.alt='';img.src=previews.get(item.id)}
        node(box,'span',(mention?'@':'')+item.name);
        button(box,'×',item.name+' '+(mention?'멘션':'첨부')+' 제거',()=>{
          const list=mention?draft.mentions:draft.attachments;
          list.splice(list.findIndex(r=>r.id===item.id),1);if(!mention)revoke(item.id);else draft.chosen=true;
          persist();draw();change();input.focus();
        });
      };
      draft.mentions.forEach(a=>chip(a,true));draft.attachments.forEach(a=>chip(a,false));
      tray.hidden=!notice.textContent&&!chips.children.length;
    }
    function select(item){
      if(!draft.mentions.some(m=>m.id===item.id)){
        if(draft.mentions.length>=8){note.textContent='한 번에 8명까지 선택할 수 있습니다.';return}
        draft.chosen=true;draft.mentions.push({id:item.id,name:item.name});persist();draw();
      }
      const part=query!==null&&typed();close();
      if(part)input.setRangeText('',input.selectionStart-part[1].length-1,input.selectionStart,'end');
      input.focus();input.dispatchEvent(new Event('input',{bubbles:true}));change();
    }
    function renderOptions(term){
      list.replaceChildren();activeIndex=0;input.removeAttribute('aria-activedescendant');
      const order=recent(),rank=id=>order.includes(id)?order.indexOf(id):Infinity;
      const matches=(roster||[]).filter(m=>[m.name,m.project,m.title,m.screen].filter(Boolean).join(' ').toLocaleLowerCase().includes(term.toLocaleLowerCase()))
        .sort((a,b)=>rank(a.id)-rank(b.id)||a.name.localeCompare(b.name,'ko'));
      note.textContent=matches.length?'':'해당하는 담당자가 없습니다.';
      for(const item of matches){
        const b=button(list,item.name,item.name,()=>select(item));b.setAttribute('role','option');
        b.id=list.id+'-'+list.children.length;b.setAttribute('aria-selected',String(draft.mentions.some(x=>x.id===item.id)));
      }
      mark();
    }
    function mark(){
      [...list.children].forEach((b,i)=>b.classList.toggle('highlighted',i===activeIndex));
      const b=list.children[activeIndex];if(b){
        (search.hidden?input:search).setAttribute('aria-activedescendant',b.id);
        const top=b.getBoundingClientRect().top-list.getBoundingClientRect().top;
        if(top<0)list.scrollTop+=top;else if(top+b.offsetHeight>list.clientHeight)list.scrollTop+=top+b.offsetHeight-list.clientHeight;
      }
    }
    async function open(term,inline=false){
      if(menu.hidden){roster=null;rosterRead=null;list.replaceChildren()}
      query=inline?term:null;menu.hidden=false;at.setAttribute('aria-expanded','true');search.hidden=inline;search.value=term;
      if(inline)input.setAttribute('aria-controls',list.id);
      if(!inline)search.focus();const stamp=++loadId;
      if(!roster){
        note.textContent='담당자 조회 중…';
        try{rosterRead||=api('/api/chat-mentions');const result=await rosterRead;if(stamp!==loadId||!parent.isConnected)return;roster=result.agents||[]}
        catch{if(stamp===loadId)note.textContent='담당자를 불러오지 못했습니다. 다시 열어 주세요.';return}
      }
      if(stamp===loadId)renderOptions(inline?term:search.value);
    }
    search.oninput=()=>{if(roster)renderOptions(search.value)};
    function keys(event){
      if(menu.hidden||event.isComposing||event.keyCode===229)return;
      if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();close();input.focus();return}
      const len=list.children.length;
      if(!len||!['ArrowDown','ArrowUp','Enter'].includes(event.key))return;
      event.preventDefault();event.stopImmediatePropagation();
      if(event.key==='Enter'){list.children[activeIndex].click();return}
      activeIndex=(activeIndex+(event.key==='ArrowDown'?1:-1)+len)%len;mark();
    }
    input.addEventListener('keydown',keys,true);search.addEventListener('keydown',keys);
    input.addEventListener('input',e=>{if(e.isComposing)return;const match=typed();if(match)open(match[1],true);else close()});
    parent.addEventListener('focusout',e=>{if(e.relatedTarget&&!parent.contains(e.relatedTarget))close()});
    function data(file){return new Promise((ok,fail)=>{const read=new FileReader();read.onerror=fail;read.onload=()=>ok(read.result.split(',')[1]);read.readAsDataURL(file)})}
    async function add(files){
      if(input.disabled||!files.length)return;
      if(uploads||draft.attachments.length+files.length>4 || files.some(f=>f.size>limit)){
        notice.textContent=uploads?'파일 업로드를 기다려 주세요.':'최대 4개, 파일당 4 MiB 이하의 파일을 선택하세요.';draw();return;
      }
      const stamp=revision;uploads++;notice.textContent='파일 업로드 중…';draw();change();
      try{
        for(const file of files){
          const encoded=await data(file);if(stamp!==revision||!parent.isConnected)return;
          const result=await api('/api/chat-attachments',{name:file.name,data:encoded});
          if(stamp!==revision||!parent.isConnected)return;
          const item={id:result.id,name:result.name,kind:result.kind};
          if(draft.attachments.some(a=>a.id===item.id))continue;
          draft.attachments.push(item);
          if(isImage(item))previews.set(item.id,URL.createObjectURL(file));
          persist();draw();
        }
        notice.textContent='';
      }catch(e){if(stamp===revision)notice.textContent=e.message||'첨부를 업로드하지 못했습니다.'}
      finally{if(stamp===revision){uploads=0;draw();change()}}
    }
    picker.onchange=()=>{const files=[...picker.files];picker.value='';add(files)};
    input.addEventListener('paste',e=>{const files=[...(e.clipboardData?.files||[])];if(files.length){e.preventDefault();add(files)}});
    for(const event of ['dragover','drop'])parent.addEventListener(event,e=>{
      if(!e.dataTransfer?.types.includes('Files'))return;e.preventDefault();
      if(event==='drop')add([...e.dataTransfer.files]);
    });
    function snapshot(){return {attachments:[...draft.attachments],mentions:[...draft.mentions]}}
    draw();
    return {
      get uploading(){return uploads>0},get hasFiles(){return draft.attachments.length>0},snapshot,
      hydrate(meta){
        if(!meta||draft.chosen||draft.mentions.length)return;
        const mentions=rows(meta,'mentions');if(!mentions.length)return;
        draft.mentions=mentions.map(({id,name})=>({id,name}));draft.chosen=true;persist();draw();
      },
      take(){
        const out=snapshot(),ids=draft.mentions.map(a=>a.id);
        if(ids.length)try{localStorage.setItem(recentKey,JSON.stringify([...ids,...recent().filter(id=>!ids.includes(id))].slice(0,20)))}catch{}
        draft.attachments=[];for(const id of previews.keys())revoke(id);notice.textContent='';persist();draw();close();return out;
      },
      restore(meta){draft.attachments=[...rows(meta,'attachments')];persist();draw()},
      room(id,inherit=false){
        const next=key(scope,id);if(next===storageKey)return;
        revision++;uploads=0;close();notice.textContent='';
        for(const id of previews.keys())revoke(id);
        const old=draft,previous=storageKey;storageKey=next;draft=load();
        if(inherit&&!draft.chosen&&!draft.mentions.length&&!draft.attachments.length){draft=old;persist();try{sessionStorage.removeItem(previous)}catch{}}
        draw();
      },
      dispose(){revision++;close();for(const id of previews.keys())revoke(id);[plus,picker,tray,tools,menu].forEach(n=>n.remove())}
    };
  }
  return {mount,badges,fields,clear};
})();
