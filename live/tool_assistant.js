window.renderToolAssistant=function renderToolAssistant(root){
  const pane=el('details',undefined,root);el('summary','도구 에이전트에 작업 요청',pane);
  const input=el('input',undefined,pane);input.ariaLabel='도구 작업 요청';input.placeholder='예: 코드 리뷰 스킬을 활성화해 줘';
  const actions=el('div',undefined,pane);
  btn(pane,'요청 검토',async()=>{
    actions.replaceChildren();
    const text=input.value.trim();
    const result=await api('/api/tool-request',{action:'review',text});
    el('p',[result.agent,result.host,result.name,result.operation].join(' · '),actions);
    btn(actions,'이 작업 적용',async()=>{
      const complete=await api('/api/tool-request',{action:'apply',text,review:result.review});
      await route();errorBox.textContent=complete.message;
    });
  });
  input.oninput=()=>actions.replaceChildren();pane.append(actions);
};
