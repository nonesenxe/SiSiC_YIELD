/* Shared review presentation. Data and classifications are computed server-side. */
function reviewSection(title){const e=document.createElement('section');e.className='review-section';e.innerHTML='<h3>'+esc(title)+'</h3>';return e;}
function reviewNote(text){const p=document.createElement('p');p.className='review-comment';p.textContent=text;return p;}
function shortTrend(values,labels,maxValue){
 const W=320,H=108,L=25,R=30,T=16,B=30,max=Math.max(maxValue||0,...values.filter(Number.isFinite),.1)*1.15;
 const x=i=>L+(W-L-R)*i/Math.max(values.length-1,1),y=v=>H-B-(H-B-T)*v/max;
 let s='<svg viewBox="0 0 '+W+' '+H+'" role="img" aria-label="최근 3개월 추이" class="mini-trend"><line x1="25" x2="290" y1="78" y2="78" stroke="#c9d3df"/>';
 values.forEach((v,i)=>{if(Number.isFinite(v)){if(i&&Number.isFinite(values[i-1]))s+='<line x1="'+x(i-1)+'" y1="'+y(values[i-1])+'" x2="'+x(i)+'" y2="'+y(v)+'" stroke="'+(v>values[i-1]?'#cb3a42':v<values[i-1]?'#286bb8':'#72839a')+'" stroke-width="3"/>';s+='<circle cx="'+x(i)+'" cy="'+y(v)+'" r="4" fill="#32577c"/><text x="'+x(i)+'" y="'+(y(v)-8)+'" text-anchor="middle" font-size="12">'+fmt(v,2)+'%</text>';}else s+='<text x="'+x(i)+'" y="45" text-anchor="middle" font-size="11">자료 없음</text>';s+='<text x="'+x(i)+'" y="101" text-anchor="middle" font-size="11" fill="#63758b">'+esc(labels[i])+'</text>';});return s+'</svg>';
}
function familyReview(d){
 const e=reviewSection('① 제품군 투입비율 변화와 전체 폐기율 영향');
 const rows=d.family_changes||[];
 e.insertAdjacentHTML('beforeend',impactBars(rows.map(r=>({...r,항목:r['제품군']})),'투입비율 변화(%p)','제품군 투입비율 증감',true));
 const keys=['제품군','최근월 투입비율(%)','투입비율 변화(%p)','최근월 자체 폐기율(%)','투입구성 영향(%p)','군내 폐기율 영향(%p)','지표 영향(전월대비 %p)'];
 e.insertAdjacentHTML('beforeend',table(rows,keys));
 e.append(reviewNote(d.family_comments?.[0]||''));
 const sums=k=>rows.length&&rows.every(r=>Number.isFinite(r[k]))?rows.reduce((a,r)=>a+r[k],0):null;
 e.append(reviewNote('요약: 제품군 구성 변화 '+signed(sums('투입구성 영향(%p)'))+'%p, 제품군 내부 폐기율 변화 '+signed(sums('군내 폐기율 영향(%p)'))+'%p, 신규·중단 '+signed(sums('신규·중단 영향(%p)'))+'%p. 합계 '+signed(d.delta)+'%p. 군내 영향에는 같은 제품군 안의 제품 구성 변화도 포함됩니다.'));
 return e;
}
function signed(v){return (v>0?'+':'')+fmt(v,2);}
function driverReview(d){
 const e=reviewSection('제품 × 부적합 · 무엇이 지표를 바꿨나?');
 const nav=document.createElement('div');nav.className='tabbar comparison-tabs';nav.setAttribute('role','tablist');nav.setAttribute('aria-label','비교 기준');
 const panels=[],buttons=[];
 (d.comparisons||[]).forEach((comp,i)=>{
  const button=document.createElement('button');button.textContent=comp.label;button.setAttribute('role','tab');
  const panel=reviewSection(comp.label);panel.setAttribute('role','tabpanel');panel.append(reviewNote('조회: '+comp.range+' ('+comp.current_days+'일) / 비교: '+comp.compare_range+' ('+comp.comparison_days+'일). '+(comp.coverage?'':'비교기간 일부의 자료가 없어 해석에 제한이 있습니다. ')+(comp.current_days!==comp.comparison_days?'기간 길이가 다릅니다. 폐기수의 단순 증감과 폐기율을 구분해 보세요.':'')));
  panel.insertAdjacentHTML('beforeend',table([
   {'기간':'비교 · '+comp.compare_range,'전체 투입수':comp.before.input,'선택 폐기수':comp.before.selected_scrap,'총폐기율(%)':comp.before.rate},
   {'기간':'조회 · '+comp.range,'전체 투입수':comp.after.input,'선택 폐기수':comp.after.selected_scrap,'총폐기율(%)':comp.after.rate}
  ]));
  const grid=document.createElement('div');grid.className='driver-columns';
  const peak=Math.max(...[...comp.rising,...comp.falling].map(r=>Math.abs(r['전체율 기여변화(%p)'])),.00001);
  for(const [title,rs,css] of [['지표 상승 요인 5개',comp.rising,'delta-up'],['지표 하락 요인 5개',comp.falling,'delta-down']]){
   const section=document.createElement('section');section.innerHTML='<h4 class="'+css+'">'+title+'</h4>'+impactBars(rs,'전체율 기여변화(%p)',title,false,peak);grid.append(section);
  }panel.append(grid);
  panel.append(reviewNote('지표 영향 = 조회 항목 폐기수 ÷ 조회 전체 투입수 ×100 − 비교 항목 폐기수 ÷ 비교 전체 투입수 ×100. 표시 외 영향 '+signed(comp.residual)+'%p를 포함한 전체 증감 '+signed(comp.delta)+'%p. 아래 폐기율은 해당 제품의 투입수가 분모입니다. 투입 0은 투입없음, 발생률 계산 불가는 —입니다.'));
  const rows=comp.rows.map(r=>({...r,'비교 투입수':r['비교 투입'],'조회 투입수':r['조회 투입'],'비교 폐기율(%)':r['비교 발생률(%)'],'조회 폐기율(%)':r['조회 발생률(%)'],'지표 영향(%p)':r['전체율 기여변화(%p)'],_compare_range:comp.compare_range,_comparison_id:comp.id}));
  panel.append(actionTable(d,rows,['제품코드','부적합','비교 투입수','조회 투입수','비교 폐기수','조회 폐기수','비교 폐기율(%)','조회 폐기율(%)','지표 영향(%p)']));
  buttons.push(button);panels.push(panel);nav.append(button);
 });
 const select=i=>{panels.forEach((p,j)=>p.hidden=i!==j);buttons.forEach((b,j)=>{b.className=i===j?'active':'';b.setAttribute('aria-selected',String(i===j));b.tabIndex=i===j?0:-1;});};
 buttons.forEach((b,i)=>{b.onclick=()=>select(i);b.onkeydown=event=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(i+(event.key==='ArrowRight'?1:-1)+buttons.length)%buttons.length;select(next);buttons[next].focus();}};});
 e.append(nav,...panels);select(0);return e;
}
function productFlowReview(d){
 const e=reviewSection('최근 흐름 · 제품코드별 자체 폐기율');const rows=d.product_trends||[];
 const up=rows.filter(r=>r['흐름']==='연속 상승').slice(0,3),down=rows.filter(r=>r['흐름']==='연속 하락').slice(0,3);
 const picked=[...up,...down];if(!picked.length)e.append(reviewNote('연속 상승·하락으로 판정할 품목이 없습니다. 부분월·소량·자료 부족은 추세를 확정하지 않습니다.'));
 const grid=document.createElement('div');grid.className='trend-grid';picked.forEach(r=>{const c=document.createElement('article');c.className='trend-tile';c.innerHTML='<h4>'+esc(r['제품코드'])+' <span class="'+(r['흐름']==='연속 상승'?'delta-up':'delta-down')+'">'+esc(r['흐름'])+'</span></h4>'+shortTrend(r.rates,r.기간.map(x=>x.slice(2).replace('-','년 ')+'월'))+'<small>투입 '+r.inputs.map(v=>fmt(v)).join(' → ')+'개</small>';grid.append(c);});e.append(grid);e.append(reviewNote(d.report?.['최근 흐름']||''));return e;
}
function evidenceAction(host,d,r){
 const compare=r._compare_range||d.baseline_range,range=d.range;const series=d.comparisons?.find(c=>c.id===r._comparison_id)?.lot_series?.[r._evidence]||d.lot_series?.[r._evidence]||[];const [ca,cb]=compare.split(' ~ '),[a,b]=range.split(' ~ ');
 const rows=(d.evidence[r._evidence]||[]).filter(x=>(ca<=x['집계일']&&x['집계일']<=cb)||(a<=x['집계일']&&x['집계일']<=b));
 host.__reportChart={title:r['제품코드']+' / '+r['부적합']+' 투입·폐기 추이',kind:'lot',points:series.map(p=>({...p,key:p.period}))};
 host.hidden=false;host.innerHTML='<h3>'+esc(r['제품코드']+' / '+r['부적합'])+' · 세부내용</h3><p>비교 '+esc(compare)+' / 조회 '+esc(range)+'</p>'+lotStackTrend(series,r['제품코드']+' / '+r['부적합'])+'<p class="guide">막대 = 제품 생산실적 + 이 외 폐기 + 선택 부적합 폐기(합계: 투입수). 선 = 선택 부적합 폐기율(우측 축). 그래프도 위 비교기간과 조회기간에 맞춘 월별 집계이며 각 날짜는 마우스로 확인할 수 있습니다. 제품 단위 집계로, 개별 LOT의 투입수나 LOT 수율을 뜻하지 않습니다.</p><div class="lot-table"></div><button class="download-raw">표의 부적합 내역 CSV</button><button class="close-raw">접기</button>';
 sortable(host.querySelector('.lot-table'),rows,'LOT_부적합');host.querySelector('.download-raw').onclick=()=>csv(rows,'LOT_부적합내역.csv');host.querySelector('.close-raw').onclick=()=>host.hidden=true;host.scrollIntoView({behavior:'smooth',block:'start'});
}
function lotStackTrend(rows,itemLabel=''){
 if(!rows.length)return '<p class="empty">투입·폐기 추이 자료 없음</p>';
 const W=760,H=310,L=70,R=70,T=45,B=65,plotH=H-T-B,plotW=W-L-R;
 const maxN=Math.max(1,...rows.map(r=>r.input))*1.15,maxRate=Math.max(.1,...rows.map(r=>r.rate||0))*1.3;
 const x=i=>L+plotW*(i+.5)/rows.length,yN=n=>H-B-n/maxN*plotH,yR=n=>H-B-n/maxRate*plotH,bw=Math.min(78,plotW/rows.length*.55);
 let svg='<svg viewBox="0 0 '+W+' '+H+'" role="img" aria-label="제품 투입 및 폐기 누적막대와 부적합 폐기율 추이" class="lot-stack-trend"><text x="12" y="20" font-size="14">수량(개)</text><text x="665" y="20" font-size="14" fill="#a12e78">폐기율(%)</text>';
 for(let i=0;i<=4;i++){const y=H-B-plotH*i/4;svg+='<line x1="'+L+'" y1="'+y+'" x2="'+(W-R)+'" y2="'+y+'" stroke="#e2e8f0"/><text x="'+(L-8)+'" y="'+(y+4)+'" text-anchor="end" font-size="12">'+fmt(maxN*i/4,0)+'</text><text x="'+(W-R+8)+'" y="'+(y+4)+'" font-size="12" fill="#a12e78">'+fmt(maxRate*i/4,2)+'</text>';}
 rows.forEach((r,i)=>{
  const tip=esc(itemLabel+' | '+r.start+' ~ '+r.end+' | 투입 '+numberCell(r.input,'투입수')+' / 생산 '+fmt(r.production)+' / 선택 폐기 '+fmt(r.scrap)+' / 이 외 폐기 '+fmt(r.other_scrap)+' / 폐기율 '+fmt(r.rate,2)+'%');
  let total=0;for(const [value,color,label] of [[r.production,'#9bbcf1','생산실적'],[r.other_scrap,'#c9ced8','이 외 폐기'],[r.scrap,'#e36b46','선택 부적합 폐기']]){total+=value;svg+='<rect x="'+(x(i)-bw/2)+'" y="'+yN(total)+'" width="'+bw+'" height="'+(value/maxN*plotH)+'" fill="'+color+'"><title>'+esc(label)+' · '+tip+'</title></rect>';}
  svg+='<text x="'+x(i)+'" y="'+(yN(r.input)-8)+'" text-anchor="middle" font-size="13">'+numberCell(r.input,'투입수')+'</text>';
  if(Number.isFinite(r.rate)){if(i&&Number.isFinite(rows[i-1].rate))svg+='<line x1="'+x(i-1)+'" y1="'+yR(rows[i-1].rate)+'" x2="'+x(i)+'" y2="'+yR(r.rate)+'" stroke="#a12e78" stroke-width="3"/>';svg+='<circle cx="'+x(i)+'" cy="'+yR(r.rate)+'" r="5" fill="#a12e78"><title>'+tip+'</title></circle><text x="'+x(i)+'" y="'+(yR(r.rate)-12)+'" text-anchor="middle" fill="#a12e78" font-size="15" font-weight="700">'+fmt(r.rate,2)+'%</text>';}
  svg+='<text x="'+x(i)+'" y="'+(H-B+24)+'" text-anchor="middle" font-size="13">'+esc(r.period)+'</text><text x="'+x(i)+'" y="'+(H-B+45)+'" text-anchor="middle" font-size="12" fill="#a12e78">폐기 '+fmt(r.scrap)+' · '+(r.rate===null?'—':fmt(r.rate,2)+'%')+'</text>';
 });
 return svg+'</svg><div class="legend"><span><i class="dot" style="background:#9bbcf1"></i>생산실적</span><span><i class="dot" style="background:#c9ced8"></i>이 외 폐기</span><span><i class="dot" style="background:#e36b46"></i>선택 부적합 폐기</span><span><i class="dot" style="background:#a12e78"></i>선택 부적합 폐기율</span></div>';
}
function actionTable(d,rows,keys){
 const wrap=document.createElement('div'),raw=document.createElement('div');raw.className='raw-evidence';raw.hidden=true;
 sortable(wrap,rows.map(r=>Object.fromEntries(keys.map(k=>[k,r[k]]))),'분석_상세',r=>{const source=rows.find(x=>x['제품코드']===r['제품코드']&&x['부적합']===r['부적합']);if(source)evidenceAction(raw,d,source);},'Click');wrap.append(raw);return wrap;
}
function finalReview(d,title='폐기율 종합보고서'){
 const e=reviewSection(title);e.classList.add('final-review');
 e.append(reviewNote('최근 월: '+(d.report?.['최근 월']||d.summary)));e.append(reviewNote('최근 흐름: '+(d.report?.['최근 흐름']||'')));
 if(d.effects?.length)e.append(reviewNote('제품코드로 나눈 실제 지표 변동: '+d.effects.map(r=>r['항목']+' '+signed(r['영향(%p)'])+'%p').join(' / ')+'. 제품군 분해와 같은 변화를 다른 상세 수준에서 설명하므로 두 분해를 더하지 않습니다.'));
 e.append(reviewNote('분류 기준: 최근 월 '+d.range+' / 직전 완료 3개월 '+d.baseline_range+'. 위 비교 탭은 요인 분석용이며 아래 분류 기준은 이 기간으로 고정합니다.'),reviewNote(d.mass_loss_rule),formulaGuide(d));
 const keys=['제품코드','부적합','직전3개월 투입수','전월 투입수','최근월 투입수','직전3개월 폐기수','최근월 폐기수','직전3개월 폐기율(%)','최근월 폐기율(%)','지표 영향(전월대비 %p)','대량불량','대량불량 근거'];
 for(const name of ['품질 악화','고질 불량','신규 관찰']){const rs=(d.queue||[]).filter(r=>r['분류']?.includes(name));const section=reviewSection(name+' · '+rs.length+'개');section.append(reviewNote(d.classification_rules?.[name]||''));section.append(actionTable(d,rs.slice(0,5),name==='신규 관찰'?['제품코드','부적합','신규 관찰 유형','신규 관찰 근거',...keys.slice(2)]:keys));e.append(section);}
 const details=document.createElement('details');details.innerHTML='<summary>전체 점검 대상 · 계산 기준</summary>'+d.notes.map(n=>'<p>'+esc(n)+'</p>').join('')+'<p>고질 불량과 품질 악화는 중복될 수 있습니다. 대상수를 합산하지 않습니다. 초과 폐기 추정은 절감 보장치가 아닙니다.</p>';details.append(actionTable(d,d.queue,['제품코드','부적합','판정','신규 관찰 유형',...keys.slice(2)]));e.append(details);
 e.append(reviewNote('분류 요약: '+(d.report?.['분류별']||[]).map(r=>r['분류']+' '+r['대상수']+'개').join(' / ')+'. 분류는 중복될 수 있습니다. 세부내용 Click에서 부적합 내역과 원인의견·판정의견을 볼 수 있습니다.'));
 const button=document.createElement('button');button.className='primary';button.textContent='종합보고서 PPT 다운로드';button.onclick=()=>exportReview(e.closest('.chartblock')||e.closest('.impactpanel')||e,title);e.append(button);return e;
}
function dashboardReview(d){const e=document.createElement('div');e.className='review-body';if(!d||d.empty){e.append(reviewNote(d?.message||'분석 자료 없음'));return e;}e.append(reviewNote('분석 기준 · 최근 월 '+d.range+' / 전월 대응기간 '+d.compare_range+' / 과거 기준 '+d.baseline_range));e.append(familyReview(d),driverReview(d),productFlowReview(d),finalReview(d));return e;}
function diagnosticCard(d){return dashboardReview(d);}
function layerReview(chart){
 const e=document.createElement('div');e.className='review-body';const d=chart.diagnostic;
 const trend=reviewSection('항목별 폐기율 · 최근 3개월 추세');const grid=document.createElement('div');grid.className='trend-grid';
 const rows=chart.recent_items||[];const keys=rows.length?Object.keys(rows[0]).filter(k=>k.endsWith(' (%)')):[];
 const peak=Math.max(...rows.flatMap(r=>keys.map(k=>r[k]).filter(Number.isFinite)),.1);
 rows.forEach(r=>{const c=document.createElement('article');c.className='trend-tile';const vals=keys.map(k=>r[k]);const delta=keys.length?r[keys.at(-1).replace(' (%)',' 증감(%p)')]:null;
 c.innerHTML='<h4>'+esc(r['부적합'])+'</h4>'+shortTrend(vals,keys.map(k=>k.slice(2,7).replace('-','년 ')+'월'),peak)+'<p>전월 대비 <strong class="'+(delta>0?'delta-up':delta<0?'delta-down':'')+'">'+signed(delta)+'%p</strong></p>';
 const b=document.createElement('button');b.textContent='폐기현황 CSV';b.onclick=()=>downloadScrap(chart,r['부적합']);c.append(b);grid.append(c);});trend.append(grid);
 const valid=rows.map(r=>({name:r['부적합'],v:keys.length?r[keys.at(-1).replace(' (%)',' 증감(%p)')]:null})).filter(r=>Number.isFinite(r.v)).sort((a,b)=>b.v-a.v);
 trend.append(reviewNote(valid.length?'최근 월 '+valid[0].name+' '+signed(valid[0].v)+'%p'+(valid.length>1?' / '+valid.at(-1).name+' '+signed(valid.at(-1).v)+'%p':'')+'. 각 선의 분모는 이 제품군(선택 조건)의 전체 투입수입니다. 같은 축으로 비교하며 부분월은 기간에 주의하세요.':'비교 자료가 부족해 증감을 판단하지 않았습니다.'));e.append(trend);
 if(d&&!d.empty)e.append(driverReview(d),finalReview(d,'제품군 개선 종합보고서'));return e;
}

async function exportReview(node,title){try{toast('PPT 보고서 생성 중…');await exportPptxReview(node,title);toast('PPT 보고서를 내려받았습니다.');}catch(e){toast('PPT 생성 실패: '+e.message);}}

function familyOverview(charts){const e=reviewSection('제품군별 개선 종합 정리');const rows=[];for(const c of charts){const d=c.diagnostic;if(!d||d.empty)continue;for(const name of ['품질 악화','고질 불량','신규 관찰']){const r=d.queue.find(r=>r['분류']?.includes(name));rows.push({'구분':c.scope,'제품군':c.product_group,'분류':name,'먼저 확인할 제품':r?.['제품코드']||'해당 없음','부적합':r?.['부적합']||'—','전월 투입수':r?.['전월 투입수'],'최근월 투입수':r?.['최근월 투입수'],'최근월 폐기수':r?.['조회 폐기수'],'신규 관찰 유형':r?.['신규 관찰 유형']||'해당 없음'});}}e.insertAdjacentHTML('beforeend',table(rows));e.append(reviewNote('위 표는 제품군별 첫 점검 대상을 모은 것입니다. 개발 합계와 NP·EP, 품질 악화와 고질 불량은 중복될 수 있어 합산하지 않습니다.'));const b=document.createElement('button');b.textContent='층별 종합보고서 PPT 다운로드';b.onclick=()=>exportReview(e.parentElement,'층별 종합보고서');e.append(b);return e;}

function comparisonNote(d){
 return reviewNote('최근 월: '+d.range+' (선택 조건 전체 투입 '+numberCell(d.after.input,'투입수')+') ↔ 전월 대응기간: '+d.compare_range+' (전체 투입 '+numberCell(d.before.input,'투입수')+'). 표의 투입수는 해당 제품의 생산실적 + 전체 폐기수이며, 부적합이 여러 개면 같은 제품 투입수가 반복됩니다. 합산하지 않습니다. 투입 0은 “투입없음”, 발생률 계산 불가는 —로 표시합니다.');
}
function formulaGuide(d){
 const e=document.createElement('details');e.className='formula-guide';e.innerHTML='<summary>산출 기준 · 기간과 산식 보기</summary>';
 e.append(reviewNote('전월 비교: '+d.compare_range+' ↔ '+d.range+'. 과거 기준: '+d.baseline_range+' (직전 완료 3개월). 재투입 이력 확인 범위: '+d.history_range+'. 부분월은 전월 대응 일자로 비교합니다. 자료가 없는 기간은 최초 발생 여부를 확정할 수 없습니다.'));
 const rows=[
 ['제품 구분과 제외','생산실적·폐기현황 각 행의 양산/NP/EP를 사용합니다. 제품코드 [구분]별로 분모·분자를 분리하며 과거 전환 이력은 적용하지 않습니다. H 시작 코드는 제외합니다. 제품군 기준이 없으면 미분류에 포함합니다.'],
 ['집계일','생산실적은 생산실적일, 폐기는 폐기현황의 DRB 집계일(C/D열). 발생일과 DRB월 차이는 분류 조건으로 사용하지 않습니다.'],
 ['투입수','생산실적 + 전체 폐기수. 실제 공정 투입을 직접 측정한 값이 아니라 지표 계산용 투입입니다. 부적합 필터는 분모를 줄이지 않습니다.'],
 ['총 폐기율 / 항목 발생률','총 폐기수 ÷ 전체 투입수 × 100 / 해당 제품·부적합 폐기수 ÷ 해당 제품 전체 투입수 × 100. 투입 0이면 계산하지 않습니다.'],
 ['제품군 투입비율','해당 제품군 투입수 ÷ 선택 조건 전체 투입수 × 100. 제품 투입비율도 같은 방식입니다.'],
 ['전체 투입수 대비 제품군 폐기율 / 누적 항목 폐기율','제품군 폐기수 또는 해당 부적합 폐기수 ÷ 그래프의 선택 조건 전체 투입수 × 100. 제품 자체 발생률과 분모가 다릅니다.'],
 ['지표 영향(선택 비교기간 대비 %p)','조회기간 해당 항목 폐기수 ÷ 최근월 전체 투입수 × 100 − 선택 비교기간 해당 항목 폐기수 ÷ 비교기간 전체 투입수 × 100. 모든 항목 영향의 합 = 총 폐기율 증감.'],
 ['상승 5개 · 하락 5개','지표 영향이 양수인 큰 값 5개 / 음수인 작은 값 5개. 표시 외 영향은 나머지 항목의 합. 5개 미만이면 있는 항목만 표시합니다.'],
 ['대량불량 통계 참고 상한','p0=직전3개월 항목 폐기수/제품 투입수, n0=기준 투입수, n1=현재 투입수. 참고 상한 = min(1, p0 + 3×√[p0×(1−p0)×(1/n0+1/n1)])×100. 기준 추정 오차를 포함한 독립 비율 차이의 3σ 선별식입니다. 짧은 기준기간·LOT 내 상관·다항목 탐색 때문에 확정 통계 판정이나 검증된 관리한계가 아닙니다.'],
 ['직전3개월 발생률','직전 완료 3개월 해당 항목 폐기수 합 ÷ 같은 기간 해당 제품 전체 투입수 합 × 100. 월별 비율의 단순 평균이 아닙니다.'],
 ['초과 폐기 추정(개)','최근월 항목 폐기수 − 최근월 제품 투입수 × 직전3개월 발생률 ÷ 100. 기준/최근 투입 각각 30개 이상, 기준기간 2개월 이상 투입 및 자료 확보 때만 계산. 절감 보장치가 아닙니다.'],
 ['목표 대비 GAP','실적 폐기율 − 같은 기간·구분·제품군·Class에 등록된 목표(%). 단위 %p. 일치하는 목표가 없으면 계산하지 않습니다.'],
 ['투입구성 영향 / 군내 폐기율 영향','w=투입비중(0~1), r=자체 폐기율(0~1), 0=전월, 1=최근월. 구성: 100×(w1−w0)×(r0+r1)/2. 군내: 100×(r1−r0)×(w0+w1)/2.'],
 ['신규·중단 영향','한 기간 투입이 0인 군/제품은 100×(w1×r1−w0×r0)로 별도 계산(미투입 쪽 기여 0). 세 영향의 합 = 지표 증감. 제품군 분해와 제품코드 분해는 서로 더하지 않습니다.'],
 ['추세와 변화','연속 상승/하락: 최근 3개 완료월 모두 투입 30개 이상이고 발생률이 연속 증가/감소. 전월 대비 증감은 최근 값 − 전월 값. %p는 두 퍼센트 값의 차이입니다.'],
 ['반올림과 분류','총 폐기율 소수 1자리, 세부 폐기율·증감 2자리. 계산과 정렬은 반올림 전 값으로 수행합니다. 품질 악화·고질 불량·신규 관찰의 상세 조건은 각 표 위에 표시합니다.']
 ].map(([항목,산출방법])=>({항목,산출방법}));e.insertAdjacentHTML('beforeend',table(rows));return e;
}
