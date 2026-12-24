"""Filtered period comparisons, product mix decomposition and layer reports."""
from collections import defaultdict
from datetime import timedelta
import core

def comparison_query(q):
    if bool(q.get('compare_start'))!=bool(q.get('compare_end')):raise ValueError('비교 시작·종료일을 모두 입력하세요.')
    a=core.date.fromisoformat(q['start']);b=core.date.fromisoformat(q['end'])
    start=q.get('compare_start') or (a-(b-a)-timedelta(days=1)).isoformat()
    end=q.get('compare_end') or (a-timedelta(days=1)).isoformat()
    if core.date.fromisoformat(start)>core.date.fromisoformat(end):raise ValueError('비교기간 시작/종료일을 확인하세요.')
    return dict(q,start=start,end=end)

def buckets(rows,q,fields):
    field='defect' if q.get('defect_mode')=='raw' else 'defect_group'
    den=defaultdict(float);prod=defaultdict(float);num=defaultdict(float)
    for r in rows:
        base=tuple(core.dimension_value(r,f) for f in fields if f!=field)
        den[base]+=r['production']+r['scrap'];prod[base]+=r['production']
        if r['scrap'] and core.eligible(r) and (not q.get('defects') or r[field] in q['defects']):num[tuple(core.dimension_value(r,f) for f in fields)]+=r['scrap']
    keys=set(num)
    if field not in fields:keys|=set(den)
    return den,prod,num,keys

def compare_rows(before,after,q,fields,labels):
    field='defect' if q.get('defect_mode')=='raw' else 'defect_group'
    b=buckets(before,q,fields);a=buckets(after,q,fields);out=[]
    total0=sum(r['production']+r['scrap'] for r in before);total1=sum(r['production']+r['scrap'] for r in after)
    for key in sorted(b[3]|a[3]):
        base=key[:-1] if fields[-1]==field else key
        n0=b[0][base];n1=a[0][base];s0=b[2][key];s1=a[2][key]
        r0=100*s0/n0 if n0 else None;r1=100*s1/n1 if n1 else None
        delta=r1-r0 if r0 is not None and r1 is not None else None
        out.append(dict(zip(labels,key),**{'비교 생산':b[1][base],'조회 생산':a[1][base],'비교 투입':n0,'조회 투입':n1,'비교 폐기수':s0,'조회 폐기수':s1,'폐기수 증감':s1-s0,'비교 발생률(%)':r0,'조회 발생률(%)':r1,'발생률 변화(%p)':delta,'전체율 기여변화(%p)':100*s1/total1-100*s0/total0 if total0 and total1 else None,'특이사항':'조회기간 신규 투입' if not n0 else '조회기간 투입 없음' if not n1 else '소량 투입' if min(n0,n1)<30 else '발생률 상승' if delta and delta>0 else '발생률 하락' if delta and delta<0 else '변화 없음'}))
    return sorted(out,key=lambda r:abs(r['전체율 기여변화(%p)'] or 0),reverse=True)

def comparison(db,q):
    q=core.resolve_defect_filters(db,q);cq=comparison_query(q)
    before=core.selected(db,cq);after=core.selected(db,q)
    field='defect' if q.get('defect_mode')=='raw' else 'defect_group'
    old=core.aggregate(before,q.get('defects'),q.get('defect_mode','group'));new=core.aggregate(after,q.get('defects'),q.get('defect_mode','group'))
    tables={ 'details':compare_rows(before,after,q,['code',field],['제품코드','부적합']), 'groups':compare_rows(before,after,q,['product_group'],['제품군']), 'defects':compare_rows(before,after,q,['product_group',field],['제품군','부적합']) }
    notes=[]
    if old['rate'] is not None and new['rate'] is not None:
        notes.append({'important':True,'text':f"선택 부적합 발생률 {old['rate']:.3f}% → {new['rate']:.3f}% ({new['rate']-old['rate']:+.3f}%p), 폐기수 {old['selected_scrap']:,.0f} → {new['selected_scrap']:,.0f}개."})
    else:notes.append({'important':True,'text':'한쪽 기간의 투입 자료가 없어 발생률 증감을 계산하지 않았습니다.'})
    for name,key in [('제품군','groups'),('제품군·부적합','defects'),('제품코드·부적합','details')]:
        rs=tables[key]
        for sign,label in [(1,'상승'),(-1,'하락')]:
            candidates=[r for r in rs if (r['전체율 기여변화(%p)'] or 0)*sign>0]
            if candidates:
                r=candidates[0];target=' / '.join(str(r[k]) for k in ['제품군','제품코드','부적합'] if k in r)
                notes.append({'important':True,'text':f"{name} {label} 기여 최대: {target}, 전체율 기여 {r['전체율 기여변화(%p)']:+.3f}%p, 폐기수 {r['폐기수 증감']:+,.0f}개."})
    earliest,latest=db.execute("SELECT MIN(start),MAX(end) FROM sources WHERE kind='생산'").fetchone()
    for label,p in [('비교',cq),('조회',q)]:
        if p['start']<earliest or p['end']>latest:notes.append({'important':True,'text':f'{label}기간 일부가 생산자료 범위({earliest} ~ {latest}) 밖입니다. 전체 기간 비교로 해석하지 마세요.'})
    n0=(core.date.fromisoformat(cq['end'])-core.date.fromisoformat(cq['start'])).days+1;n1=(core.date.fromisoformat(q['end'])-core.date.fromisoformat(q['start'])).days+1
    if n0!=n1:notes.append({'important':True,'text':f'기간 길이가 다릅니다: 비교 {n0}일 / 조회 {n1}일. 폐기건수 증감과 발생률을 함께 확인하세요.'})
    notes.append({'important':False,'text':'기여도는 동일 모집단 전체 투입을 분모로 한 수치 분해입니다. 공정 원인이나 인과관계를 확정하지 않습니다.'})
    return dict(tables,before=old,after=new,notes=notes,compare_range=f"{cq['start']} ~ {cq['end']}",range=f"{q['start']} ~ {q['end']}")

def signals(db,q):
    cutoff=db.execute("SELECT MAX(end) FROM sources WHERE kind='생산'").fetchone()[0]
    end=min(q['end'],cutoff);start=max(q['start'],core.month_shift(core.date.fromisoformat(end).replace(day=1),-2).isoformat())
    if start>end:return {'rows':[],'range':'자료 범위 밖','rule':'조회기간 안의 최근 3개월만 비교합니다.'}
    ps=core.periods(start,end,'month');result=[]
    q=core.resolve_defect_filters(db,q)
    for prev,cur in zip(ps,ps[1:]):
        rows=compare_rows(core.selected(db,q,start=prev['start'],end=prev['end']),core.selected(db,q,start=cur['start'],end=cur['end']),q,['code','defect' if q.get('defect_mode')=='raw' else 'defect_group'],['제품코드','부적합'])
        for r in rows:
            delta=r['발생률 변화(%p)']
            if abs(r['폐기수 증감'])>=3 and (delta is None or abs(delta)>=.5):
                result.append(dict({'비교월':prev['key'],'조회월':cur['key']},**r,기간주의='부분월 비교' if prev['partial'] or cur['partial'] else ''))
    return {'rows':result,'range':start+' ~ '+end,'rule':'선택 제품·구분·부적합의 조회기간 내 최근 3개월. 연속 월 폐기수 차이 ≥3개 및 발생률 차이 ≥0.5%p (신규/중단 포함). 점검 신호이며 통계적 이상 확정은 아닙니다.'}

def layer(db,q):
    q=dict(q,compare_start='',compare_end='')
    q=core.resolve_defect_filters(db,q);rows=core.selected(db,q)
    segments=sorted({r['segment'] for r in rows})
    if len(segments)>1:
        parts=[layer(db,dict(q,scope=seg,scopes=[])) for seg in segments]
        return {'charts':[c for part in parts for c in part['charts']], 'comparison':comparison(db,q),'signals':signals(db,q)}
    ps=core.chart_periods(q,True);sq=dict(q,detail_period='range')
    if q.get('defects') and q.get('stack_mode')=='selected' and not q.get('stack_items'):sq.update(stack_items=q['defects'])
    s=core.stratified_series(db,rows,ps,sq,None if q.get('scopes') else q.get('scope','전체'),'전체')
    # Compare goals only when the selected population is exactly defined.
    segments={segment for sc in q.get('scopes',[]) for segment in core.scope_segments(sc)} if q.get('scopes') else set(core.scope_segments(q.get('scope','전체')))
    goal_scope=next((sc for sc in ['전체','양산','개발','NP','EP'] if set(core.scope_segments(sc))==segments),None)
    for p in s['points']:p['target']=core.get_target(db,p,goal_scope,q.get('groups',[]),dict(q,defects=[])) if goal_scope else None
    s.pop('details',None);s.pop('monthly_notes',None)
    charts=[s] if rows else []
    scope_label=' + '.join(core.SCOPE_LABELS[v] for v in q.get('scopes',[])) or core.SCOPE_LABELS[q.get('scope','전체')]
    product_label=', '.join(q.get('groups',[])) or '전체 제품군'
    if q.get('codes'):product_label+=' / '+', '.join(q['codes'])
    s['full_range']=True
    s.update(title=scope_label+' · '+product_label+' · '+q['start']+' ~ '+q['end'],comment=core.commentary(s['points']))
    import diagnostics
    return {'charts':charts,'comparison':comparison(db,q),'signals':signals(db,q),'diagnostic':diagnostics.analyze(db,q)}

def mix(db,q):
    q=core.resolve_defect_filters(db,q);rows=core.selected(db,q);cq=comparison_query(q);before=core.selected(db,cq)
    ps=core.chart_periods(q,True) if q.get('period_config') else core.periods(q['start'],q['end'],'month');points=[]
    groups=sorted(set(r['product_group'] for r in rows))
    for p in ps:
        rs=[r for r in rows if p['start']<=r['date']<=p['end']];a=core.aggregate(rs);counts=defaultdict(float)
        for r in rs:counts[r['product_group']]+=r['production']+r['scrap']
        points.append(dict(p,**dict(a,rate=100 if a['input'] else None),target=None,stack={k:100*v/a['input'] for k,v in counts.items()} if a['input'] else {}))
    chart={'title':core.SCOPE_LABELS[q.get('scope','전체')]+' · 월별 제품군 투입비율','kind':'stack','legend':groups,'points':points,'unit':'mix','comment':'투입 = 생산실적 + 전체 폐기. 각 월의 선택 제품군 비율 합계는 100%입니다. 부적합 조건은 투입비율 분모에 적용하지 않습니다.'}
    report=comparison(db,q);bd=buckets(before,q,['product_group']);ad=buckets(rows,q,['product_group'])
    total0=sum(bd[0].values());total1=sum(ad[0].values());parts=[]
    for key in sorted(bd[3]|ad[3]):
        n0=bd[0][key];n1=ad[0][key];w0=n0/total0 if total0 else 0;w1=n1/total1 if total1 else 0
        r0=bd[2][key]/n0 if n0 else None;r1=ad[2][key]/n1 if n1 else None
        both=r0 is not None and r1 is not None
        m=100*(w1-w0)*(r0+r1)/2 if both else 0
        within=100*(r1-r0)*(w0+w1)/2 if both else 0
        entry=100*(w1*(r1 or 0)-w0*(r0 or 0)) if not both else 0
        parts.append({'제품군':key[0],'비교 투입비율(%)':w0*100 if total0 else None,'조회 투입비율(%)':w1*100 if total1 else None,'투입비율 변화(%p)':100*(w1-w0) if total0 and total1 else None,'믹스 영향(%p)':m if total0 and total1 else None,'군내 발생률 영향(%p)':within if total0 and total1 else None,'신규·중단 영향(%p)':entry if total0 and total1 else None})
    if total0 and total1:
        effects=[sum(r[k] for r in parts) for k in ['믹스 영향(%p)','군내 발생률 영향(%p)','신규·중단 영향(%p)']]
        report['notes'].insert(0,{'important':True,'text':f'발생률 변화 분해: 제품믹스 {effects[0]:+.3f}%p / 제품군 내부 발생률 {effects[1]:+.3f}%p / 신규·중단 {effects[2]:+.3f}%p.'})
    report['notes'].append({'important':False,'text':'믹스 영향은 양 기간 평균 발생률×비중 변화, 군내 영향은 평균 비중×발생률 변화로 대칭 분해합니다. 한쪽 기간에만 투입된 군은 신규·중단으로 분리합니다. 제품군 내부 품목구성 변화는 군내 영향에 포함됩니다.'})
    return {'charts':[chart],'comparison':report,'mix':parts}


def stratified_dashboard(db,q):
    result=core.stratified(db,q)
    import diagnostics
    # Product-family diagnostics are attached to each chart, avoiding duplicate reports.
    if q.get('dashboard_signals'):
        rows=[];rule='';ranges=''
        for scope in ((['전체'] if q.get('stratified_tabs') else [])+['양산','개발','NP','EP']):
            data=signals(db,dict(q,scope=scope));rule=data['rule'];ranges=data['range']
            rows.extend(dict({'구분':core.SCOPE_LABELS[scope]},**r) for r in data['rows'])
        result['signals']={'rows':rows,'rule':rule+' 개발 합계는 NP·EP와 중복되므로 재합산하지 마세요.','range':ranges}
    return result


def impact(db,q):
    """Current-period contributions plus automatic last-month driver decomposition."""
    import chart_analysis
    q=core.resolve_defect_filters(db,dict(q,compare_start='',compare_end=''))
    scopes=q.get('scopes') or ([q['scope']] if q.get('scope','전체')!='전체' else ['양산','개발','NP','EP'])
    panels=[];field='defect' if q.get('defect_mode')=='raw' else 'defect_group'
    for scope in scopes:
        sq=dict(q,scope=scope,scopes=[]);rows=core.selected(db,sq);total=core.aggregate(rows,q.get('defects'),q.get('defect_mode','group'))
        code_rows=defaultdict(list)
        for r in rows:code_rows[core.analysis_code(r)].append(r)
        products=[]
        for code,rs in code_rows.items():
            a=core.aggregate(rs,q.get('defects'),q.get('defect_mode','group'));rank=defaultdict(float)
            for r in rs:
                if core.eligible(r) and (not q.get('defects') or r[field] in q['defects']):rank[r[field]]+=r['scrap']
            main=max(rank,key=rank.get) if any(rank.values()) else '없음'
            products.append({'제품군':rs[0]['product_group'],'제품코드':code,'투입수':a['input'],'투입비율(%)':100*a['input']/total['input'] if total['input'] else None,'폐기수':a['selected_scrap'],'제품 폐기율(%)':a['rate'],'전체율 기여(%p)':100*a['selected_scrap']/total['input'] if total['input'] else None,'주요 폐기유형':main})
        products.sort(key=lambda r:-(r['전체율 기여(%p)'] or 0))
        cutoff=db.execute("SELECT MAX(end) FROM sources WHERE kind='생산'").fetchone()[0]
        rank_end=q.get('worst_end') or min(q['end'],cutoff);rank_start=q.get('worst_start') or max(q['start'],rank_end[:7]+'-01')
        ranks=defaultdict(lambda:defaultdict(float))
        for row in core.selected(db,sq,start=rank_start,end=rank_end):
            if core.eligible(row) and (not q.get('defects') or row[field] in q['defects']):ranks[row['product_group']][row[field]]+=row['scrap']
        worst={g:[k for k,v in sorted(vals.items(),key=lambda x:(-x[1],x[0])) if v][:5] for g,vals in ranks.items()}
        defects=[]
        for r in compare_rows([],rows,sq,['code',field],['제품코드','부적합']):
            code=r['제품코드'];defects.append({'제품군':code_rows[code][0]['product_group'],'제품코드':code,'부적합':r['부적합'],'층별 WORST 분류':r['부적합'] if r['부적합'] in worst.get(code_rows[code][0]['product_group'],[]) else '이 외','폐기수':r['조회 폐기수'],'제품 내 발생률(%)':r['조회 발생률(%)'],'전체율 기여(%p)':100*r['조회 폐기수']/total['input'] if total['input'] else None})
        defects.sort(key=lambda r:-(r['전체율 기여(%p)'] or 0))
        top=[r['제품코드'] for r in sorted(products,key=lambda r:-r['투입수'])[:8]];points=[]
        for p in core.chart_periods(sq,True):
            rs=[r for r in rows if p['start']<=r['date']<=p['end']];a=core.aggregate(rs);counts=defaultdict(float)
            for r in rs:counts[core.analysis_code(r) if core.analysis_code(r) in top else '이 외']+=r['production']+r['scrap']
            points.append(dict(p,**dict(a,rate=100 if a['input'] else None),target=None,stack={k:100*v/a['input'] for k,v in counts.items()} if a['input'] else {}))
        changes=[];pairs=chart_analysis.month_pairs(db,sq,scope);change_range='비교 자료 없음'
        if pairs:
            p,a,b,before,after=pairs[-1];change_range=a+' ~ '+b+' → '+p['start']+' ~ '+p['end']
            bd=buckets(before,sq,['code']);ad=buckets(after,sq,['code']);t0=sum(bd[0].values());t1=sum(ad[0].values())
            for key in bd[3]|ad[3]:
                n0=bd[0][key];n1=ad[0][key];w0=n0/t0 if t0 else 0;w1=n1/t1 if t1 else 0;r0=bd[2][key]/n0 if n0 else None;r1=ad[2][key]/n1 if n1 else None
                both=r0 is not None and r1 is not None;valid=bool(t0 and t1)
                mix=100*(w1-w0)*(r0+r1)/2 if both else 0;within=100*(r1-r0)*(w0+w1)/2 if both else 0;entry=100*(w1*(r1 or 0)-w0*(r0 or 0)) if not both else 0
                changes.append({'제품코드':key[0],'전월 투입비율(%)':w0*100 if t0 else None,'당월 투입비율(%)':w1*100 if t1 else None,'투입비율 변화(%p)':100*(w1-w0) if valid else None,'제품믹스 영향(%p)':mix if valid else None,'제품 폐기율 영향(%p)':within if valid else None,'신규·중단 영향(%p)':entry if valid else None,'전체율 기여변화(%p)':mix+within+entry if valid else None})
            changes.sort(key=lambda r:-abs(r['전체율 기여변화(%p)'] or 0))
        notes=[]
        if products:
            r=products[0];notes.append(f"전체율 기여 최대 제품: {r['제품코드']} · 투입비율 {r['투입비율(%)']:.2f}% · 제품 폐기율 {r['제품 폐기율(%)']:.2f}% · 전체율 기여 {r['전체율 기여(%p)']:.2f}%p.")
        if defects:
            r=defects[0];notes.append(f"폐기유형 기여 최대: {r['제품코드']} / {r['부적합']} · {r['폐기수']:,.0f}개 · 전체율 기여 {r['전체율 기여(%p)']:.2f}%p.")
        import diagnostics
        panels.append(dict(diagnostic=diagnostics.analyze(db,sq),scope=core.SCOPE_LABELS[scope],total=total,products=products,defects=defects,changes=changes,change_range=change_range,ranking_range=rank_start+' ~ '+rank_end,notes=notes,chart={'title':core.SCOPE_LABELS[scope]+' · 제품별 투입비율 (상위 8개 + 이 외)','kind':'stack','unit':'mix','legend':top+['이 외'],'points':points,'comment':'조회기간 투입수 상위 제품을 모든 기간에 고정합니다.'}))
    return {'panels':panels,'range':q['start']+' ~ '+q['end']}
