"""Traceable diagnostics: accounting drivers, rolling baseline, action queue.
No causal claims or predictive probabilities. All denominators retain full scrap.
"""
from collections import Counter,defaultdict
import calendar
import core,reports

def sync_context(db,folder):
    """Store only process evidence; employee fields are deliberately excluded."""
    for path in core.Path(folder).glob('*년 폐기현황.xlsx'):
        it=iter(core.excel_rows(path));_,headers=next(it);headers=[core.txt(x) for x in headers]
        values=[]
        for n,row in it:
            a=dict(zip(headers,row))
            values.append((path.name,n,*[core.txt(a.get(k)) for k in ['발생(견)공정','설비코드','귀책 공정','(추정)원인','원인 의견','판정 의견','발생위치']]))
        db.executemany('INSERT OR REPLACE INTO scrap_context(source,source_row,discovery_process,equipment,cause_process,presumed_cause,opinion,decision_opinion,defect_location) VALUES(?,?,?,?,?,?,?,?,?)',values)
    db.commit()

def decomposition(before,after,q):
    b=reports.buckets(before,q,['code']);a=reports.buckets(after,q,['code']);n0=sum(b[0].values());n1=sum(a[0].values())
    if not n0 or not n1:return []
    sums=[0.,0.,0.]
    for k in b[3]|a[3]:
        x,y=b[0][k],a[0][k];w0,w1=x/n0,y/n1;r0=b[2][k]/x if x else None;r1=a[2][k]/y if y else None
        if x and y:sums[0]+=100*(w1-w0)*(r0+r1)/2;sums[1]+=100*(r1-r0)*(w0+w1)/2
        else:sums[2]+=100*(w1*(r1 or 0)-w0*(r0 or 0))
    return [{'항목':k,'영향(%p)':v} for k,v in zip(['제품믹스 변화','동일 제품 발생률 변화','신규·중단 제품'],sums)]

def analyze(db,q):
    q=core.resolve_defect_filters(db,q)
    first,last=db.execute("SELECT MIN(start),MAX(end) FROM sources WHERE kind='생산'").fetchone()
    end=min(q['end'],last);start=max(q['start'],end[:7]+'-01')
    if start>end:return {'empty':True,'message':'조회기간의 생산자료가 없습니다.'}
    current=core.date.fromisoformat(start);e=core.date.fromisoformat(end);prev=core.month_shift(current,-1)
    plen=calendar.monthrange(prev.year,prev.month)[1]
    prev=prev.replace(day=min(current.day,plen))
    prevend=prev.replace(day=plen if e.day==calendar.monthrange(e.year,e.month)[1] else min(e.day,plen)).isoformat()
    basestart=core.month_shift(current.replace(day=1),-3).isoformat();baseend=(current.replace(day=1)-core.timedelta(days=1)).isoformat()
    data=core.selected(db,q,start=min(basestart,prev.isoformat()),end=end)
    after=[r for r in data if start<=r['date']<=end];before=[r for r in data if prev.isoformat()<=r['date']<=prevend];baseline=[r for r in data if basestart<=r['date']<=baseend]
    agg=lambda rows:core.aggregate(rows,q.get('defects'),q.get('defect_mode','group'))
    a,b=agg(after),agg(before);field='defect' if q.get('defect_mode')=='raw' else 'defect_group'
    pairs=reports.compare_rows(before,after,q,['code',field],['제품코드','부적합'])
    baseline_rows=reports.compare_rows(baseline,after,q,['code',field],['제품코드','부적합'])
    changes={(r['제품코드'],r['부적합']):r for r in pairs}
    context={(r['source'],r['source_row']):dict(r) for r in db.execute('SELECT * FROM scrap_context')}
    itemrows=defaultdict(list);monthly=defaultdict(lambda:defaultdict(lambda:[0.,0.]))
    for r in data:
        monthly[core.analysis_code(r)][r['date'][:7]][0]+=r['production']+r['scrap']
        if r['scrap'] and core.eligible(r) and (not q.get('defects') or r[field] in q['defects']):
            itemrows[(core.analysis_code(r),r[field])].append(r)
    queue=[];evidence={}
    for r in baseline_rows:
        if not r['조회 폐기수']:continue
        key=(r['제품코드'],r['부적합']);rs=[x for x in itemrows[key] if start<=x['date']<=end];ctx=[context.get((x['source'],x['source_row']),{}) for x in rs]
        br=r['비교 발생률(%)'];n=r['조회 투입'];enough=r['비교 투입']>=30 and n>=30 and basestart>=first
        excess=r['조회 폐기수']-n*br/100 if br is not None else None
        old=changes[key];rising=old['전체율 기여변화(%p)'] is not None and old['전체율 기여변화(%p)']>0
        stock=sum(any(k in c.get('opinion','') for k in ['장기','잔여재고','재고 처리','재고처리']) for c in ctx)
        months=sorted({x['date'][:7] for x in itemrows[key] if x['scrap']})
        trend=[]
        for mp in core.periods(basestart,end,'month'):
            m=mp['key'];den=monthly[key[0]][m][0];num=sum(x['scrap'] for x in itemrows[key] if x['date'][:7]==m)
            trend.append(m+': '+str(int(num))+'개 / '+(f'{100*num/den:.2f}%' if den else '투입 없음'))
        status='별도 영향 확인' if stock else '신규·소량 관찰' if not enough else '급증 점검' if excess is not None and excess>0 and rising else '지속 개선' if excess is not None and excess>0 else '발생 손실 점검'
        def counts(col):return ' / '.join(f'{k} {v}건' for k,v in Counter(c.get(col) or '미등록' for c in ctx).most_common(3))
        idx=len(evidence);evidence[str(idx)]=[{'집계일':x['date'],'발생일':x['occurrence'],'집계구분':x['segment'],'원본구분':x.get('source_segment',x['segment']),'LOT':x['lot'],'부적합명':x['defect'],'폐기수':x['scrap'],'발견공정':c.get('discovery_process',''),'설비':c.get('equipment',''),'귀책공정':c.get('cause_process',''),'추정원인':c.get('presumed_cause',''),'원인의견':c.get('opinion',''),'판정의견':c.get('decision_opinion','')} for x,c in zip(rs,ctx)]
        queue.append({'제품코드':key[0],'부적합':key[1],'판정':status,'조회 폐기수':r['조회 폐기수'],'제품 투입수':n,'조회 발생률(%)':r['조회 발생률(%)'],'기준 발생률(%)':br,'기준 투입수':r['비교 투입'],'전월 투입수':old['비교 투입'],'최근월 투입수':n,'직전3개월 투입수':r['비교 투입'],'직전3개월 폐기수':r['비교 폐기수'],'초과 폐기 추정(개)':excess if enough else None,'전체율 기여변화(%p)':old['전체율 기여변화(%p)'],'최근4개월 발생 월수':len(months),'최근4개월 추이':' → '.join(trend),'재고 관련 의견(건)':stock,'발견공정 상위':counts('discovery_process'),'설비 상위':counts('equipment'),'_evidence':str(idx)})
    queue.sort(key=lambda r:(r['초과 폐기 추정(개)'] is not None,r['초과 폐기 추정(개)'] or 0,r['조회 폐기수']),reverse=True)
    segs={s for scope in q.get('scopes',[]) for s in core.scope_segments(scope)} if q.get('scopes') else set(core.scope_segments(q.get('scope','전체')))
    scope=next((s for s in core.SCOPE_LABELS if set(core.scope_segments(s))==segs),None)
    target=core.get_target(db,{'grain':'month','key':end[:7]},scope,q.get('groups',[]),q) if scope else None
    delta=a['rate']-b['rate'] if a['rate'] is not None and b['rate'] is not None else None
    gap=a['rate']-target if a['rate'] is not None and target is not None else None
    summary=f"조회월 폐기율 {a['rate']:.1f}%" if a['rate'] is not None else '조회월 투입 자료 없음'
    if delta is not None:summary+=f", 전월 대응기간 대비 {delta:+.2f}%p."
    if gap is not None:summary+=f" 목표 대비 {gap:+.2f}%p."
    result={'range':start+' ~ '+end,'compare_range':prev.isoformat()+' ~ '+prevend,'baseline_range':basestart+' ~ '+baseend,'before':b,'after':a,'delta':delta,'target':target,'gap':gap,'effects':decomposition(before,after,q),'drivers':pairs,'queue':queue,'evidence':evidence,'summary':summary,'query':dict(q,start=start,end=end),
      'notes':['기준: 직전 완료 3개월 합산 발생률. 초과 폐기 = 조회 폐기 − 조회 제품 투입 × 기준 발생률. 절감 보장치가 아닙니다.',
      '기준 또는 조회 투입 30개 미만·기준기간 자료 부족은 초과 추정 순위에서 제외합니다. 30개는 초기 점검 기준이며 통계적 유의성 기준이 아닙니다.',
      '진행 중인 월은 전월 대응 일자와 비교합니다. 조회 시작일을 반영한 부분월이며 기준 3개월은 조회 범위 밖의 비교자료도 사용합니다.',
      '발견공정·설비 건수와 추정 의견은 원인 확정이 아닙니다. 장기재고 단서는 의견의 키워드로 분류하므로 원본 확인이 필요합니다.']}

    # Only fetch older history when recent baseline cannot establish prior production.
    need={r['제품코드'] for r in queue if not r['기준 투입수']}
    historic=core.selected(db,dict(q,codes=sorted({core.raw_code(c) for c in need})),start=first,end=(current.replace(day=1)-core.timedelta(days=1)).isoformat()) if need else []
    result['past_production']={code:sum(r['production'] for r in historic if core.analysis_code(r)==code) for code in need}
    result['history_range']=first+' ~ '+baseend
    import review_model
    result=review_model.enrich(result,data,before,after,baseline,q)
    import comparison_review
    return comparison_review.enrich(result,data,before,after,baseline,q,context,first)
