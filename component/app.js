'use strict';
const BUILD_VERSION='2609V01';
const RELEASE_ID='261011 R09';
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=(v,d=0)=>v===null||v===undefined?'—':Number(v).toLocaleString('ko-KR',{minimumFractionDigits:d,maximumFractionDigits:d});
let me={username:'게스트',role:'guest',csrf:''},meta,page='dashboard',masterTab='products',auditRows=[],lastQuery,chartIndex=0,setupMode=false;
let dashboardTab='all',stratifiedTab='all';let renderGeneration=0;let layerReady=false;const appliedQueries={};
let hs={scopes:new Set(),categories:new Set(),groups:new Set(),levels:new Set(),codes:new Set(),details:{},defects:new Set(),names:{}};
const scales=new Map();
const titles={dashboard:['DASHBOARD','Si 전체 · 양산 · 개발(EP+NP) · 개발(EP) · 개발(NP)'],stratified:['층별 대시보드','양산 · 개발(EP+NP) · 개발(NP) · 개발(EP) / 제품군별 누적 폐기율'],layer_analysis:['층별 분석','제품군 · 제품코드 · 기간을 선택하여 누적차트로 분석'],analysis:['지표분석','제품별 투입비율 · 폐기율 · 폐기유형의 전체율 기여 및 변화 영향'],master:['기준정보·원본 관리','제품군 · 난이도 · 폐기유형 매핑 / 생산·폐기 원본 현황'],targets:['목표관리','연도 · 분기 · 월 목표를 실제 폐기율과 비교']};
const colors=['#ed5157','#4b79cf','#eca064','#8ca7db','#5ca99b','#c9d0da'];
async function api(path,data){
 if(['save','reload','excel-commit'].includes(path)&&me.role==='guest'){await showLogin();throw Error('수정자 로그인 후 저장을 다시 눌러주세요.');}
 const r=await fetch('/api/'+path,{method:data===undefined?'GET':'POST',headers:data===undefined?{}:{'Content-Type':'application/json','X-CSRF-Token':me?.csrf||''},body:data===undefined?undefined:JSON.stringify(data)});
 const v=await r.json();if(!r.ok){if(r.status===401&&['save','reload','excel-commit'].includes(path))showLogin();if(r.status===401&&['layer','mix','explore','analysis'].includes(path))throw Error('조회에는 로그인이 필요하지 않습니다. 실행 중인 이전 서버를 종료하고 새 파일 전체를 적용한 후 RUN.bat으로 재시작하세요.');throw Error(v.error||'요청 실패');}return v;
}
function toast(s){$('toast').textContent=s;$('toast').style.display='block';setTimeout(()=>$('toast').style.display='none',4500)}
async function showLogin(){
 me=await api('me');setupMode=!!me.setup_available;
 $('login').hidden=false;$('app').hidden=true;$('loginerror').textContent='';
 $('logintitle').textContent=setupMode?'첫 수정자 계정 등록':'수정자 로그인';
 $('loginsubmit').textContent=setupMode?'계정 등록 후 로그인':'로그인';
 $('confirmrow').hidden=!setupMode;$('confirm').required=setupMode;
 $('loginhelp').textContent=setupMode?'수정이 필요할 때만 계정을 만드세요. 비밀번호는 10자 이상이며 화면에 입력합니다.':'기존 수정자 계정으로 로그인하세요. 추가 계정은 ADD_USER.bat에서 등록할 수 있습니다.';
}
function identity(){ $('identity').textContent=me.role==='guest'?'게스트 · 자유 조회':me.username+' · '+me.role;$('logout').textContent=me.role==='guest'?'수정자 로그인':'로그아웃';}
function options(id,values){const el=$(id);const current=new Set(Array.from(el.selectedOptions||[]).map(x=>x.value));el.innerHTML=values.map(v=>{const value=typeof v==='object'?v.value:v;const label=typeof v==='object'?v.label:v;return `<option value="${esc(value)}" ${current.has(String(value))?'selected':''}>${esc(label)}</option>`}).join('');}
function values(id){return Array.from($(id).selectedOptions).map(x=>x.value)}
function query(){const q={customers:customerValues(),customer_filter_active:true,customers_all:customerValues().length===(meta.customers||[]).length};for(const k of ['start','end','grain','scope','defect_mode'])q[k]=$(k).value;for(const k of ['groups','levels','codes','defects'])q[k]=values(k);for(const k of ['years','quarters','months','weeks'])q[k]=Math.max(0,Math.min(60,Number($(k).value)||0));q.groups=[...hs.groups];q.levels=[...hs.levels];q.codes=[...hs.codes];q.detail_filters=Object.fromEntries([...hs.groups].map(g=>[g,[...(hs.details[g]||[])]]));q.defect_filters=Object.fromEntries([...hs.defects].map(g=>[g,[...(hs.names[g]||[])]]));q.stack_mode=hs.defects.size?'selected':'worst';q.stack_items=[];if(Object.values(hs.names).some(v=>v.size))q.defect_mode='raw';q.detail_period=$('detail_period').value;if(['stratified','layer_analysis'].includes(page))q.defects=[];q.compare_start='';q.compare_end='';q.scopes=[...(hs.scopes||[])];q.scrap_categories=[...(hs.categories||[])];Object.assign(q,worstQuery());q.period_config=true;q.chart_tables=true;q.custom_layer=page==='layer_analysis';if(['dashboard','stratified'].includes(page)){q.scopes=[];q.scrap_categories=[];q.groups=[];q.levels=[];q.codes=[];q.defects=[];q.detail_filters={};q.defect_filters={};q.stack_mode='worst';q.defect_mode='group';q.dashboard_signals=page==='stratified';q.stratified_tabs=page==='stratified';q.detail_period='latest';}if(!['analysis','layer_analysis'].includes(page))q.scope='전체';if(page==='layer_analysis')q.scope='전체';return q}
function fillDefects(){options('stack_items',$('defect_mode').value==='group'?[...new Set(meta.defects.map(x=>x.defect_group))].sort():meta.defects.map(x=>x.name));options('defects',$('defect_mode').value==='group'?[...new Set(meta.defects.map(x=>x.defect_group))].sort():meta.defects.map(x=>x.name));renderStackChecks();}
function renderStackChecks(){if($('defect_mode').value==='raw'){$('stackChecks').innerHTML='<p class="guide">위 조회 조건의 <b>부적합유형 → 개별 부적합</b>에서 복수 체크하세요. 부모만 선택하면 해당 개별항목 전체를 포함합니다.</p>';return;}const selected=new Set(values('stack_items'));checks('stackChecks',Array.from($('stack_items').options).map(o=>({value:o.value,label:o.textContent})),selected,()=>{for(const o of $('stack_items').options)o.selected=selected.has(o.value);$('stack_mode').value='selected';$('draftNotice').textContent='관심 항목 변경됨 · 조회 적용 필요';});}
function fillCodes(){const s=$('codeSearch').value.toLowerCase();const selected=new Set(values('codes'));options('codes',meta.products.filter(r=>selected.has(r.code)||`${r.code} ${r.name}`.toLowerCase().includes(s)).map(r=>({value:r.code,label:r.code+' · '+r.name})));}
function defaults(){renderCustomers(true);layerReady=false;delete appliedQueries[page];$('compare_enabled').checked=false;$('worst_mode').value='latest';$('worst_month').value=meta.end.slice(0,7);$('worst_year').value=meta.end.slice(0,4);$('worst_week').value=1;$('worst_start').value=meta.start;$('worst_end').value=meta.end;syncExtraControls();$('hCodeSearch').value='';$('codeSearch').value='';$('defect_mode').value='group';fillDefects();hs={scopes:new Set(),categories:new Set(),groups:new Set(),levels:new Set(),codes:new Set(),details:{},defects:new Set(),names:{}};renderHierarchy();$('stack_mode').value='worst';$('detail_period').value='latest';for(const o of $('stack_items').options)o.selected=false;renderStackChecks();$('start').value=meta.start;$('end').value=meta.end;$('grain').value='mixed';$('years').value=3;$('quarters').value=3;$('months').value=3;$('weeks').value=page==='dashboard'?0:4;$('scope').value='전체';$('compare_start').value='';$('compare_end').value='';for(const id of ['groups','levels','codes','defects'])for(const o of $(id).options)o.selected=false;}
async function enter(){meta=await api('meta');if(meta.app_version!==BUILD_VERSION||meta.release_id!==RELEASE_ID){$('login').hidden=true;$('app').hidden=false;$('content').innerHTML='<section class="card error">화면과 서버 버전이 다릅니다. 새 ZIP의 프로그램 전체를 같은 GitHub 폴더에 적용한 후 Streamlit에서 Reboot 하세요. 기존 data·input 폴더는 유지하세요.</section>';return;}$('login').hidden=true;$('app').hidden=false;$('identity').textContent=me.username+' · '+me.role;renderCustomers();options('groups',meta.groups);options('levels',meta.levels);fillCodes();fillDefects();defaults();$('cutoff').textContent='수정일 '+meta.release_date+' · 버전 '+RELEASE_ID+' · CUT-OFF '+meta.end.replace(/-/g,'');$('banner').textContent=`기준정보 확인 대상 ${meta.review_count}개 · 원본 점검 ${meta.issues.length}건. 미분류·미등록은 제외하지 않고 별도 표시합니다. 목표 미등록은 점선을 표시하지 않습니다.`;renderDuplicateAlert();await render();}
$('loginform').onsubmit=async e=>{e.preventDefault();try{me=await api(setupMode?'setup':'login',{username:$('username').value,password:$('password').value,confirm:$('confirm').value});$('password').value='';$('confirm').value='';$('login').hidden=true;$('app').hidden=false;identity();toast('로그인되었습니다. 원하는 변경을 저장하세요.');if(page==='master'&&masterTab==='sources')await render();}catch(e){$('loginerror').textContent=e.message}};
$('cancelLogin').onclick=()=>{$('login').hidden=true;$('app').hidden=false;$('password').value='';$('confirm').value='';};
$('logout').onclick=async()=>{if(me.role==='guest')return showLogin();await api('logout',{});me=await api('me');identity();await render();};
document.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>switchPage(b.dataset.page));
$('query').onclick=()=>{try{appliedQueries[page]=structuredClone(query());if(['analysis','layer_analysis'].includes(page))layerReady=true;$('draftNotice').textContent='';return render().catch(e=>toast(e.message));}catch(e){toast(e.message);}};$('reset').onclick=()=>{defaults();render()};$('defect_mode').onchange=()=>{if($('defect_mode').value==='group')hs.names={};fillDefects();renderHierarchy();};$('codeSearch').oninput=fillCodes;
$('export').onclick=async()=>{try{const r=await fetch('/api/export',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':me.csrf},body:JSON.stringify(appliedQueries[page]||query())});if(!r.ok)throw Error((await r.json()).error);download(await r.blob(),'si_detail.csv')}catch(e){toast(e.message)}};
function download(blob,name){const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
function csv(rows,name){if(!rows.length)return toast('내보낼 데이터가 없습니다.');const keys=Object.keys(rows[0]);const cell=x=>'"'+String(x??'').replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"';download(new Blob(['\ufeff'+[keys,...rows.map(r=>keys.map(k=>r[k]))].map(r=>r.map(cell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}),name)}
function deltaClass(value,key){return typeof value==='number'&&/증감|변화|영향|기여/.test(key)?(value>0?'delta-up':value<0?'delta-down':''):'';}
function numberCell(value,key){if(value===0&&/투입수|제품 투입|비교 투입|조회 투입/.test(key)&&!/%|비율|변화|증감/.test(key))return "투입없음";const changed=/증감|변화|영향|기여/.test(key);const digits=key.includes('%')?(!changed&&(/총폐기율/.test(key)||key==='폐기율(%)')?1:2):0;return (changed&&value>0?'+':'')+fmt(value,digits);}
const reportTables=new Map();let reportTableId=0;
function table(rows,cols,limit=500){if(!rows.length)return '<div class="empty">해당 데이터가 없습니다.</div>';cols=cols||Object.keys(rows[0]);const reportId=++reportTableId;reportTables.set(String(reportId),[cols,...rows.map(r=>cols.map(c=>typeof r[c]==='number'?numberCell(r[c],c):String(r[c]??'—')))]);return `<div class="tablewrap"><table data-report-table="${reportId}"><thead><tr>${cols.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${rows.slice(0,limit).map(r=>`<tr>${cols.map(c=>`<td data-column="${esc(c)}" class="${typeof r[c]==='number'?'num ':''}${deltaClass(r[c],c)}">${c==='대량불량'&&r[c]==='주의'?'<span class="bulk-warning">주의</span>':typeof r[c]==='number'?numberCell(r[c],c):esc(r[c]??'—')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>${rows.length>limit?`<small>총 ${rows.length}행 중 ${limit}행 표시. CSV는 전체를 제공합니다.</small>`:''}`;}
function svgChart(chart,id,quantity=false){
 const points=chart.points,W=Math.max(1000,chart.points.length*(chart.kind==='multi'?80:48)),H=330,L=55,R=quantity?65:25,T=25,B=86;let hi=0;
 for(const p of points){hi=Math.max(hi,p.rate||0,p.target||0,...Object.values(p.stack||{}).filter(Number.isFinite))}
 let auto=chart.unit==='mix'?110:Math.max(.5,Math.ceil(hi*1.25*2)/2),saved=scales.get(id)||{},lo=saved.min??0,max=saved.max??auto;
 if(max<=lo)max=lo+1;const h=H-T-B,w=W-L-R,x=i=>L+w*(i+.5)/points.length,y=v=>T+h-(v-lo)/(max-lo)*h;
 const peak=Math.max(1,...points.map(p=>Math.max(p.production,p.selected_scrap)));const qmax=saved.qmax||Math.ceil(peak*1.2),qy=v=>T+h-v/qmax*h;
 let out=`<svg class="chartsvg" style="width:100%;min-width:${chart.kind==='multi'&&points.length>12?points.length*80+'px':chart.full_range&&points.length>24?points.length*48+'px':'0'}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(chart.title)}"><defs><clipPath id="clip${id}"><rect x="${L}" y="${T}" width="${chart.kind==='stack'?W-L-5:w}" height="${h}"/></clipPath></defs>`;
 for(let i=0;i<=5;i++){const v=lo+(max-lo)*i/5,Y=y(v);out+=`<line x1="${L}" y1="${Y}" x2="${W-R}" y2="${Y}" stroke="#e9eef5"/><text x="${L-9}" y="${Y+4}" text-anchor="end" font-size="11" fill="#718298">${fmt(v,1)}%</text>`;if(quantity)out+=`<text x="${W-R+7}" y="${Y+4}" font-size="10" fill="#8b9bb0">${fmt(qmax*i/5)}</text>`;}
 const bw=Math.min(48,w/Math.max(1,points.length)*.55);
 out+=`<g clip-path="url(#clip${id})">`;
 for(let i=0;i<points.length;i++){const p=points[i];if(quantity){for(const [k,c,dx] of [['production','#dbe5f5',-bw/4],['selected_scrap','#95b6e5',bw/4]])out+=`<rect x="${x(i)+dx-bw/4}" y="${qy(p[k])}" width="${bw/2}" height="${T+h-qy(p[k])}" fill="${c}"><title>${esc(prettyPeriod(p.label))} ${k==='production'?'생산':'선택 폐기'} ${fmt(p[k])}</title></rect>`;}
  else if(chart.kind==='stack'){let sum=0;const top=new Set(chart.legend.map((k,j)=>({k,j,v:p.stack[k]||0})).filter(z=>z.v>0).sort((a,b)=>b.v-a.v||a.j-b.j).slice(0,3).map(z=>z.k));for(let j=0;j<chart.legend.length;j++){const k=chart.legend[j],v=p.stack[k]||0,bottom=sum;sum+=v;const tip=p.label+' · '+p.start.slice(0,4)+'\n'+k+'\n'+fmt(v,2)+'%';out+=`<rect tabindex="0" data-tip="${esc(tip)}" aria-label="${esc(tip)}" x="${x(i)-bw/2}" y="${y(sum)}" width="${bw}" height="${Math.max(0,y(bottom)-y(sum))}" fill="${colors[j%colors.length]}"><title>${esc(k)} ${fmt(v,2)}%</title></rect>`;if(top.has(k))out+=`<text class="segment-label" pointer-events="none" x="${x(i)}" y="${(y(bottom)+y(sum))/2+3}" text-anchor="middle" font-size="11" font-weight="600" fill="${j>=3?'#26364b':'white'}">${fmt(v,2)}</text>`;}
  }
  if(chart.kind==='stack'&&p.rate!==null)out+=`<text x="${x(i)}" y="${Math.max(T+12,y(p.rate)-7)}" text-anchor="middle" font-size="13" font-weight="700" fill="#b42318">${fmt(p.rate,1)}%</text>`;
  if(Number.isFinite(p.target))out+=`<line x1="${x(i)-bw/2}" x2="${x(i)+bw/2}" y1="${y(p.target)}" y2="${y(p.target)}" stroke="#3154e6" stroke-width="3" stroke-dasharray="2 3"><title>목표 ${fmt(p.target,2)}%</title></line>`;
 }
 if((chart.kind!=='stack'&&chart.kind!=='multi')||quantity){for(let i=0;i<points.length;i++){const p=points[i];if(p.rate===null)continue;if(i&&points[i-1].rate!==null&&points[i-1].grain===p.grain)out+=`<line x1="${x(i-1)}" y1="${y(points[i-1].rate)}" x2="${x(i)}" y2="${y(p.rate)}" stroke="#d92332" stroke-width="4"/>`;out+=`<circle cx="${x(i)}" cy="${y(p.rate)}" r="5" fill="#d92332" stroke="white" stroke-width="1.5"><title>${esc(prettyPeriod(p.label))} ${fmt(p.rate,1)}%</title></circle>`;}}
 if(chart.kind==='multi'){for(let j=0;j<chart.legend.length;j++){const k=chart.legend[j],c=colors[j%colors.length];for(let i=0;i<points.length;i++){const p=points[i],v=p.stack[k];if(v==null)continue;const prev=i?points[i-1]:null;if(prev&&prev.stack[k]!=null&&prev.grain===p.grain)out+=`<line x1="${x(i-1)}" y1="${y(prev.stack[k])}" x2="${x(i)}" y2="${y(v)}" stroke="${c}" stroke-width="3"/>`;const tip=p.start+' ~ '+p.end+'\n'+k+' 자체 폐기율 '+fmt(v,2)+'%';out+=`<circle tabindex="0" data-tip="${esc(tip)}" cx="${x(i)}" cy="${y(v)}" r="4" fill="${c}" stroke="white"><title>${esc(tip)}</title></circle>`;}}}
 if(chart.kind==='multi'){for(let i=0;i<points.length;i++){const labels=chart.legend.map((k,j)=>({k,j,v:points[i].stack[k]})).filter(a=>a.v!=null&&a.v>=lo&&a.v<=max).map(a=>({...a,at:y(a.v)})).sort((a,b)=>a.at-b.at);let last=T-8;for(const a of labels){a.ly=Math.max(T+9,a.at-10,last+17);last=a.ly;}if(labels.length&&last>T+h-9){const shift=last-(T+h-9);for(const a of labels)a.ly-=shift;}for(const a of labels){const c=colors[a.j%colors.length];out+=`<line x1="${x(i)}" y1="${a.at}" x2="${x(i)}" y2="${a.ly}" stroke="${c}" stroke-opacity=".5"/><rect x="${x(i)-27}" y="${a.ly-8}" width="54" height="16" rx="5" fill="white" fill-opacity=".94" stroke="${c}" stroke-opacity=".22"/><text class="trend-value" x="${x(i)}" y="${a.ly+4}" text-anchor="middle" font-size="11" font-weight="700" fill="${c}" pointer-events="none">${fmt(a.v,2)}%</text>`;}}}
 out+='</g>';
 for(let i=0;i<points.length;i++){const p=points[i];if(chart.kind!=='stack'&&p.rate!==null&&p.rate>=lo&&p.rate<=max)out+=`<text x="${x(i)}" y="${Math.max(T+10,y(p.rate)-10)}" text-anchor="middle" font-size="12" fill="#25394e">${fmt(p.rate,1)}%</text>`;if(Number.isFinite(p.target))out+=`<text class="target-value" x="${x(i)}" y="${H-9}" text-anchor="middle" font-size="11" font-weight="700" fill="#3154e6">목표 ${fmt(p.target,1)}%</text>`;const label=p.label;out+=`<text x="${x(i)}" y="${H-B+21}" text-anchor="middle" font-size="11" fill="#566b83">${esc(label)}</text><text x="${x(i)}" y="${H-B+37}" text-anchor="middle" font-size="9" fill="#96a4b4">${esc(p.start.slice(0,4))}년</text>`;if(i&&points[i-1].grain!==p.grain){const sep=(x(i-1)+x(i))/2;out+=`<line x1="${sep}" x2="${sep}" y1="${T}" y2="${H-18}" stroke="#cbd5e1" stroke-dasharray="3 5"/>`;}}
 return out+'</svg>';
}
function attachTooltip(card){
 let tip=document.getElementById('chartTooltip');if(!tip){tip=document.createElement('div');tip.id='chartTooltip';tip.setAttribute('role','tooltip');tip.hidden=true;document.body.append(tip);}
 const hide=()=>{tip.hidden=true;};card.querySelectorAll('[data-tip]').forEach(node=>{const show=e=>{tip.textContent=node.dataset.tip;tip.hidden=false;const rect=node.getBoundingClientRect();const px=e.clientX??rect.x,py=e.clientY??rect.y;tip.style.left=Math.min(px+16,window.innerWidth-tip.offsetWidth-12)+'px';tip.style.top=Math.max(8,Math.min(py+12,window.innerHeight-tip.offsetHeight-12))+'px';};node.onmouseenter=show;node.onmousemove=show;node.onmouseleave=hide;node.onfocus=show;node.onblur=hide;});card.onmouseleave=hide;
}
async function downloadScrap(chart,bucket,code){try{const q={...chart.download_query,stack_items:chart.stack_items,download_bucket:bucket};if(code)q.codes=[code];const r=await fetch('/api/scrap-download',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(q)});if(!r.ok)throw Error((await r.json()).error);download(await r.blob(),'폐기현황_'+bucket.replace(/[\\/:*?"<>|]/g,'_')+'.csv');}catch(e){toast(e.message);}}
function chartCard(chart,quantity=false){
 const id='c'+chartIndex++,key=page+'|'+chart.title,saved=scales.get(key)||{};scales.set(id,saved);
 const card=document.createElement('section');card.className='card chartblock';card.__reportChart=chart;card.innerHTML=`<div class="charthead"><h3>${esc(chart.title)}</h3><div class="scale">Y축 % <input type="number" step="0.1" data-scale="min" value="${saved.min??''}" placeholder="0"><span>~</span><input type="number" step="0.1" data-scale="max" value="${saved.max??''}" placeholder="자동">${quantity?'<input type="number" data-scale="qmax" placeholder="수량 최대">':''}</div></div><div class="legend">${['stack','multi'].includes(chart.kind)?chart.legend.map((k,i)=>`<span><i class="dot" style="background:${colors[i%colors.length]}"></i>${esc(k)}</span>`).join(''):'<span>폐기율 · 총폐기율 소수점 1자리</span>'}</div><div class="drawing"></div>`;
 if(chart.points.some(p=>Number.isFinite(p.target)))card.querySelector('.legend').insertAdjacentHTML('beforeend','<span class="target-legend">┄ 목표 폐기율 (파랑)</span>');
 if(chart.points.length)card.querySelector('.legend').insertAdjacentHTML('beforebegin','<small>표시기간: '+esc(chart.points[0].start)+' ~ '+esc(chart.points[chart.points.length-1].end)+'</small>');
 if(chart.ranking_range)card.querySelector('.legend').insertAdjacentHTML('beforebegin','<small>WORST 선정기간: '+esc(chart.ranking_range)+'</small>');
 const targetPoint=[...chart.points].reverse().find(p=>Number.isFinite(p.target)&&Number.isFinite(p.rate));if(targetPoint)card.querySelector('.legend').insertAdjacentHTML('afterend','<p class="goal-gap">'+esc(targetPoint.label)+' · 목표 '+fmt(targetPoint.target,1)+'% · 실적 '+fmt(targetPoint.rate,1)+'% · GAP <b class="'+(targetPoint.rate>targetPoint.target?'delta-up':'delta-down')+'">'+(targetPoint.rate>targetPoint.target?'+':'')+fmt(targetPoint.rate-targetPoint.target,2)+'%p</b></p>');
 const draw=()=>{card.querySelector('.drawing').innerHTML=svgChart(chart,id,quantity);attachTooltip(card);};draw();
 card.querySelectorAll('[data-scale]').forEach(input=>input.onchange=()=>{const v=input.value===''?undefined:Number(input.value),s={...(scales.get(id)||{}),[input.dataset.scale]:v};if((s.max!==undefined&&s.max<=(s.min??0))||(s.qmax!==undefined&&s.qmax<=0))return toast('축 범위를 확인하세요.');scales.set(id,s);scales.set(key,s);draw();});
 if(chart.group_charts){const box=document.createElement('div');box.className='groupcharts';card.append(box);chart.group_charts.forEach(c=>box.append(chartCard(c)));if(chart.diagnostic)card.append(dashboardReview(chart.diagnostic));}
 else if(chart.layer_report){card.append(layerReview(chart));}
 else if(chart.diagnostic){card.append(diagnosticCard(chart.diagnostic));}
 if(!chart.group_charts&&!chart.layer_report&&chart.comment){const p=document.createElement('p');p.className='chartcomment';p.textContent=chart.comment;card.append(p);}
 return card;
}
async function render(){for(const id of reportTables.keys())if(!document.querySelector('[data-report-table="'+id+'"]'))reportTables.delete(id);
 const generation=++renderGeneration;
 const tooltip=document.getElementById('chartTooltip');if(tooltip)tooltip.hidden=true;
 document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));$('title').textContent=titles[page][0];$('subtitle').textContent=titles[page][1];$('filters').hidden=false;for(const id of ['start','end','grain','scope','export'])$(id).closest('label')?$(id).closest('label').hidden=['master','targets'].includes(page):$(id).hidden=['master','targets'].includes(page);$('filters').querySelector('details').hidden=['master','targets'].includes(page);
 $('grain').closest('label').hidden=['analysis','master','targets'].includes(page);for(const id of ['years','quarters','months','weeks'])$(id).closest('label').hidden=false;$('stack_level').value=$('defect_mode').value;$('analysiscontrols').hidden=true;$('filters').querySelector('details').hidden=['master','targets'].includes(page);$('scope').closest('label').hidden=!['analysis','layer_analysis'].includes(page);$('stackcontrols').hidden=!['stratified','layer_analysis'].includes(page);$('defects').disabled=['stratified','layer_analysis'].includes(page);
 renderHierarchy();const simple=['dashboard','stratified'].includes(page);$('hierarchy').hidden=simple||['master','targets'].includes(page);$('filters').querySelector('details').hidden=true;$('grain').closest('label').hidden=!['dashboard','stratified','layer_analysis','analysis'].includes(page);$('periodCounts').hidden=['master','targets'].includes(page);$('stackcontrols').hidden=true;$('comparisoncontrols').hidden=true;$('analysiscontrols').hidden=true;$('export').hidden=simple||['master','targets'].includes(page);$('filterNotice').textContent=page==='targets'?'목표는 구분·제품군·Class·기간이 일치할 때 표시합니다. 주차·개별 코드·복수 Class·부적합별 목표를 임의 계산하지 않습니다.':page==='master'?'제품 기준정보에는 제품 조건을, 폐기유형 기준정보에는 부적합 조건을 적용합니다. 원본·감사이력은 전체를 유지합니다.':'';
 $('scope').closest('label').hidden=page!=='analysis';$('worstcontrols').hidden=!['stratified','layer_analysis','analysis'].includes(page);$('applycontrols').hidden=['dashboard','stratified','master','targets'].includes(page);$('query').hidden=['dashboard','stratified'].includes(page);$('impactcontrols').hidden=page!=='analysis';syncExtraControls();
 const content=$('content');content.innerHTML='<div class="card empty">데이터를 계산하고 있습니다…</div>';chartIndex=0;
 try{
 if(page==='master')return await renderExcelAdmin('master');if(page==='targets')return await renderExcelAdmin('targets');
 const q=structuredClone(['dashboard','stratified'].includes(page)?query():(appliedQueries[page]||query()));lastQuery=q;if(q.grain==='mixed'&&!['years','quarters','months','weeks'].some(k=>q[k]>0))throw Error('표시할 기간 개수를 하나 이상 입력하세요.');if(q.grain!=='mixed'&&!q[{year:'years',quarter:'quarters',month:'months',week:'weeks'}[q.grain]])throw Error('선택한 주기의 표시 개수를 1 이상 입력하세요.');
 if(['layer_analysis','analysis'].includes(page)&&!layerReady){content.innerHTML='<section class="card empty"><h2>조회 조건을 지정하세요</h2><p>제품군·제품코드·구분·기간을 선택하고 <strong>조회 적용</strong>을 누르세요.</p><p>이 영역에 기존 층별 누적차트와 제품코드×부적합 현황표가 표시됩니다.</p></section>';return;}
 if(page==='layer_analysis')return await renderReport('layer',q,generation);
 if(page==='analysis')return await renderImpact(q,generation);
 const r=await api(page,q);if(generation!==renderGeneration)return;if(page==='dashboard')renderDashboardTabs(r);else if(page==='stratified')renderStratifiedTabs(r);
 }catch(e){if(generation!==renderGeneration)return;content.innerHTML=`<div class="card error">${esc(e.message)}</div>`;}
}
function auditTable(entity){const rows=auditRows.filter(r=>!entity||r.entity===entity).map(r=>({'수정 시각 (한국)':new Date(r.at).toLocaleString('ko-KR',{timeZone:'Asia/Seoul',hour12:false}),'수정자':r.actor,'대상':r.entity,'키':r.item,'변경 전':r.before_json,'변경 후':r.after_json,'사유':r.reason}));return table(rows,null,2000)}
$('analysis_mode').onchange=()=>render();
$('stack_level').onchange=()=>{$('defect_mode').value=$('stack_level').value;if($('stack_level').value==='group')hs.names={};fillDefects();renderHierarchy();};
function exploreSvg(data,lo=0,max=null){
 const W=Math.max(1000,data.months.length*65),H=350,L=65,R=25,T=30,B=55,w=W-L-R,h=H-T-B;
 const vals=data.traces.flatMap(t=>t.values).filter(v=>v!==null);
 const hi=max===null?Math.max(1,...vals)*1.15:max;
 if(!Number.isFinite(hi)||hi<=lo)return '<p class="error">최대값은 최소값보다 커야 합니다.</p>';
 if(!vals.length)return '<p class="empty">선택 조건의 자료가 없습니다.</p>';
 const x=i=>L+w*(i+.5)/Math.max(1,data.months.length),y=v=>T+h-(v-lo)/(hi-lo)*h;
 let svg=`<svg viewBox="0 0 ${W} ${H}" style="width:${W}px;max-width:none" role="img" aria-label="월별 지표 비교"><defs><clipPath id="exploreClip"><rect x="${L}" y="${T}" width="${w}" height="${h}"/></clipPath></defs>`;
 for(let j=0;j<=5;j++){const v=lo+(hi-lo)*j/5;svg+=`<line x1="${L}" x2="${W-R}" y1="${y(v)}" y2="${y(v)}" stroke="#e3eaf3"/><text x="${L-8}" y="${y(v)+4}" text-anchor="end" font-size="12" fill="#526780">${fmt(v,data.unit==='%'?1:0)}${data.unit}</text>`;}
 svg+='<g clip-path="url(#exploreClip)">';
 data.traces.forEach((t,j)=>{t.values.forEach((v,i)=>{if(v===null)return;const c=colors[j%colors.length];if(i&&t.values[i-1]!==null)svg+=`<line x1="${x(i-1)}" y1="${y(t.values[i-1])}" x2="${x(i)}" y2="${y(v)}" stroke="${c}" stroke-width="3" ${j>=colors.length?'stroke-dasharray="7 4"':''}/>`;svg+=`<circle cx="${x(i)}" cy="${y(v)}" r="4" fill="${c}" stroke="white"><title>${esc(t.name)} · ${data.months[i]} · ${fmt(v,2)}${data.unit}</title></circle>`;});});
 svg+='</g>';data.months.forEach((m,i)=>svg+=`<text x="${x(i)}" y="${H-22}" text-anchor="middle" font-size="11" fill="#526780">${esc(data.labels?.[i]||('M'+m.slice(5)))}</text><text x="${x(i)}" y="${H-7}" text-anchor="middle" font-size="10" fill="#718298">${esc(m.slice(0,4))}년</text>`);
 return svg+'</svg>';
}

function productMatches(r){return matchesProduct(r,false);}
function matchesProduct(r,ignoreCodes=false){
 return (!hs.groups.size||hs.groups.has(r.product_group))&&(!hs.levels.size||hs.levels.has(r.difficulty))&&(ignoreCodes||!hs.codes.size||hs.codes.has(r.code))&&(!hs.details[r.product_group]?.size||hs.details[r.product_group].has(r.detail));
}
function defectMatches(r){return !hs.defects.size||(hs.defects.has(r.defect_group)&&(!hs.names[r.defect_group]?.size||hs.names[r.defect_group].has(r.name)));}
function targetMatches(r){
 if(!hs.groups.size&&!hs.levels.size&&!hs.codes.size&&!Object.values(hs.details).some(s=>s.size))return true;
 const groups=new Set(meta.products.filter(r=>productMatches(r)).map(p=>p.product_group));
 return groups.has(r.product_group);
}
function checks(id,items,selected,onChange){
 const box=$(id);box.innerHTML='';
 if(!items.length){box.innerHTML='<small>대분류를 먼저 체크하세요.</small>';return;}
 for(const item of items){const label=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.checked=selected.has(item.value);input.onchange=()=>{input.checked?selected.add(item.value):selected.delete(item.value);onChange();};label.append(input,document.createTextNode(item.label));box.append(label);}
}
function renderHierarchy(){
 if(!meta)return;hs.scopes??=new Set();hs.categories??=new Set();checks('hScopes',['양산','개발','NP','EP'].map(x=>({value:x,label:x==='개발'?'개발(NP+EP)':x})),hs.scopes,renderHierarchy);checks('hCategories',['외관','치수','기타','미등록'].map(x=>({value:x,label:x})),hs.categories,renderHierarchy);
 for(const id of ['groups','levels','codes'])$(id).closest('label').hidden=true;$('defects').hidden=true;
 checks('hGroups',meta.groups.map(x=>({value:x,label:x})),hs.groups,()=>{for(const g of Object.keys(hs.details))if(!hs.groups.has(g))delete hs.details[g];renderHierarchy();});
 checks('hLevels',meta.levels.map(x=>({value:x,label:x})),hs.levels,renderHierarchy);
 $('hDetails').innerHTML='';
 if(!hs.groups.size)$('hDetails').innerHTML='<small>제품군을 먼저 체크하세요.</small>';
 for(const g of hs.groups){const box=document.createElement('div');box.id='hd'+[...hs.groups].indexOf(g);box.className='checklist';$('hDetails').append(box);hs.details[g]??=new Set();const details=[...new Set(meta.products.filter(r=>r.product_group===g).map(r=>r.detail))].sort();checks(box.id,details.map(d=>({value:d,label:g+' / '+d})),hs.details[g],renderHierarchy);}
 const groups=[...new Set(meta.defects.map(r=>r.defect_group))].sort();
 checks('hDefects',groups.map(x=>({value:x,label:x})),hs.defects,()=>{for(const g of Object.keys(hs.names))if(!hs.defects.has(g))delete hs.names[g];renderHierarchy();});
 $('hDefectNames').innerHTML='';if(!hs.defects.size)$('hDefectNames').innerHTML='<small>부적합유형을 먼저 체크하세요.</small>';
 for(const g of hs.defects){const box=document.createElement('div');box.id='hn'+[...hs.defects].indexOf(g);box.className='checklist';$('hDefectNames').append(box);hs.names[g]??=new Set();checks(box.id,meta.defects.filter(r=>r.defect_group===g).map(r=>({value:r.name,label:g+' / '+r.name})),hs.names[g],()=>{if(['layer_analysis','analysis'].includes(page)){$('stack_mode').value='selected';$('stack_level').value='raw';$('defect_mode').value='raw';fillDefects();}renderHierarchy();});}
 renderCodeChecks();
}
function renderCodeChecks(){
 if(!meta)return;const search=$('hCodeSearch').value.toLowerCase();
 const list=meta.products.filter(r=>hs.codes.has(r.code)||(matchesProduct(r,true)&&(r.code+' '+r.name).toLowerCase().includes(search)));
 const shown=[...list.filter(r=>hs.codes.has(r.code)),...list.filter(r=>!hs.codes.has(r.code)).slice(0,100)];
 checks('hCodes',shown.map(r=>({value:r.code,label:r.code})),hs.codes,renderCodeChecks);
 if(list.length>shown.length){const note=document.createElement('small');note.textContent='검색으로 제품코드를 좁혀주세요. 미선택 시 전체입니다.';$('hCodes').append(note);}
}
$('hCodeSearch').oninput=renderCodeChecks;
const pageStates={};
const stateFields=['start','end','grain','scope','defect_mode','stack_level','stack_mode','detail_period','years','quarters','months','weeks','analysis_mode','dimension','metric','top_n','compare_start','compare_end','hCodeSearch','worst_mode','worst_month','worst_year','worst_week','worst_start','worst_end'];
function switchPage(next){
 pageStates[page]={hs:structuredClone(hs),fields:Object.fromEntries(stateFields.map(k=>[k,$(k).value])),compareEnabled:$('compare_enabled').checked,items:values('stack_items'),ready:layerReady};
 page=next;const saved=pageStates[page];
 if(saved){$('compare_enabled').checked=!!saved.compareEnabled;hs=structuredClone(saved.hs);for(const [k,v] of Object.entries(saved.fields))$(k).value=v;fillDefects();for(const o of $('stack_items').options)o.selected=saved.items.includes(o.value);renderStackChecks();layerReady=saved.ready;renderHierarchy();}
 else {defaults();$('analysis_mode').value='mix';}
 syncExtraControls();render().catch(e=>toast(e.message));
}
function prettyPeriod(s){return String(s??'').replace(/Y(\d{2}) M(\d{2})/g,'20$1년 $2월').replace(/Y(\d{2}) Q(\d)/g,'20$1년 $2분기').replace(/Y(\d{2}) WW(\d{2})/g,'20$1년 $2주').replace(/Y(\d{2})( YTD)?/g,(_,y,ytd)=>'20'+y+'년'+(ytd?' 누적':'')).replace(/^(\d{4})-(\d{2})$/,'$1년 $2월');}
function highlight(s){s=String(s??'').replace(/([+-]?\d+(?:\.\d+)?)(%p|%)/g,(_,v,u)=>(Number(v)>0&&v.startsWith('+')?'+':'')+fmt(Number(v),u==='%p'?2:1)+u);return esc(s).replace(/([+-]?\d[\d,.]*(?:%p|%|개))/g,'<strong class="important">$1</strong>');}
function sortRows(rows,key,asc=true){return [...rows].sort((a,b)=>{if(a[key]==null)return b[key]==null?0:1;if(b[key]==null)return -1;return (typeof a[key]==='number'&&typeof b[key]==='number'?a[key]-b[key]:String(a[key]).localeCompare(String(b[key]),'ko',{numeric:true}))*(asc?1:-1)});}
function sortable(host,rows,name,onDownload=null,actionLabel='Click'){
 const cols=rows.length?Object.keys(rows[0]):[];let key=cols.find(k=>k.startsWith('지표 영향'))||(cols.includes('전체율 기여(%p)')?'전체율 기여(%p)':cols.includes('전체율 기여변화(%p)')?'전체율 기여변화(%p)':null),asc=!key;
 host.innerHTML='<div class="tools"><input class="sortsearch" placeholder="결과 내 검색"><button class="sortexport">전체 CSV</button><small>열 제목 클릭: 오름차순 / 내림차순 · CSV는 전체 표시 대상</small></div><div class="sortbody"></div>';
 const draw=()=>{const term=host.querySelector('input').value.toLowerCase();let data=rows.filter(r=>JSON.stringify(r).toLowerCase().includes(term));if(key)data=sortRows(data,key,asc);
 const formatted=data.map(r=>Object.fromEntries(Object.entries(r).map(([k,v])=>[k,k.endsWith('월')?prettyPeriod(v):v])));host.querySelector('.sortbody').innerHTML=table(formatted,null,500);
 host.querySelectorAll('th').forEach((th,i)=>{const button=document.createElement('button');button.textContent=cols[i]+(key===cols[i]?(asc?' ▲':' ▼'):' ↕');button.onclick=()=>{asc=key===cols[i]?!asc:true;key=cols[i];draw();};th.textContent='';th.append(button);});if(onDownload&&data.length){const th=document.createElement('th');th.textContent='세부내용';host.querySelector('thead tr').append(th);host.querySelectorAll('tbody tr').forEach((tr,i)=>{const td=document.createElement('td'),button=document.createElement('button');button.textContent=actionLabel;button.title=[data[i]['제품코드'],data[i]['부적합']].filter(Boolean).join(' / ')+' 세부내용';button.onclick=()=>onDownload(data[i]);td.append(button);tr.append(td);});}};
 host.querySelector('input').oninput=draw;host.querySelector('button').onclick=()=>csv(rows,name+'.csv');draw();if(cols.includes('전체율 기여변화(%p)'))host.insertAdjacentHTML('beforeend',metricDefinitions());
}
async function renderReport(kind,q,generation=renderGeneration){const r=await api(kind,q);if(generation===renderGeneration)renderLayerResult(r,q);}
function renderLayerResult(r,q){const content=$('content');content.innerHTML=appliedSummary(q)+'<div id="charts" class="chartgrid"></div>';r.charts.forEach(chart=>$('charts').append(chartCard(chart)));if(r.charts.length>1)content.append(familyOverview(r.charts));if(!r.charts.length)$('charts').innerHTML='<section class="card empty">선택 조건의 데이터가 없습니다.</section>';}
async function renderExcelAdmin(kind){
 const content=$('content');const isTarget=kind==='targets';meta=await api('meta');renderCustomers();
 content.innerHTML=`<section class="card"><h2>${isTarget?'목표':'기준정보'} 엑셀 업로드</h2><p class="guide">양식을 내려받아 편집한 후 업로드하세요. ${isTarget?'목표 시트 또는 첨부와 같은 가로형 목표표를 인식합니다. 가로형은 Y26 / Y26 Q1 / M01 기간, 양산 Si / Si EP 구분을 사용하며 소수점 1자리로 반영합니다.':'제품기준정보·부적합기준정보·분류전환이력 시트를 반영합니다. 현재 구분 표시열은 참고용이며 집계 구분은 원본 생산실적·폐기현황에서 수정하세요. 분류전환이력은 참고 기록입니다.'} 같은 키는 업데이트하고 신규 키는 추가합니다. 파일에 없는 기존 행은 유지합니다. 수정자·시각·변경 전후 값·사유를 기록합니다.</p><button id="templateDownload" class="primary">엑셀 양식 다운로드</button><p class="guide">다운로드에는 현재 등록값이 모두 포함됩니다. 기준정보와 목표는 별도 파일입니다. 목표는 1.2 입력 = 1.2%이며 빈 값은 미입력입니다.</p><div class="tools"><label>엑셀 (.xlsx, 10MB 이하)<input type="file" id="excelFile" accept=".xlsx"></label><button id="excelPreview">검증 및 변경 미리보기</button><label>수정 사유<input id="excelReason"></label><button id="excelCommit" class="primary" disabled>변경 반영</button></div><div id="excelResults"></div></section><section class="card"><h2>현재 등록값</h2><div id="registered"></div></section><section class="card"><details><summary>수정 이력</summary><div id="excelAudit"></div></details></section>`;
 const allowed=!!me.permissions?.[isTarget?'targets':'master'];
 if(!isTarget)renderMasterEditor(content,allowed);
 const registered=isTarget?meta.targets.map(r=>({'기간':r.period,'구분':r.scope,'제품군':r.product_group,'Class':r.difficulty||'전체','목표(%)':r.value})):meta.products.filter(customerMatches).map(r=>({'고객사 코드':r.customer_prefix,'고객사':r.customer,'제품코드':r.code,'제품명':r.name,'제품군':r.product_group,'상세형상':r.detail,'Class':r.difficulty,'양산/개발':r.current_segment==='양산'?'양산':r.current_segment==='NP'||r.current_segment==='EP'?'개발':'원본 혼합/미등록','현재 상세구분':r.current_segment,'최근 실적일':r.last_fact_date,'원본 전체 구분':r.source_segments,'분류 적용일':r.segment_effective_date,'기준 자료일':r.segment_asof}));sortable($('registered'),registered,kind);
 if(!isTarget){const d=document.createElement('section');d.className='card';d.innerHTML='<h2>현재 부적합 기준정보</h2><div></div>';content.append(d);sortable(d.querySelector('div'),meta.defects.map(r=>({'부적합명':r.name,'부적합유형':r.defect_group,'분류':r.category})),'defects');}
 $('templateDownload').textContent='현재 등록값 엑셀 다운로드';
 $('templateDownload').onclick=async()=>{try{const r=await fetch('/api/config-download',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind,year:Number($('targetYear')?.value||meta.end.slice(0,4))})});if(!r.ok)throw Error((await r.json()).error);download(await r.blob(),isTarget?'목표관리.xlsx':'기준정보.xlsx');}catch(e){toast(e.message);}};
 if(isTarget){renderTargetGrid(content,allowed);const b=document.createElement('button');b.textContent='가로형 목표표 다운로드 (선택 연도)';$('templateDownload').after(b);b.onclick=async()=>{try{const r=await fetch('/api/config-download',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'targets',format:'wide',year:Number($('targetYear').value)})});if(!r.ok)throw Error((await r.json()).error);download(await r.blob(),'목표등록_가로형.xlsx');}catch(e){toast(e.message);}};}

 else{const source=document.createElement('section');source.className='card';source.innerHTML='<h2>생산·폐기 원본 현황</h2><p class="guide">원본 실적은 GitHub input 폴더에서 교체합니다. 기준정보·목표 엑셀과 별도로 관리됩니다.</p><div></div>';content.append(source);sortable(source.querySelector('div'),meta.sources,'sources');}

 if(!allowed){content.querySelector('.tools').hidden=true;content.querySelector('.guide').textContent='조회 전용 계정입니다. 수정 권한은 관리자에게 요청하세요.';}
 let upload=null,plan=null;
 $('excelFile').onchange=()=>{upload=null;plan=null;$('excelCommit').disabled=true;$('excelResults').innerHTML='';};
 $('excelPreview').onclick=async()=>{try{const file=$('excelFile').files[0];if(!file||!file.name.toLowerCase().endsWith('.xlsx'))throw Error('.xlsx 파일을 선택하세요.');if(file.size>10000000)throw Error('10MB 이하 파일을 선택하세요.');const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file)});upload={kind,file:data};plan=await api('excel-preview',upload);$('excelResults').innerHTML=`<p>읽은 행 ${plan.count}개 · 변경 ${plan.changes.length}개 · 오류 ${plan.errors.length}개</p>${plan.errors.map(e=>`<p class="important">${esc(e)}</p>`).join('')}<div id="changeTable"></div>`;sortable($('changeTable'),plan.changes.map(c=>({'시트':c.sheet,'행':c.row,'키':c.key,'변경 전':JSON.stringify(c.before),'변경 후':JSON.stringify(c.after)})),'changes');$('excelCommit').disabled=!!plan.errors.length||!plan.changes.length;}catch(e){toast(e.message);}};
 $('excelCommit').onclick=async()=>{try{const r=await api('excel-commit',{...upload,snapshot:plan.snapshot,file_hash:plan.file_hash,reason:$('excelReason').value});toast(r.updated+'개 변경 및 이력 GitHub 저장 완료');renderExcelAdmin(kind);}catch(e){toast(e.message);}};
 content.querySelector('details').ontoggle=async e=>{if(e.target.open){auditRows=await api('audit');$('excelAudit').innerHTML=auditTable(isTarget?'targets':null);}};
}


function worstQuery(){
 const mode=$('worst_mode').value;let a='',b='';
 if(mode==='month'){a=$('worst_month').value+'-01';const [y,m]=$('worst_month').value.split('-').map(Number);if(!y||!m)throw Error('WORST 기준 월을 선택하세요.');b=new Date(Date.UTC(y,m,0)).toISOString().slice(0,10);}
 if(mode==='week'){const r=excelWeekRange(Number($('worst_year').value),Number($('worst_week').value));a=r[0];b=r[1];}
 if(mode==='year'){const y=Number($('worst_year').value);if(y<2000||y>2100)throw Error('WORST 기준 연도를 확인하세요.');a=y+'-01-01';b=y+'-12-31';}
 if(mode==='range'){a=$('worst_start').value;b=$('worst_end').value;if(!a||!b||a>b)throw Error('WORST 기준 기간을 확인하세요.');}
 return ['stratified','layer_analysis','analysis'].includes(page)&&a?{worst_start:a,worst_end:b}:{};
}
function syncExtraControls(){const m=$('worst_mode').value;for(const [id,show] of [['worstMonthLabel',m==='month'],['worstYearLabel',m==='year'||m==='week'],['worstWeekLabel',m==='week'],['worstStartLabel',m==='range'],['worstEndLabel',m==='range']])$(id).hidden=!show;for(const id of ['compare_start','compare_end'])$(id).disabled=!$('compare_enabled').checked;}
function metricDefinitions(){return '<p class="metricdefs">비교 발생률 = 비교구간 해당 제품·부적합 폐기수 ÷ 해당 제품 투입수 × 100. 조회 발생률 = 같은 식을 조회구간에 적용.<br>전체율 기여변화(%p) = (조회구간 해당 항목 폐기수 ÷ 조회구간 선택 제품 전체 투입수 − 비교구간 해당 항목 폐기수 ÷ 비교구간 선택 제품 전체 투입수) × 100.<br>투입수 = 생산실적 + 전체 폐기수. 양수는 전체율 상승 기여, 음수는 하락 기여입니다. 부적합 필터는 분모를 줄이지 않습니다.</p>';}
function appliedSummary(q){const labels=[['고객사',q.customers_all?'전체':q.customer_filter_active&&!q.customers?.length?'선택 없음':q.customers?.join(', ')||'전체'],['조회기간',q.start+' ~ '+q.end+(page==='layer_analysis'?' · 선택한 주기·개수 표시':'')],['구분',q.scopes?.join(', ')||q.scope],['폐기 구분',q.scrap_categories?.join(', ')||'전체'],['제품군',q.groups.join(', ')||'전체'],['상세형상',Object.entries(q.detail_filters).map(([k,v])=>k+': '+(v.join(', ')||'전체')).join(' / ')||'전체'],['Class',q.levels.join(', ')||'전체'],['제품코드',q.codes.join(', ')||'전체'],['부적합',Object.entries(q.defect_filters).map(([k,v])=>k+': '+(v.join(', ')||'전체')).join(' / ')||'전체'],['그래프',page==='analysis'?'제품 투입비율 · 상위 8개 + 이 외':q.stack_mode==='selected'?'선택 항목 + 이 외':'WORST 5 + 이 외'],['관심 항목',q.stack_items?.join(', ')||'대분류·중분류 체크 또는 WORST 자동 선정'],['표시 수준',q.defect_mode==='raw'?'개별 폐기항목':'그룹핑 유형'],['WORST 기준',q.worst_start?q.worst_start+' ~ '+q.worst_end:'마지막 조회월']];return '<section class="card applied"><h3>실제 적용된 조회 조건</h3><div class="appliedchips">'+labels.map(([k,v])=>'<span><b>'+esc(k)+'</b> '+esc(v)+'</span>').join('')+'</div><small>조건을 바꾼 뒤 조회 적용을 누르면 결과가 갱신됩니다.</small></section>';}
$('applyAll').onclick=()=>$('query').click();$('worst_mode').onchange=syncExtraControls;$('compare_enabled').onchange=syncExtraControls;
for(const id of ['hierarchy','filters','stackcontrols','worstcontrols'])$(id).addEventListener('change',e=>{
 if(['start','end','grain','years','quarters','months','weeks'].includes(e.target.id)&&page==='layer_analysis'){if($('start').value&&$('end').value&&$('start').value<=$('end').value){$('query').click();return;}}
 if(['dashboard','stratified'].includes(page)){delete appliedQueries[page];render().catch(e=>toast(e.message));}
 else $('draftNotice').textContent='조건 변경됨 · 조회 적용 필요';
});

function stratifiedScopes(tab){return tab==='production'?['양산']:tab==='development'?['개발','NP','EP']:['전체'];}
function renderStratifiedTabs(data){const content=$('content'),scopes=stratifiedScopes(stratifiedTab);content.innerHTML='<div class="dashboardtabs" role="tablist" aria-label="층별 대시보드 구분">'+[['all','전체'],['production','양산'],['development','개발']].map(([key,label])=>`<button role="tab" aria-selected="${stratifiedTab===key}" data-stratified-tab="${key}" class="${stratifiedTab===key?'active':''}">${label}</button>`).join('')+'</div><div id="stratifiedPanel" role="tabpanel"></div>';
 const panel=$('stratifiedPanel');const charts=data.charts.filter(c=>scopes.includes(c.scope));if(!charts.length)panel.innerHTML='<div class="card empty">조회기간의 자료가 없습니다.</div>';charts.forEach(c=>panel.append(chartCard(c)));panel.append(familyOverview(charts));
 content.querySelectorAll('[data-stratified-tab]').forEach(b=>b.onclick=()=>{stratifiedTab=b.dataset.stratifiedTab;chartIndex=0;renderStratifiedTabs(data);});
}
function dashboardIndices(tab){return tab==='production'?[1]:tab==='development'?[2,3,4]:[0];}
function renderDashboardTabs(data){const content=$('content');content.innerHTML='<div class="dashboardtabs" role="tablist" aria-label="대시보드 구분">'+[['all','전체'],['production','양산'],['development','개발(NP·EP)']].map(([key,label])=>`<button role="tab" aria-selected="${dashboardTab===key}" data-dashboard-tab="${key}" class="${dashboardTab===key?'active':''}">${label}</button>`).join('')+'</div><div id="dashboardPanel" role="tabpanel"></div>';
 const panel=$('dashboardPanel');for(const index of dashboardIndices(dashboardTab)){const m=data.metrics[index];const box=document.createElement('section');box.className='recent-kpis';box.innerHTML=m.recent.map(r=>'<div class="kpi"><div class="label">Si '+esc(m.scope)+' · '+esc(r.title)+'</div><div class="value">'+fmt(r.rate,1)+'<span style="font-size:16px">%</span></div><small>'+esc(r.start)+' ~ '+esc(r.end)+'<br>생산 '+fmt(r.production)+' / 폐기 '+fmt(r.selected_scrap)+'</small><div class="goal-gap">'+(r.target==null?'동일 조건 목표 미등록':'목표 '+fmt(r.target,1)+'% · GAP <b class="'+(r.gap>0?'delta-up':r.gap<0?'delta-down':'')+'">'+(r.gap>0?'+':'')+fmt(r.gap,2)+'%p</b>')+'</div></div>').join('');panel.append(box);const note=document.createElement('p');note.className='guide';note.textContent='조회 종료일과 최신 자료일 중 빠른 날짜 기준으로, 해당 연·분기·월 시작일부터 집계합니다. 조회 시작일과 무관하며 미완료 기간은 해당 날짜까지의 누적입니다.';panel.append(note);panel.append(chartCard(data.charts[index]));}

 content.querySelectorAll('[data-dashboard-tab]').forEach(b=>b.onclick=()=>{dashboardTab=b.dataset.dashboardTab;chartIndex=0;renderDashboardTabs(data);});
}
function fitDateCounts(){const a=new Date($('start').value+'T00:00:00Z'),b=new Date($('end').value+'T00:00:00Z');if(!Number.isFinite(+a)||!Number.isFinite(+b)||a>b)return;$('years').value=b.getUTCFullYear()-a.getUTCFullYear()+1;$('months').value=(b.getUTCFullYear()-a.getUTCFullYear())*12+b.getUTCMonth()-a.getUTCMonth()+1;$('quarters').value=(b.getUTCFullYear()-a.getUTCFullYear())*4+Math.floor(b.getUTCMonth()/3)-Math.floor(a.getUTCMonth()/3)+1;$('weeks').value=Math.min(60,Math.ceil((b-a)/86400000/7)+1);}
function inheritDashboard(){const saved=pageStates.stratified?.fields;for(const k of ['start','end','grain','years','quarters','months','weeks','worst_mode','worst_month','worst_year','worst_week','worst_start','worst_end'])if(saved?.[k]!==undefined)$(k).value=saved[k];if(!saved){$('start').value=meta.start;$('end').value=meta.end;$('grain').value='mixed';$('years').value=3;$('quarters').value=3;$('months').value=3;$('weeks').value=4;}$('compare_enabled').checked=false;layerReady=true;delete appliedQueries.analysis;}
$('inheritDashboard').onclick=()=>{inheritDashboard();$('query').click();};
async function renderImpact(q,generation){const r=await api('impact',q);if(generation!==renderGeneration)return;const content=$('content');content.innerHTML=appliedSummary(q)+'<section class="card"><h2>지표 영향 분석 · '+esc(r.range)+'</h2><p>전체율 기여 = 제품 투입비율 × 제품 폐기율 ÷ 100. 제품별 기여 합계는 해당 구분의 전체 폐기율입니다. 양산·개발·NP·EP는 각각 별도 모집단이며 개발은 NP+EP이므로 구분 간 재합산하지 않습니다.</p><p>최근 월과 최근 3개월 흐름을 나눠 분석합니다. 투입 구성 변화와 같은 제품의 발생률 변화를 구분합니다. 수치 분해이며 공정 원인을 확정하지 않습니다.</p></section>';
 for(const panel of r.panels){const block=document.createElement('section');block.className='card impactpanel';block.innerHTML='<h2>'+esc(panel.scope)+' · 총 폐기율 '+fmt(panel.total.rate,1)+'%</h2>'+panel.notes.map(n=>'<p class="important">'+esc(n)+'</p>').join('');content.append(block);panel.chart.title+=' · '+(q.groups.join(', ')||'전체 제품군')+' · '+q.start+' ~ '+q.end;block.append(chartCard(panel.chart));block.append(diagnosticCard(panel.diagnostic));

 }
}

(async()=>{try{me=await api('me');await enter();identity()}catch(e){$('app').hidden=false;$('content').textContent='연결 오류: '+e.message;}})();

function renderTargetGrid(content,allowed){
 const block=document.createElement('section');block.className='card';block.innerHTML='<h2>목표 입력 · 단위 %</h2><div class="tools"><label>연도<input id="targetYear" type="number" min="2000" max="2099" value="'+meta.end.slice(0,4)+'"></label><label>구분<select id="targetScope"><option>전체</option><option>양산</option><option>개발</option><option value="NP">개발(NP)</option><option value="EP">개발(EP)</option></select></label><label>Class<select id="targetClass"><option>전체</option><option>T1</option><option>T2</option><option>T3</option><option>T4</option><option>DISK</option><option>Parts</option><option>Ring</option><option>Wafer</option></select></label><label>주기<select id="targetGrain"><option value="year">연도</option><option value="quarter">분기</option><option value="month">월</option></select></label></div><p class="guide">1.2 입력 = 1.2%. 빈 칸은 목표 없음, 0은 0% 목표입니다. 변경 후 저장하세요. 다운로드에는 모든 기존 목표와 선택 연도의 입력용 빈 행이 포함됩니다.</p><div id="targetCells" style="overflow-x:auto"></div><label>수정 사유<input id="targetReason"></label><button id="targetSave" class="primary">목표 저장</button>';
 content.insertBefore(block,content.firstChild);let edits=[];
 function draw(){const y=Number($('targetYear').value),s=$('targetScope').value,g=$('targetGrain').value,difficulty=$('targetClass').value;const ps=g==='year'?[String(y)]:Array.from({length:g==='quarter'?4:12},(_,i)=>y+'-'+(g==='quarter'?'Q'+(i+1):String(i+1).padStart(2,'0')));edits=[];$('targetCells').innerHTML='<table><thead><tr><th>제품군</th>'+ps.map(p=>'<th>'+p+'</th>').join('')+'</tr></thead><tbody>'+['전체','CEL','대구경','FRTC','일반 RING','기타'].map(group=>'<tr><th>'+group+'</th>'+ps.map(period=>{const old=meta.targets.find(r=>r.period===period&&r.scope===s&&r.product_group===group&&(r.difficulty||'전체')===difficulty);const i=edits.push({period,scope:s,product_group:group,difficulty,version:old?.version||0,old:old?.value})-1;return '<td><input aria-label="'+group+' '+period+' 목표 퍼센트" style="width:85px" type="number" min="0" max="100" step="any" data-target="'+i+'" value="'+(old?.value??'')+'" '+(allowed?'':'disabled')+'></td>';}).join('')+'</tr>').join('')+'</tbody></table>';}
 for(const id of ['targetYear','targetScope','targetGrain','targetClass'])$(id).onchange=draw;draw();$('targetSave').disabled=!allowed;$('targetReason').disabled=!allowed;
 $('targetSave').onclick=async()=>{try{const rows=[];for(const el of block.querySelectorAll('[data-target]')){const r=edits[Number(el.dataset.target)],v=el.value.trim();if(!el.checkValidity())throw Error('목표는 0~100 사이 숫자입니다.');if(v===''&&r.old===undefined)continue;if(v!==''&&Number(v)===r.old)continue;const {old,...row}=r;rows.push({...row,value:v===''?0:Number(v),delete:v===''});}if(!rows.length)throw Error('변경한 값이 없습니다.');const r=await api('targets-save',{rows,reason:$('targetReason').value});toast(r.updated+'개 목표 저장 완료');await renderExcelAdmin('targets');}catch(e){toast(e.message);}};
}

function excelWeekRange(year,week){
 if(!Number.isInteger(year)||year<2000||year>2100||!Number.isInteger(week)||week<1)throw Error('WORST 연도·주차를 확인하세요.');
 const first=Date.UTC(year,0,1),last=Date.UTC(year,11,31),day=new Date(first).getUTCDay();const max=Math.floor(((last-first)/86400000+day)/7)+1;
 if(week>max)throw Error(year+'년은 WW'+max+'까지 있습니다.');const sunday=first+(7*(week-1)-day)*86400000;
 return [Math.max(first,sunday),Math.min(last,sunday+6*86400000)].map(t=>new Date(t).toISOString().slice(0,10));
}
function analysisSummary(rows,preferred){
 let rs=rows||[];if(!rs.length)return '<p class="analysis-summary"><b>요약</b> 선택 조건에 비교할 자료가 없습니다.</p>';
 const month=rs.filter(r=>r['월']).map(r=>r['월']).sort().at(-1);if(month)rs=rs.filter(r=>r['월']===month);
 const fields=Object.keys(rs[0]);const key=preferred||fields.filter(k=>k.includes('기여변화')).at(-1)||fields.filter(k=>k.includes('증감')||k.includes('변화')).at(-1)||fields.find(k=>k.includes('기여('));
 if(!key)return '<p class="analysis-summary"><b>요약</b> '+rs.length+'개 항목을 표시했습니다. 수치 비교이며 공정 원인을 확정하지 않습니다.</p>';
 const ranked=rs.filter(r=>typeof r[key]==='number'&&Number.isFinite(r[key])).sort((a,b)=>Math.abs(b[key])-Math.abs(a[key]));
 if(!ranked.length)return '<p class="analysis-summary"><b>요약</b> 비교기간의 투입 자료가 없어 증감을 산출할 수 없습니다.</p>';
 const r=ranked[0],v=r[key],label=r['항목']||[r['제품군'],r['제품코드'],r['부적합']].filter(Boolean).join(' / ')||'전체';
 return '<p class="analysis-summary"><b>요약</b> '+(month?esc(month)+' · ':'')+esc(label)+'의 '+esc(key)+' <strong class="'+(v>0?'delta-up':v<0?'delta-down':'')+'">'+(v>0?'+':'')+fmt(v,key.includes('%')?2:0)+'</strong>'+(v===0?' · 변화 없음.':' · 표시 항목 중 절댓값이 가장 큽니다.')+'</p>';
}

function impactBars(rows,key,label,neutral=false,sharedMax=null){
 const valid=rows.filter(r=>Number.isFinite(r[key]));if(!valid.length)return '<p class="empty">비교할 투입 자료가 없습니다.</p>';
 const max=sharedMax||Math.max(...valid.map(r=>Math.abs(r[key])),.000001);
 return '<div class="impact-bars" role="img" aria-label="'+esc(label)+'">'+valid.map(r=>{const v=r[key],width=48*Math.abs(v)/max;return '<div class="impact-row"><div class="impact-name">'+esc(r['항목']||[r['제품코드'],r['부적합']].filter(Boolean).join(' / '))+'</div><div class="impact-track"><i class="impact-zero"></i><i class="impact-fill '+(neutral?'neutral':v>=0?'rise':'fall')+'" style="left:'+(v>=0?50:50-width)+'%;width:'+width+'%"></i></div><strong class="'+(neutral?'':v>0?'delta-up':v<0?'delta-down':'')+'">'+(v>0?'+':'')+fmt(v,2)+'%p</strong></div>';}).join('')+'</div>';
}
function renderMasterEditor(content,allowed){
 const box=document.createElement('section');box.className='card mastereditor';content.prepend(box);
 box.innerHTML='<h2>기준정보 직접 수정 · 원본 구분 기준</h2><p class="guide">제품군·Class·상세형상은 전 기간에 적용됩니다. 양산/NP/EP는 생산실적·폐기현황의 각 원본 행 구분으로 집계합니다. 같은 코드라도 구분별 분석을 분리합니다. 이전 전환 이력은 참고용이며 집계에 적용하지 않습니다.</p><div class="tools"><label>구분 필터<select id="masterSegmentFilter"><option>전체</option><option>양산</option><option>개발</option><option>NP</option><option>EP</option></select></label><label>제품 선택<select id="masterProductSelect"></select></label></div><label>제품코드 검색<input id="editCode" list="masterCodes" placeholder="제품코드 입력 또는 선택"></label><datalist id="masterCodes">'+meta.products.map(p=>'<option value="'+esc(p.code)+'">'+esc(p.name)+'</option>').join('')+'</datalist><div id="masterEditFields"></div><h3>부적합 기준정보 직접 수정</h3><div id="defectEditFields"></div>';
 const draw=()=>{const p=meta.products.find(p=>p.code===$('editCode').value);const host=$('masterEditFields');if(!p){host.innerHTML='<p class="guide">등록된 제품코드를 선택하세요.</p>';return;}
 const opts=(vs,v)=>vs.map(s=>'<option '+(s===v?'selected':'')+'>'+esc(s)+'</option>').join('');
 host.innerHTML='<p class="analysis-summary">'+esc(p.segment_asof)+' 자료 기준 현재 구분: <b>'+esc(p.current_segment)+'</b> · '+esc(p.segment_effective_date||'원본 LOT 기준')+'</p><div class="editform"><label>제품명<input id="editName" value="'+esc(p.name)+'"></label><label>제품군<select id="editGroup">'+opts(meta.groups,p.product_group)+'</select></label><label>Class<select id="editClass">'+opts(meta.levels,p.difficulty)+'</select></label><label>상세형상<input id="editDetail" value="'+esc(p.detail)+'"></label><label>고객사 (제품코드 첫 글자로 자동 분류)<input id="editCustomer" value="'+esc(p.customer_prefix+' → '+p.customer)+'" readonly></label><label>수정 사유 (선택)<input id="editReason"></label><button id="saveProduct" '+(allowed?'':'disabled')+'>제품 기준정보 저장</button></div><h3>이전 전환 이력 · 참고용</h3><div class="transitionHistory"></div><p class="guide">원본 파일의 양산/NP/EP를 사용합니다. 아래 과거 이력은 집계에 적용하지 않습니다.</p>';
 const history=host.querySelector('.transitionHistory');history.innerHTML=table((p.segment_history||[]).map(r=>({'적용일':r.effective_date,'구분':r.segment,'버전':r.version})));
 const refresh=async()=>{const code=p.code;await renderExcelAdmin('master');$('editCode').value=code;$('editCode').onchange();toast('저장 완료. 변경 이력이 기록됐습니다.');};
 $('saveProduct').onclick=async()=>{const button=$('saveProduct');button.disabled=true;button.textContent='저장 중…';try{await api('save',{entity:'products',code:p.code,version:p.version,name:$('editName').value,product_group:$('editGroup').value,difficulty:$('editClass').value,detail:$('editDetail').value,review:p.review,reason:$('editReason').value.trim()||'제품 기준정보 화면 직접 수정'});await refresh();}catch(e){toast(e.message);button.disabled=false;button.textContent='제품 기준정보 저장';}};
 };$('editCode').onchange=draw;const fillProducts=()=>{const sc=$('masterSegmentFilter').value;const ps=meta.products.filter(p=>customerMatches(p)&&(sc==='전체'||(sc==='개발'?/NP|EP/.test(p.current_segment):p.current_segment.split(' / ').includes(sc))));$('masterProductSelect').innerHTML=ps.map(p=>'<option value="'+esc(p.code)+'">'+esc(p.code+' · '+p.current_segment)+'</option>').join('');$('editCode').value=ps[0]?.code||'';draw();};$('masterSegmentFilter').onchange=fillProducts;$('masterProductSelect').onchange=()=>{$('editCode').value=$('masterProductSelect').value;draw();};fillProducts();
 const def=$('defectEditFields');def.innerHTML='<div class="editform"><label>개별 부적합<select id="editDefect">'+meta.defects.map(r=>'<option>'+esc(r.name)+'</option>').join('')+'</select></label><label>그룹명<input id="editDefectGroup"></label><label>분류<input id="editDefectCategory"></label><label>수정 사유<input id="editDefectReason"></label><button id="saveDefect" '+(allowed?'':'disabled')+'>부적합 기준정보 저장</button></div>';
 const fill=()=>{const d=meta.defects.find(r=>r.name===$('editDefect').value);$('editDefectGroup').value=d?.defect_group||'';$('editDefectCategory').value=d?.category||'';};$('editDefect').onchange=fill;fill();$('saveDefect').onclick=async()=>{try{const d=meta.defects.find(r=>r.name===$('editDefect').value);await api('save',{entity:'defects',name:d.name,version:d.version,defect_group:$('editDefectGroup').value,category:$('editDefectCategory').value,reason:$('editDefectReason').value});meta=await api('meta');fill();toast('저장 완료. 수정 이력이 기록됐습니다.');}catch(e){toast(e.message);}};
}

function renderDuplicateAlert(){
 const host=$('duplicateAlert');if(!host)return;
 const rows=meta.duplicate_lots||[],lots=new Set(rows.map(r=>r.LOT));host.hidden=!rows.length;
 if(!rows.length){host.innerHTML='';return;}
 host.innerHTML='<h3>폐기 LOT 중복 확인 필요 · '+lots.size+'개 LOT / '+rows.length+'행</h3><p>원본에서 중복 여부를 확인하고 불필요한 중복 행을 제거한 뒤 다시 업로드하세요. 현재는 중복 의심 행도 집계에 포함됩니다. 같은 LOT의 서로 다른 Serial/개별 제품인지 확인 후 정리하세요.</p><details><summary>중복 위치 확인 · 목록 다운로드</summary><div class="duplicate-table"></div></details>';
 sortable(host.querySelector('.duplicate-table'),rows,'폐기LOT_중복확인');
}

function customerValues(){return Array.from($('customerChecks').querySelectorAll('input:checked')).map(e=>e.value);}
function renderCustomers(reset=false){
 const initialized=$('customerChecks').dataset.ready==='true';const old=new Set(customerValues());
 $('customerChecks').innerHTML=(meta.customers||[]).map(name=>{const prefix=Object.keys(meta.customer_mapping||{}).find(k=>meta.customer_mapping[k]===name);return '<label class="customer-check"><input type="checkbox" value="'+esc(name)+'" '+(reset||!initialized||old.has(name)?'checked':'')+'>'+esc(name+(prefix?' ('+prefix+')':''))+'</label>';}).join('');
 $('customerChecks').dataset.ready='true';syncCustomerAll();
}
function syncCustomerAll(){const n=customerValues().length,total=$('customerChecks').querySelectorAll('input').length;$('customerAll').checked=total>0&&n===total;$('customerAll').indeterminate=n>0&&n<total;const picked=customerValues();$('customerSummary').textContent=n===total&&total?'전체 고객사':!n?'선택 없음':n===1?picked[0]:picked[0]+' 외 '+(n-1)+'개';$('customerToggle').title=picked.join(', ')||'선택 없음';}
function customerMatches(p){return (p.customers||['미등록']).some(c=>customerValues().includes(c));}
$('customerFilter').onchange=e=>{
 e.stopPropagation();if(e.target.id==='customerAll')$('customerChecks').querySelectorAll('input').forEach(c=>c.checked=e.target.checked);
 syncCustomerAll();for(const k of Object.keys(appliedQueries))delete appliedQueries[k];render().catch(e=>toast(e.message));
};

function closeCustomerPanel(focus=false){$('customerPanel').hidden=true;$('customerToggle').setAttribute('aria-expanded','false');if(focus)$('customerToggle').focus();}
$('customerToggle').onclick=()=>{const open=$('customerPanel').hidden;$('customerPanel').hidden=!open;$('customerToggle').setAttribute('aria-expanded',String(open));};
$('customerDone').onclick=()=>closeCustomerPanel(true);
document.addEventListener('click',e=>{if(!$('customerFilter').contains(e.target))closeCustomerPanel();});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('customerPanel').hidden){closeCustomerPanel(true);e.preventDefault();}});
$('customerFilter').addEventListener('focusout',e=>{if(e.relatedTarget&&!$('customerFilter').contains(e.relatedTarget))closeCustomerPanel();});
