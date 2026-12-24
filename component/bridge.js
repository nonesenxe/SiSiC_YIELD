/* Streamlit component protocol: keep the original dashboard and its downloads. */
'use strict';
(()=>{
 let lastHeight=0,resizePending=false;
 function resizeFrame(){if(resizePending)return;resizePending=true;requestAnimationFrame(()=>{resizePending=false;const main=document.querySelector('main');const height=Math.max(750,Math.ceil(main?main.offsetTop+main.offsetHeight:750));if(Math.abs(height-lastHeight)>2){lastHeight=height;send('streamlit:setFrameHeight',{height});}});}
 const originalFetch=window.fetch.bind(window),queue=[];
 let active=null,ready=false;
 const send=(type,extra={})=>window.parent.postMessage({isStreamlitMessage:true,type,...extra},'*');
 function pump(){if(!ready||active||!queue.length)return;active=queue.shift();send('streamlit:setComponentValue',{value:active.request,dataType:'json'});}
 window.fetch=(url,options={})=>{
  const path=String(url);
  if(!path.startsWith('/api/'))return originalFetch(url,options);
  return new Promise((resolve,reject)=>{
   let body=null;try{body=options.body?JSON.parse(options.body):null;}catch(e){reject(e);return;}
   queue.push({resolve,reject,request:{id:crypto.randomUUID(),path,method:options.method||'GET',body,csrf:options.headers?.['X-CSRF-Token']||''}});pump();
  });
 };
 window.addEventListener('message',event=>{
  if(event.source!==window.parent||event.data?.type!=='streamlit:render')return;
  ready=true;const response=event.data.args?.response;
  if(response&&active&&response.id===active.request.id){
   const done=active;active=null;
   const bytes=Uint8Array.from(atob(response.data),c=>c.charCodeAt(0));
   done.resolve(new Response(bytes,{status:response.status,headers:{'Content-Type':response.content_type}}));
  }
  resizeFrame();pump();
 });
 document.addEventListener('DOMContentLoaded',()=>{const main=document.querySelector('main');if(main)new ResizeObserver(resizeFrame).observe(main);new MutationObserver(resizeFrame).observe(document.body,{childList:true,subtree:true});resizeFrame();});
 window.addEventListener('resize',resizeFrame);
 send('streamlit:componentReady',{apiVersion:1});
 resizeFrame();
})();
