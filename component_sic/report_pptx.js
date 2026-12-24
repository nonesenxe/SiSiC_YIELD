/* Local, on-demand PPTX export. No CDN and no report data sent to a third party. */
let pptxLoader;
function loadPptx(){
 if(window.PptxGenJS)return Promise.resolve();
 if(!pptxLoader)pptxLoader=new Promise((resolve,reject)=>{const s=document.createElement('script');s.src=new URL('vendor/pptxgen.bundle.js',document.baseURI).href;s.onload=()=>{if(typeof window.PptxGenJS==='function')resolve();else{pptxLoader=null;s.remove();reject(Error('PPT 라이브러리 버전 오류. component 폴더 전체를 교체하세요.'));}};s.onerror=()=>{pptxLoader=null;reject(Error('component/vendor 폴더를 함께 배포하세요.'));};document.head.append(s);});
 return pptxLoader;
}
function reportWrap(value,width){
 const lines=[];for(const paragraph of String(value??'—').split('\n')){let line='',size=0;for(const ch of paragraph){const unit=ch.charCodeAt(0)>255?1:0.55;if(size+unit>width){lines.push(line);line='';size=0;}line+=ch;size+=unit;}lines.push(line);}return lines;
}
async function exportPptxReview(node,title){
 await loadPptx();const ppt=new window.PptxGenJS();ppt.layout='LAYOUT_WIDE';ppt.author='HANA SiC Yield';ppt.subject='조회 조건 기준 지표 보고서';ppt.title=title;ppt.lang='ko-KR';ppt.theme={headFontFace:'Malgun Gothic',bodyFontFace:'Malgun Gothic',lang:'ko-KR'};
 const q=typeof lastQuery!=='undefined'&&lastQuery?lastQuery:{};
 const context=(q.start||'')+' ~ '+(q.end||'')+' / 고객사: '+(q.customers_all?'전체':q.customer_filter_active&&!q.customers?.length?'선택 없음':q.customers?.join(', ')||'전체');
 let chapter=title,pageNumber=0;
 function slide(name){const s=ppt.addSlide();pageNumber++;s.background={color:'FFFFFF'};s.addText(reportWrap(name,38).join('\n'),{x:.5,y:.25,w:12.3,h:1,fontSize:25,bold:true,color:'163754',breakLine:false,margin:0});s.addText(context,{x:.5,y:1.25,w:12.3,h:.48,fontSize:11,color:'526780',margin:0});s.addText('HANA SiC Yield / '+(typeof RELEASE_ID==='undefined'?'':RELEASE_ID)+' / '+pageNumber,{x:.5,y:7.08,w:12.3,h:.2,fontSize:10,color:'63758B',align:'right',margin:0});return s;}
 function textSlides(text,label=chapter){const lines=reportWrap(text,45);for(let i=0;i<lines.length;i+=12){const s=slide(label+(i?' (계속)':''));s.addText(lines.slice(i,i+12).join('\n'),{x:.6,y:1.95,w:12.1,h:4.9,fontSize:18,color:'26364B',margin:0,breakLine:false,lineSpacingMultiple:1.15,paraSpaceAfterPt:4});}}
 function tableSlides(element){
  const rows=(typeof reportTables!=='undefined'&&reportTables.get(element.dataset.reportTable))||Array.from(element.rows).map(r=>Array.from(r.cells).map(c=>c.textContent.trim()));if(!rows.length)return;
  const allHeaders=rows[0];const keep=allHeaders.map((_,i)=>i).filter(i=>!['세부내용'].includes(allHeaders[i]));if(!keep.length)return;
  const identifiers=keep.filter(i=>/제품코드|부적합$|제품군|^기간$|^시작$/.test(allHeaders[i])).slice(0,2);const rest=keep.filter(i=>!identifiers.includes(i));const sets=[];
  if(keep.length<=5)sets.push(keep);else for(let i=0;i<rest.length;i+=5-identifiers.length)sets.push([...identifiers,...rest.slice(i,i+5-identifiers.length)]);
  for(let section=0;section<sets.length;section++){
   const cols=sets[section],width=12.1/cols.length;const units=Math.max(7,Math.floor(width*72/16)-2);
   const headers=cols.map(i=>reportWrap(allHeaders[i],units).join('\n'));const headerHeight=Math.max(...headers.map(h=>h.split('\n').length))*.26+.18;
   let batch=[],height=headerHeight;
   const flush=()=>{if(!batch.length)return;const s=slide(chapter+' / 표'+(sets.length>1?' '+(section+1)+'/'+sets.length:''));s.addTable([headers,...batch],{x:.6,y:1.95,w:12.1,colW:cols.map(()=>width),fontFace:'Malgun Gothic',fontSize:15,color:'26364B',border:{pt:.5,color:'D7E0E8'},margin:.07,align:'center',valign:'mid',rowH:.3,autoPage:false,bold:false});batch=[];height=headerHeight;};
   for(const r of rows.slice(1)){
    const lines=cols.map(i=>reportWrap(r[i],units));const count=Math.max(...lines.map(v=>v.length));
    for(let offset=0;offset<count;offset+=8){const parts=lines.map((v,j)=>{if(identifiers.includes(cols[j])&&offset&&v.length<=8)return v.join('\n');return v.slice(offset,offset+8).join('\n');});const h=Math.min(8,count-offset)*.26+.18;if(height+h>4.75)flush();batch.push(parts);height+=h;}
   }flush();
  }
 }
 function chartSlides(c){
  for(let offset=0;offset<c.points.length;offset+=12){const pts=c.points.slice(offset,offset+12),labels=pts.map(p=>(p.key||p.label)+'\n'+p.start+'~'+p.end);const s=slide(c.title+(offset?' (계속)':''));const opt={x:.55,y:1.85,w:12.2,h:4.6,catAxisLabelFontSize:10,valAxisLabelFontSize:12,showLegend:true,legendPos:'b',legendFontSize:12,showValue:false,showTitle:false,showCatName:false,showMarker:true,chartColors:['ED5157','4B79CF','ECA064','8CA7DB','5CA99B','C9D0DA'],showBorder:false,showValue:false,valAxisTitle:c.unit==='mix'?'투입비율 (%)':'폐기율 (%)',showValAxisTitle:true};
   const make=(name,key)=>({name,labels,values:pts.map(p=>Number.isFinite(p[key])?p[key]:null)});
   if(c.kind==='lot'){s.addChart([{type:ppt.ChartType.bar,data:[make('생산실적','production'),make('이 외 폐기','other_scrap'),make('선택 부적합 폐기','scrap')],options:{barDir:'col',barGrouping:'stacked'}},{type:ppt.ChartType.line,data:[make('폐기율 (%)','rate')],options:{secondaryValAxis:true,secondaryCatAxis:true,showValue:true,dataLabelFormatCode:'0.00'}}],{...opt,catAxisHidden:false,valAxisTitle:'수량 (개)',catAxisLabelFontSize:10});}
   else if(c.kind==='stack'){const data=(c.legend||[]).map(k=>({name:k,labels,values:pts.map(p=>p.stack?.[k]??0)}));if(data.length){const bars={type:ppt.ChartType.bar,data,options:{barDir:'col',barGrouping:'stacked'}};const lines=c.unit==='mix'?[]:[make('총폐기율','rate'),...(pts.some(p=>Number.isFinite(p.target))?[make('목표','target')]:[])];s.addChart(lines.length?[bars,{type:ppt.ChartType.line,data:lines,options:{showValue:true,dataLabelFormatCode:'0.00'}}]:[bars],{...opt,catAxisLabelRotate:0,barDir:'col',barGrouping:'stacked'});}else s.addChart(ppt.ChartType.line,[make('폐기율','rate')],opt);}
   else if(c.kind==='multi')s.addChart(ppt.ChartType.line,(c.legend||[]).map(k=>({name:k,labels,values:pts.map(p=>p.stack?.[k]??null)})),opt);
   else s.addChart(ppt.ChartType.line,[make('폐기율','rate'),...(pts.some(p=>Number.isFinite(p.target))?[make('목표','target')]:[])],{...opt,showValue:true,dataLabelFormatCode:'0.00'});
  }
  if(c.comment)textSlides(c.comment,c.title+' / 해석');
 }
 // Walk semantic content once. Hidden tabs are excluded, opened evidence is retained.
 function visit(el){
  if(el.nodeType!==1||el.hidden||['BUTTON','INPUT','SELECT','SCRIPT','STYLE'].includes(el.tagName)||el.matches('.scale,.sortsearch,.legend,.comparison-tabs,.review-tabs'))return;
  if(el.closest('.chartblock')&&el.matches('small,summary,.goal-gap,.chartcomment'))return;
  if(el.tagName==='TABLE'){tableSlides(el);return;}
  if(el.matches('.drawing')&&el.closest('.chartblock')?.__reportChart){chartSlides(el.closest('.chartblock').__reportChart);return;}
  if(/^H[1-4]$/.test(el.tagName)){chapter=el.textContent.trim()||chapter;return;}
  if(el.tagName==='SVG'){const owner=el.closest('.raw-evidence');if(owner?.__reportChart){chartSlides(owner.__reportChart);return;}const texts=Array.from(el.querySelectorAll('text')).map(x=>x.textContent).join(' / ');if(texts)textSlides(texts,chapter+' / 추이 수치');return;}
  if(el.matches('p,li,summary,small')||el.matches('.impact-row,.appliedchips')){if(el.textContent.trim())textSlides(el.textContent.trim());return;}
  for(const child of el.children)visit(child);
 }
 textSlides('조회 보고서\n'+context+'\n현재 화면에 표시된 분석과 선택된 비교 탭 기준입니다.\n표는 식별 열을 반복해 행·열 단위로 나눕니다.\n부적합별 표에서 같은 제품 투입수가 반복될 수 있으므로 합산하지 않습니다.',title);
 visit(node);if(pageNumber===1)textSlides(node.textContent.trim(),title);
 const bytes=await ppt.write({outputType:'uint8array',compression:true});const blob=new Blob([bytes],{type:'application/vnd.openxmlformats-officedocument.presentationml.presentation'});download(blob,'HANA_SiC_Yield_'+(typeof RELEASE_ID==='undefined'?'report':RELEASE_ID.replaceAll(' ','_'))+'_'+title.replace(/[\\/:*?"<>|]/g,'_')+'.pptx');
 return ppt;
}
