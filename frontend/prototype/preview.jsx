import React,{useEffect,useRef,useState} from 'react';

export function previewPage(project){
 const safe=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
 return `<!doctype html>
<html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${safe(project.name)}</title>
<style>
* { box-sizing: border-box }
body { margin: 0; color: #26382e; font: 17px/1.6 system-ui, sans-serif; background: #fafbf7 }
header, main { padding: 22px 7% }
header { border-bottom: 1px solid #cbd4c7; font-weight: 650 }
main { max-width: 1100px; margin: 6vh auto; display: grid; grid-template-columns: 2fr 1fr; gap: 36px }
h1 { font-size: clamp(36px, 6vw, 76px); line-height: 1.1; margin: 12px 0 }
section { background: #e4eddf; padding: 24px; border-radius: 12px }
@media (max-width: 600px) { main { grid-template-columns: 1fr; margin: 16px auto; gap: 20px } }
</style>
<header>${safe(project.name)}</header>
<main>
  <article><h1>${safe(project.name)}</h1><p>${safe(project.desc)}</p></article>
  <section><b>프로젝트 정보</b><p>${safe(project.type)}<br>main</p></section>
</main></html>`;
}

export function Preview({html,onClose}){
 const dialog=useRef(null),stage=useRef(null);
 const [width,setWidth]=useState(1280),[available,setAvailable]=useState(0);
 const height=width===390?844:800;
 useEffect(()=>{
   dialog.current.showModal();
   const observer=new ResizeObserver(([entry])=>setAvailable(entry.contentRect.width));
   observer.observe(stage.current);return ()=>observer.disconnect();
 },[]);
 const scale=Math.min(1,available/width);
 return <dialog className="dev-preview" ref={dialog} onClose={onClose} aria-label="프로젝트 미리보기">
   <div className="row"><strong>미리보기 · preview.html</strong><button onClick={()=>dialog.current.close()} aria-label="미리보기 닫기">×</button></div>
   <div className="preview-controls">{[['PC',1280],['모바일',390]].map(([name,size])=><button key={size} aria-pressed={size===width} onClick={()=>setWidth(size)}>{name}</button>)}<small>{width} × {height}</small></div>
   <div className="preview-stage" ref={stage}><div style={{width:width*scale,height:height*scale,margin:'0 auto'}}><iframe title="프로젝트 페이지" sandbox="" srcDoc={html} style={{width,height,transform:'scale('+scale+')'}}/></div></div>
 </dialog>;
}
