"""Monthly composition exploration and transparent three-month change rules."""
from collections import defaultdict
import core

def signals(db,q):
    cutoff=db.execute("SELECT MAX(end) FROM sources WHERE kind='생산'").fetchone()[0]
    end=min(q['end'],cutoff);start=core.month_shift(core.date.fromisoformat(end),-2).isoformat()
    months=core.periods(start,end,'month')
    rows=core.selected(db,dict(q,groups=[],codes=[],levels=[],defects=[]),start=start,end=end)
    bymonth=defaultdict(list)
    for r in rows:bymonth[r['date'][:7]].append(r)
    result=[]
    earliest=db.execute("SELECT MIN(start) FROM sources WHERE kind='생산'").fetchone()[0]
    for prev,cur in zip(months,months[1:]):
        if prev['start']<earliest:continue
        buckets=[]
        for p in [prev,cur]:
            totals=defaultdict(float);counts=defaultdict(float)
            for r in bymonth[p['key']]:
                totals[core.analysis_code(r)]+=r['production']+r['scrap']
                if r['scrap']:counts[(core.analysis_code(r),r['defect_group'])]+=r['scrap']
            buckets.append((totals,counts))
        (t0,c0),(t1,c1)=buckets
        for code,defect in set(c0)|set(c1):
            a=c0[(code,defect)];b=c1[(code,defect)];n0=t0[code];n1=t1[code]
            r0=100*a/n0 if n0 else None;r1=100*b/n1 if n1 else None
            delta=r1-r0 if r0 is not None and r1 is not None else None
            flag=abs(b-a)>=3 and max(a,b)>=3 and (delta is None or abs(delta)>=.5)
            if not flag:continue
            label='투입 신규/중단' if delta is None else '상승 신호' if delta>0 else '하락 신호'
            result.append({'비교':prev['key']+' → '+cur['key'],'제품코드':code,'폐기유형':defect,'판정':label,
              '전월 폐기수':a,'당월 폐기수':b,'전월 투입':n0,'당월 투입':n1,'전월 발생률(%)':r0,'당월 발생률(%)':r1,
              '변화(%p)':delta,'주의':'부분월 비교' if cur['partial'] else '소량 투입' if min(n0,n1)<30 else ''})
    result.sort(key=lambda r:abs(r['당월 폐기수']-r['전월 폐기수']),reverse=True)
    return {'range':start+' ~ '+end,'rows':result,
      'rule':'최근 3개월 내 연속 월 비교. 제품코드×폐기유형별 폐기수 차이 3건 이상 + 발생률 차이 0.5%p 이상 (투입 신규/중단 포함). 통계적 이상 확정이 아닌 점검 신호이며 부분월·소량 투입은 주의 표시합니다.'}

def explore(db,q):
    q=core.resolve_defect_filters(db,q)
    dim=q.get('dimension','group');metric=q.get('metric','rate')
    dims={'group':['product_group'],'code':['code'],'defect':['defect_group'],'group_defect':['product_group','defect_group'],'code_defect':['code','defect_group']}
    if dim not in dims or metric not in ['rate','input_share','production','scrap','defect_share']:raise ValueError('분석 기준/지표 오류')
    defectdim='defect' in dim
    if defectdim and metric in ['input_share','production']:raise ValueError('투입비율·생산실적은 제품군 또는 제품코드 기준으로 선택하세요.')
    mode=q.get('defect_mode','group');field='defect_group' if mode=='group' else 'defect'
    columns=[field if c=='defect_group' else c for c in dims[dim]]
    rows=core.selected(db,q);ps=core.chart_periods(q,True) if q.get('period_config') else core.periods(q['start'],q['end'],'month')
    grouped=defaultdict(list)
    for p in ps:grouped[p['key']]=[r for r in rows if p['start']<=r['date']<=p['end']]
    data=[];tracevalues=defaultdict(dict);ranks=defaultdict(float);contexts={};allkeys=set()
    chosen=q.get('defects',[])
    for p in ps:
        rs=grouped[p['key']];all_input=sum(r['production']+r['scrap'] for r in rs)
        selected_scrap=sum(r['scrap'] for r in rs if not chosen or r[field] in chosen)
        den=defaultdict(float);prod=defaultdict(float);num=defaultdict(float);keys=set()
        for r in rs:
            base=tuple(core.dimension_value(r,c) for c in columns if c!=field)
            den[base]+=r['production']+r['scrap'];prod[base]+=r['production']
            key=tuple(core.dimension_value(r,c) for c in columns)
            if not defectdim:keys.add(key)
            if r['scrap'] and (not chosen or r[field] in chosen):num[key]+=r['scrap'];keys.add(key)
        for key in sorted(keys):
            allkeys.add(key)
            base=key[:-1] if defectdim else key;d=den[base];n=num[key];production=prod[base] if not defectdim else None
            rate=100*n/d if d else None;share=100*d/all_input if all_input and not defectdim else None
            scrap_share=100*n/selected_scrap if selected_scrap else None
            value={'rate':rate,'input_share':share,'production':production,'scrap':n,'defect_share':scrap_share}[metric]
            name=' · '.join(key)
            data.append({'월':p['key'],'분석대상':name,'생산실적':production,'선택 폐기수':n,'분모':d,'발생률(%)':rate,'투입비율(%)':share,'폐기 구성비(%)':scrap_share,'선택지표':value})
            tracevalues[name][p['key']]=value;ranks[name]+=d if metric=='input_share' else (production or 0) if metric=='production' else n
        contexts[p['key']]=(dict(den),selected_scrap)
    # An absent defect with observed input is a real zero, not missing data.
    if defectdim:
        for key in sorted(allkeys):
            name=' · '.join(key)
            for p in ps:
                if p['key'] in tracevalues[name]:continue
                den,selected_scrap=contexts[p['key']];d=den.get(key[:-1],0)
                if not d:continue
                value=0 if metric in ['rate','scrap'] or selected_scrap else None
                data.append({'월':p['key'],'분석대상':name,'생산실적':None,'선택 폐기수':0,'분모':d,'발생률(%)':0,'투입비율(%)':None,'폐기 구성비(%)':0 if selected_scrap else None,'선택지표':value})
                tracevalues[name][p['key']]=value
    data.sort(key=lambda r:(r['월'],r['분석대상']))
    # Rank the selected population once; mixed period buckets overlap.
    if q.get('period_config'):
        ranks=defaultdict(float)
        for r in rows:
            key=tuple(core.dimension_value(r,c) for c in columns)
            if defectdim and not r['scrap']:continue
            n=r['scrap'] if not chosen or r[field] in chosen else 0
            ranks[' · '.join(key)]+=r['production']+r['scrap'] if metric=='input_share' else r['production'] if metric=='production' else n
    limit=max(1,min(int(q.get('top_n',8)),12));top=sorted(ranks,key=lambda k:(-ranks[k],k))[:limit]
    unit='%' if metric in ['rate','input_share','defect_share'] else '개'
    traces=[{'name':name,'values':[tracevalues[name].get(p['key']) for p in ps]} for name in top]
    return {'rows':data,'labels':[p['label'] for p in ps],'months':[p['key'] for p in ps],'traces':traces,'unit':unit,
      'note':'분모는 선택 모집단의 생산+전체 폐기입니다. 제품군/코드×부적합의 발생률 분모는 해당 군/코드 투입입니다. 투입비율은 선택 모집단 내 비중, 폐기 구성비는 선택 부적합 폐기수 내 비중입니다. 차트는 선택기간 수량 상위 '+str(limit)+'개, 표/CSV는 전체 대상입니다. 자료 없는 값은 선을 연결하지 않습니다.'}
