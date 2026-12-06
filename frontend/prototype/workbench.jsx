import React,{useEffect,useState} from 'react';
import {Preview,previewPage} from './preview.jsx';
import {createRoot} from 'react-dom/client';
import {SandpackProvider,SandpackFileExplorer,SandpackCodeEditor,useSandpack} from '@codesandbox/sandpack-react';

function Editor({project,host,storageKey,agent,onSettings}) {
  const {sandpack}=useSandpack();
  const chatKey=storageKey+'-chat'+(agent?.id==='default7'?'':'-'+(agent?.id||'none'));
  const [requests,setRequests]=useState(()=>JSON.parse(sessionStorage.getItem(chatKey)||'[]'));
  const [draft,setDraft]=useState('');
  const [saved,setSaved]=useState(()=>JSON.parse(localStorage.getItem(storageKey+'-saved')||'null')||
    Object.fromEntries(Object.entries(sandpack.files).map(([path,file])=>[path,file.code])));
  const [proposal,setProposal]=useState(null);
  const [preview,setPreview]=useState(false);
  const current=sandpack.activeFile;
  const dirty=sandpack.files[current]?.code!==saved[current];
  const rootDir=project.path||'~/projects/'+project.name.toLowerCase().replaceAll(' ','-');
  const offline=project.host===2;
  useEffect(()=>{localStorage.setItem(storageKey+'-saved',JSON.stringify(saved))},[saved,storageKey]);
  function saveFile(){
    if(!offline)setSaved({...saved,[current]:sandpack.files[current].code});
  }
  function previewChange(){
    const path='/README.md';
    const addition='작업 호스트: '+host+' · 프로젝트 경로: '+rootDir;
    const base=sandpack.files[path]?.code||'';
    setProposal({path,base,addition});
  }
  function acceptChange(){
    if(offline||sandpack.files[proposal.path]?.code!==proposal.base)return;
    sandpack.updateFile(proposal.path,proposal.base.trimEnd()+'\n\n'+proposal.addition+'\n');
    sandpack.openFile(proposal.path);
    setProposal(null);
  }
  useEffect(()=>{
    localStorage.setItem(storageKey, JSON.stringify(Object.fromEntries(Object.entries(sandpack.files).map(([path,file])=>[path,file.code]))));
  },[sandpack.files,storageKey]);
  function submit(e){
    e.preventDefault();
    if(!draft.trim())return;
    const next=[...requests,{file:sandpack.activeFile,text:draft.trim()}];
    setRequests(next);sessionStorage.setItem(chatKey,JSON.stringify(next));setDraft('');
  }
  return <div className="ide-grid">
    <div className="ide-files"><h3>탐색기</h3><b>{project.name}</b><SandpackFileExplorer initialCollapsedFolders={[]}/></div>
    <div className="ide-center"><div className="ide-path"><span>{project.name}　›　{current.slice(1).split('/').join('　›　')}</span><div className="source-actions"><button onClick={()=>setPreview(true)}>미리보기</button><button disabled={!dirty||offline} onClick={saveFile}>{offline?'오프라인':dirty?'시안에 저장':'저장됨'}</button></div></div>
      <SandpackCodeEditor showTabs closableTabs showLineNumbers wrapContent initMode="immediate"/>
      <details open className="ide-terminal"><summary>터미널　·　{host}　·　예시</summary><pre>$ pwd{'\n'}{project.path||'~/projects/'+project.name.toLowerCase().replaceAll(' ','-')}</pre></details>
    </div>
    {agent?<div className="ide-chat"><h3 className="row"><span className="agent-heading"><i>✦</i>{agent.name}</span><button type="button" className="change-agent" onClick={onSettings}>설정</button></h3><small>{project.name} / {host} · 예시 대화</small><button className="suggest" disabled={offline} onClick={previewChange}>README에 작업 위치 추가 ↗</button>
      {proposal&&<div className="review"><strong>변경 검토</strong><small>　README.md</small><pre>+ {proposal.addition}</pre>
      {sandpack.files[proposal.path]?.code!==proposal.base?<><p>검토 중 파일 내용이 바뀌었습니다.</p><button onClick={previewChange}>다시 비교</button></>:<button onClick={acceptChange}>편집기에 적용</button>}
      <button onClick={()=>setProposal(null)}>닫기</button></div>}<div className="ide-requests">{requests.map((r,i)=><div key={i}><small>{r.file}</small><p>{r.text}</p></div>)}</div>
      <form onSubmit={submit}><small>참조　{sandpack.activeFile}</small><textarea aria-label="개발 요청" placeholder="이 파일에 대해 요청하기…" value={draft} onChange={e=>setDraft(e.target.value)}/><button disabled={!draft.trim()}>요청 기록 ↗</button></form>
    </div>:<div className="ide-chat"><a href="#agents">담당 에이전트 연결 ↗</a></div>}
    {preview&&<Preview html={sandpack.files['/preview.html'].code} onClose={()=>setPreview(false)}/>}
  </div>;
}
let root;
window.closeWorkbench=()=>{root?.unmount();root=null};
window.openWorkbench=(container,project,host,agent,onSettings)=>{
  const storageKey='dockroom-editor-v1-'+project.id;
  const files=JSON.parse(localStorage.getItem(storageKey)||'null')||{
    '/src/index.ts':'import { config } from "./config";\n\nexport function health() {\n  return {\n    service: config.name,\n    status: "ready",\n  };\n}\n',
    '/src/config.ts':'export const config = {\n  name: '+JSON.stringify(project.name)+',\n  port: 3000,\n};\n',
    '/README.md':'# '+project.name+'\n\n'+project.desc,
    '/package.json':JSON.stringify({name:project.name.toLowerCase().replaceAll(' ','-'),private:true,main:'src/index.ts'},null,2)
  };
  files['/preview.html']??=previewPage(project);
  root=createRoot(container);
  root.render(<SandpackProvider files={files} theme="dark" options={{autorun:false,activeFile:'/src/index.ts',visibleFiles:['/src/index.ts','/src/config.ts']}}><Editor onSettings={onSettings} agent={agent} project={project} host={host} storageKey={storageKey}/></SandpackProvider>);
};
