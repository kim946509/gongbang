import {EditorState, Compartment} from '@codemirror/state';
import {EditorView, keymap, lineNumbers, highlightActiveLine} from '@codemirror/view';
import {defaultKeymap, history, historyKeymap, indentWithTab} from '@codemirror/commands';
import {bracketMatching, syntaxHighlighting, HighlightStyle} from '@codemirror/language';
import {tags} from '@lezer/highlight';
import {javascript} from '@codemirror/lang-javascript';
import {css} from '@codemirror/lang-css';
import {html} from '@codemirror/lang-html';
import {python} from '@codemirror/lang-python';
import {java} from '@codemirror/lang-java';
import {json} from '@codemirror/lang-json';

function language(path) {
  if (/\.[mc]?[jt]sx?$/i.test(path)) return javascript({typescript:/\.tsx?$/i.test(path), jsx:/\.[jt]sx$/i.test(path)});
  if (/\.css$/i.test(path)) return css();
  if (/\.html?$/i.test(path)) return html();
  if (/\.py$/i.test(path)) return python();
  if (/\.java$/i.test(path)) return java();
  if (/\.json$/i.test(path)) return json();
  return [];
}

const colors=HighlightStyle.define([
  {tag:[tags.keyword,tags.operatorKeyword,tags.modifier],color:'#c8a2d9'},
  {tag:[tags.string,tags.special(tags.string),tags.attributeValue],color:'#b0d997'},
  {tag:[tags.comment,tags.meta],color:'#92a08e'},
  {tag:[tags.number,tags.bool,tags.null],color:'#e0b985'},
  {tag:[tags.function(tags.variableName),tags.function(tags.propertyName)],color:'#a5cdef'},
  {tag:[tags.typeName,tags.className,tags.tagName],color:'#e2c589'},
  {tag:[tags.attributeName,tags.propertyName],color:'#c7ced9'}
]);
const drafts = new Map();
let explorerSequence = 0;
const explorerPreference = 'gongbang.source.explorerCollapsed';
let currentHasChanges = () => false;
window.addEventListener('beforeunload',event=>{
  if(drafts.size || currentHasChanges()){
    event.preventDefault();
    event.returnValue='';
  }
});

// Each buffer owns its CodeMirror state so switching files preserves undo and selection.
window.sourceWorkbench = async function sourceWorkbench(base, area, options={}) {
  const location=/^\/api\/projects\/(mac|mini)\/([^/]+)\/$/.exec(base);
  const group=/^\/api\/project-groups\/([^/]+)\/workspace\/$/.exec(base);
  const hostId=group?'group':location?.[1];
  const workspace=decodeURIComponent(group?.[1] || location?.[2] || '');
  const project=options.directory?.split('/').filter(Boolean).at(-1) || options.label || workspace;
  const draftKey=group && options.directory?JSON.stringify([base,options.directory]):base;
  const layout=area.closest('.desk-columns') || area;
  layout.classList.add('source-ide-layout');
  layout.querySelector('.screen-chat')?.classList.add('ide-chat');
  area.classList.add('source-workbench');
  const filesPane=el('div',undefined,area);filesPane.className='ide-files';
  const explorerHead=el('div',undefined,filesPane);explorerHead.className='ide-explorer-head';
  el('h3','탐색기',explorerHead);
  const create=btn(explorerHead,'＋ 파일',()=>{show(add('','',null));path.focus();});
  create.title='새 파일';
  el('b',project || '프로젝트',filesPane);
  const tree=el('nav',undefined,filesPane);tree.className='ide-tree';tree.setAttribute('aria-label','프로젝트 파일');
  const pane=el('div',undefined,area);pane.className='ide-center';
  const bar=el('div',undefined,pane);bar.className='ide-path';
  filesPane.id='ide-explorer-'+(++explorerSequence);
  const explorerToggle=el('button','탐색기',bar);
  explorerToggle.type='button';explorerToggle.className='ide-explorer-toggle';
  explorerToggle.setAttribute('aria-controls',filesPane.id);
  function setExplorer(collapsed){
    filesPane.hidden=collapsed;
    explorerToggle.setAttribute('aria-expanded',String(!collapsed));
    explorerToggle.ariaLabel=explorerToggle.title=collapsed?'파일 탐색기 펼치기':'파일 탐색기 접기';
  }
  let explorerCollapsed=false;
  try{explorerCollapsed=sessionStorage.getItem(explorerPreference)==='1';}catch{}
  setExplorer(explorerCollapsed);
  explorerToggle.onclick=()=>{
    setExplorer(!filesPane.hidden);
    try{sessionStorage.setItem(explorerPreference,filesPane.hidden?'1':'0');}catch{}
    view.requestMeasure();
  };
  const breadcrumb=el('span',project,bar);
  const actions=el('div',undefined,bar);actions.className='source-actions';
  const preview=btn(actions,'미리보기',openPreview);
  const save=el('button','저장',actions);save.type='button';save.disabled=true;
  const expand=btn(actions,'전체 화면',async()=>{
    if(document.fullscreenElement===layout)await document.exitFullscreen();
    else if(layout.classList.contains('ide-expanded'))layout.classList.remove('ide-expanded');
    else if(layout.requestFullscreen) {
      try{await layout.requestFullscreen();}catch{layout.classList.add('ide-expanded');}
    }else layout.classList.add('ide-expanded');
    updateFullscreen();
  });
  function updateFullscreen(){
    const expanded=layout.classList.contains('ide-expanded') || document.fullscreenElement===layout;
    expand.textContent=expanded?'전체 화면 종료':'전체 화면';
    expand.setAttribute('aria-pressed',String(expanded));
  }
  function exitOverlay(event){
    if(event.key==='Escape' && layout.classList.contains('ide-expanded') && !dialog?.open){
      layout.classList.remove('ide-expanded');updateFullscreen();
    }
  }
  document.addEventListener('fullscreenchange',updateFullscreen);
  document.addEventListener('keydown',exitOverlay);
  updateFullscreen();
  const tabs=el('div',undefined,pane);tabs.className='file-tabs';tabs.setAttribute('aria-label','열린 파일');
  const path=el('input',undefined,pane);path.placeholder='파일 경로';path.ariaLabel='파일 경로';path.className='ide-new-path';
  const host=el('div',undefined,pane);host.className='ide-editor';
  const mirror=el('textarea',undefined,pane);mirror.hidden=true;mirror.ariaLabel='소스 편집';
  const status=el('small','',pane);status.className='ide-save-status';status.setAttribute('role','status');
  let dialog;
  async function openPreview(){
    if(dialog?.open)return;
    dialog=el('dialog',undefined,layout);dialog.className='dev-preview ide-page-preview';dialog.setAttribute('aria-label','프로젝트 미리보기');
    const head=el('div',undefined,dialog);head.className='row';el('strong','프로젝트 미리보기',head);
    const close=btn(head,'×',()=>dialog.close());close.ariaLabel='미리보기 닫기';
    const content=el('div',undefined,dialog);
    dialog.onclose=()=>{content.dispatchEvent(new Event('studio:dispose'));dialog.remove();dialog=null;preview.focus();};
    dialog.showModal();
    const opened=new Map();
    for(const buffer of buffers.values())if(buffer.name)opened.set(buffer.name,textOf(buffer));
    try{await renderProjectPreview(base,content,{opened,preferred:active?.name});}
    catch(error){if(content.isConnected)el('p',error.message,content).setAttribute('role','alert');}
  }
  const dock=el('details',undefined,pane);dock.className='ide-terminal';dock.open=true;
  el('summary','터미널　·　'+(hostId==='mini'?'미니 PC':'Mac'),dock);
  const terminal=el('div',undefined,dock);terminal.className='ide-terminal-body';
  dock.hidden=true;
  const buffers = new Map();
  let active, sequence = 0;
  const view = new EditorView({parent:host});
  const parser = new Compartment();
  function textOf(buffer){return (buffer===active ? view.state : buffer.state).doc.toString();}
  function dirty(buffer){return textOf(buffer)!==buffer.saved || (buffer.revision===null && !!buffer.name);}
  function changes() {
    const result = [];
    for (const buffer of buffers.values()) {
      const text=textOf(buffer);
      if(text!==buffer.saved || (buffer.revision===null && buffer.name)){
        result.push({name:buffer.name,saved:buffer.saved,revision:buffer.revision,text});
      }
    }
    return result;
  }
  currentHasChanges=()=>changes().length>0;
  function state(name, content) {
    return EditorState.create({doc:content,extensions:[lineNumbers(), history(), bracketMatching(),
      highlightActiveLine(), syntaxHighlighting(colors), EditorView.theme({}, {dark:true}), EditorView.lineWrapping,
      EditorView.contentAttributes.of({'aria-label':'소스 편집',spellcheck:'false'}),
      keymap.of([{key:'Mod-s',run:()=>{save.click();return true;}},...defaultKeymap,...historyKeymap,indentWithTab]),
      parser.of(language(name)), EditorView.updateListener.of(change=>{
        if(!change.docChanged || !active)return;
        mirror.value=change.state.doc.toString();
        status.textContent=mirror.value===active.saved?'저장됨':'수정 중';
        refreshIndicators(false);
      })]});
  }
  const openTabs=new Map();
  function refreshIndicators(selectFile=true){
    if(!active)return;
    save.disabled=!!active.saving || !dirty(active) || !active.name;
    openTabs.get(active)?.toggleAttribute('data-dirty',dirty(active));
    breadcrumb.textContent=[project,...active.name.split('/')].filter(Boolean).join('　›　') || '새 파일';
    breadcrumb.title=active.name;
    if(!selectFile)return;
    for(const node of tree.querySelectorAll('[aria-current="page"]'))node.removeAttribute('aria-current');
    const selected=fileButtons.get(active.name);
    if(selected){
      selected.setAttribute('aria-current','page');
      for(let parent=selected.parentElement.closest('details');parent;parent=parent.parentElement.closest('details'))parent.open=true;
    }
  }
  function closeBuffer(buffer){
    if(buffer.saving || (dirty(buffer)&&!confirm('저장하지 않은 변경을 닫을까요?')))return;
    for(const [key,entry] of buffers)if(entry===buffer)buffers.delete(key);
    if(buffer===active){active=null;show(buffers.values().next().value || add('','',null));}
    else tabsView();
  }
  function tabsView(){
    tabs.replaceChildren();openTabs.clear();
    for(const buffer of buffers.values()){
      const tab=el('div',undefined,tabs);tab.className='ide-file-tab';
      const b=btn(tab,buffer.name.split('/').pop() || '새 파일',()=>show(buffer));
      b.title=buffer.name;b.setAttribute('aria-pressed',String(buffer===active));
      openTabs.set(buffer,b);b.toggleAttribute('data-dirty',dirty(buffer));
      const close=btn(tab,'×',()=>closeBuffer(buffer));close.ariaLabel=(buffer.name || '새 파일')+' 닫기';
    }
  }
  function show(buffer) {
    ++sequence;
    if(active)active.state=view.state;
    active=buffer;
    view.setState(buffer.state);
    path.value=buffer.name;
    path.hidden=buffer.revision!==null;path.readOnly=!!buffer.saving;
    mirror.value=view.state.doc.toString();
    status.textContent=mirror.value===buffer.saved?'':'수정 중';
    tabsView();refreshIndicators();
  }
  function add(name, saved, revision, text=saved) {
    const buffer={name,saved,state:state(name,text),revision};
    buffers.set(revision===null?Symbol():name,buffer);
    return buffer;
  }
  async function open(name){
    const ticket=++sequence;
    const existing=buffers.get(name);
    if(existing){show(existing);return;}
    const file=await api(base+'read',{path:name});
    if(area.isConnected && ticket===sequence)show(add(name,file.text,file.revision));
  }
  const collapsed=new Set(), fileButtons=new Map();
  async function renderTree(){
    const files=await api(base+'files');
    if(!area.isConnected)return [];
    tree.replaceChildren();fileButtons.clear();
    const branches=new Map([['',tree]]);
    for(const name of [...files].sort()){
      const parts=name.split('/');
      let parent=tree, prefix='';
      for(const part of parts.slice(0,-1)){
        prefix+=(prefix?'/':'')+part;
        if(!branches.has(prefix)){
          const row=el('details',undefined,parent), id=prefix;
          row.open=!collapsed.has(id);el('summary',part,row);
          row.ontoggle=()=>{if(row.open)collapsed.delete(id);else collapsed.add(id);};
          branches.set(prefix,row);
        }
        parent=branches.get(prefix);
      }
      const button=btn(parent,parts.at(-1),()=>open(name));button.title=name;
      fileButtons.set(name,button);
    }
    refreshIndicators();return files;
  }
  path.oninput=()=>{if(active){active.name=path.value;view.dispatch({effects:parser.reconfigure(language(path.value))});tabsView();refreshIndicators();}};
  mirror.oninput=()=>{if(active)view.dispatch({changes:{from:0,to:view.state.doc.length,insert:mirror.value}});};
  save.onclick=async()=>{
    const buffer=active;
    if(!buffer)return;
    const name=buffer.name;
    if(!name)throw Error('파일 경로를 입력하세요.');
    if(buffers.get(name)&&buffers.get(name)!==buffer)throw Error('이미 열린 파일입니다. 해당 탭에서 수정하세요.');
    const content=view.state.doc.toString();
    path.readOnly=buffer.saving=true;refreshIndicators();
    try{
      const result=await api(base+'save',{path:name,text:content,revision:buffer.revision});
      if(buffer.revision===null && [...buffers.values()].includes(buffer)) {
        for(const [key,entry] of buffers)if(entry===buffer)buffers.delete(key);
        buffers.set(name,buffer);
      }
      buffer.revision=result.revision;buffer.saved=content;
      if(active===buffer)status.textContent=view.state.doc.toString()===content?'호스트에 저장됨':'수정 중';
      await renderTree();
    }catch(error){if(area.isConnected)status.textContent=error.message;}
    finally{
      buffer.saving=false;
      if(active){path.readOnly=!!active.saving;path.hidden=active.revision!==null;refreshIndicators();}
    }
  };
  let accessTimer,accessVersion=0,disposed=false;
  area.addEventListener('studio:dispose',()=>{
    disposed=true;clearTimeout(accessTimer);
    terminal.dispatchEvent(new Event('studio:dispose'));
    dialog?.close();document.removeEventListener('fullscreenchange',updateFullscreen);
    document.removeEventListener('keydown',exitOverlay);
    const pending=changes();
    if(pending.length)drafts.set(draftKey,pending);
    else drafts.delete(draftKey);
    currentHasChanges=()=>false;
    ++sequence;view.destroy();
  },{once:true});
  const notice=el('section',undefined,pane);notice.className='ide-source-notice';host.before(notice);
  const title=el('h3','파일 목록을 불러오는 중…',notice);
  const detail=el('p','',notice);detail.setAttribute('role','status');
  const controls=el('div',undefined,notice);
  const access=el('button','Mac에서 폴더 선택',controls);access.type='button';access.hidden=true;
  const retry=el('button','다시 불러오기',controls);retry.type='button';retry.hidden=true;
  const groupBase=group?base.slice(0,-'workspace/'.length):'';
  let checking=false;
  function unavailable(error){
    const needsAccess=group && error.code==='folder_permission';
    title.textContent=needsAccess?'Mac에서 작업 폴더를 열어 주세요':'파일을 불러올 수 없습니다';
    detail.textContent=needsAccess?'공방이 이 폴더에 접근하려면 Mac에서 한 번 선택해야 합니다.':error.message;
    access.hidden=!needsAccess;retry.hidden=false;access.disabled=false;
    if(options.members?.length && !tree.childElementCount){
      el('small','등록된 폴더',tree);
      for(const member of options.members)el('div',member.folder,tree);
    }
  }
  async function checkAccess(version){
    if(disposed || accessVersion!==version)return;
    try{
      const result=await api(groupBase+'folder-access');
      if(disposed || accessVersion!==version)return;
      if(result.status==='approved'){await loadWorkspace();return;}
      if(result.status!=='pending'){
        detail.textContent=result.message||'폴더를 선택한 후 다시 불러오세요.';
        access.disabled=false;return;
      }
    }catch(error){if(disposed || accessVersion!==version)return;detail.textContent='공방 연결을 기다리는 중…';}
    accessTimer=setTimeout(()=>checkAccess(version),1500);
  }
  access.onclick=async()=>{
    clearTimeout(accessTimer);access.disabled=true;const version=++accessVersion;
    try{
      const result=await api(groupBase+'authorize-root',{});
      if(disposed || accessVersion!==version)return;
      detail.textContent=result.message||'Mac에 열린 창에서 프로젝트 폴더를 선택하세요.';
      if(result.status==='approved')await loadWorkspace();
      else if(result.status==='pending')accessTimer=setTimeout(()=>checkAccess(version),1000);
      else access.disabled=false;
    }catch(error){if(!disposed){detail.textContent=error.message;access.disabled=false;}}
  };
  retry.onclick=()=>loadWorkspace();
  async function loadWorkspace(){
    if(checking||disposed)return;
    checking=true;++accessVersion;clearTimeout(accessTimer);
    create.disabled=preview.disabled=retry.disabled=true;
    host.hidden=path.hidden=true;notice.hidden=false;
    try{
      const files=await renderTree();
      if(disposed||!area.isConnected)return;
      const restore=drafts.get(draftKey);
      if(restore?.length){
        for(const buffer of restore)add(buffer.name,buffer.saved,buffer.revision,buffer.text);
        drafts.delete(draftKey);show(buffers.values().next().value);
      }else if(files.length)await open(files.find(name=>/^(?:src\/index\.[jt]sx?|main\.py|index\.html)$/.test(name)) || files[0]);
      else show(add('','',null));
      if(disposed)return;
      host.hidden=false;notice.hidden=true;create.disabled=preview.disabled=false;
      if(hostId && typeof window.renderTerminal==='function'){
        dock.hidden=false;window.renderTerminal(hostId,workspace,terminal);
      }
    }catch(error){if(!disposed)unavailable(error);}
    finally{retry.disabled=false;checking=false;}
  }
  if(groupBase && options.directory){
    const initial=await api(groupBase+'folder-access').catch(()=>null);
    if(disposed)return;
    if(initial?.status==='pending'){
      create.disabled=preview.disabled=true;host.hidden=path.hidden=true;
      unavailable({code:'folder_permission'});access.disabled=true;
      detail.textContent=initial.message||'Mac에 열린 창에서 프로젝트 폴더를 선택하세요.';
      const version=++accessVersion;
      accessTimer=setTimeout(()=>checkAccess(version),1000);
      return;
    }
  }
  await loadWorkspace();
};
