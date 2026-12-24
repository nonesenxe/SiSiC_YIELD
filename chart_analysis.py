"""Per-chart month-over-month tables and traceable scrap exports."""
from collections import defaultdict
import calendar,csv,io,hashlib
import core
import reports

def month_pairs(db,q,scope,group=None):
    end=min(q['end'],db.execute("SELECT MAX(end) FROM sources WHERE kind='생산'").fetchone()[0])
    if q['start']>end:return []
    ps=core.periods(q['start'],end,'month',3)
    start=core.month_shift(core.date.fromisoformat(ps[0]['start']),-1).isoformat()
    data=core.selected(db,q,None if q.get('scopes') else scope,group,start=start,end=end);pairs=[]
    for p in ps:
        current=core.date.fromisoformat(p['start']);prev=core.month_shift(current,-1);last=calendar.monthrange(prev.year,prev.month)[1]
        a=prev.replace(day=min(current.day,last)).isoformat();b=prev.replace(day=last if not p['partial'] else min(core.date.fromisoformat(p['end']).day,last)).isoformat()
        before=[r for r in data if a<=r['date']<=b];after=[r for r in data if p['start']<=r['date']<=p['end']]
        pairs.append((p,a,b,before,after))
    return pairs

def mix_effect(before,after,q):
    b=reports.buckets(before,q,['product_group']);a=reports.buckets(after,q,['product_group']);t0=sum(b[0].values());t1=sum(a[0].values())
    if not t0 or not t1:return (None,None,None)
    mix=within=entry=0
    for k in b[3]|a[3]:
        n0=b[0][k];n1=a[0][k];w0=n0/t0;w1=n1/t1;r0=b[2][k]/n0 if n0 else None;r1=a[2][k]/n1 if n1 else None
        if r0 is not None and r1 is not None:mix+=100*(w1-w0)*(r0+r1)/2;within+=100*(r1-r0)*(w0+w1)/2
        else:entry+=100*(w1*(r1 or 0)-w0*(r0 or 0))
    return mix,within,entry

def monthly_tables(db,q,scope,group=None):
    q=core.resolve_defect_filters(db,q);summary=[];drivers=[];field='defect' if q.get('defect_mode')=='raw' else 'defect_group'
    for p,a,b,before,after in month_pairs(db,q,scope,group):
        x=core.aggregate(before,q.get('defects'),q.get('defect_mode','group'));y=core.aggregate(after,q.get('defects'),q.get('defect_mode','group'));m,w,e=mix_effect(before,after,q)
        label=p['key']+' '+p['label']
        summary.append({'월':label,'전월 총폐기율(%)':x['rate'],'당월 총폐기율(%)':y['rate'],'총폐기율 증감(%p)':y['rate']-x['rate'] if x['rate'] is not None and y['rate'] is not None else None,'전월 폐기수':x['selected_scrap'],'당월 폐기수':y['selected_scrap'],'폐기수 증감':y['selected_scrap']-x['selected_scrap'],'믹스 영향(%p)':m,'군내율 영향(%p)':w,'신규·중단 영향(%p)':e,'비교기간':a+' ~ '+b,'조회기간':p['start']+' ~ '+p['end']})
        for kind,fields,labels in [('제품군',['product_group'],['제품군']),('제품 × 부적합',['code',field],['제품코드','부적합'])]:
            rows=reports.compare_rows(before,after,q,fields,labels)
            if kind!='제품군':rows=rows[:3]
            for r in rows:
                d0=r['비교 투입'];d1=r['조회 투입'];s0=100*d0/x['input'] if x['input'] and kind!='부적합' else None;s1=100*d1/y['input'] if y['input'] and kind!='부적합' else None
                drivers.append({'월':label,'분석기준':kind,'항목':' / '.join(str(r[k]) for k in labels),'전월 투입비율(%)':s0,'당월 투입비율(%)':s1,'투입비율 증감(%p)':s1-s0 if s0 is not None and s1 is not None else None,'전월 폐기수':r['비교 폐기수'],'당월 폐기수':r['조회 폐기수'],'폐기수 증감':r['폐기수 증감'],'전체율 영향(%p)':r['전체율 기여변화(%p)']})
    return {'monthly_summary':summary,'monthly_drivers':drivers}

def stack_tables(db,q,scope,group,legend):
    group=None if group=='전체' else group;q=dict(q,defects=[],defect_filters={});field='defect' if q.get('defect_mode')=='raw' else 'defect_group'
    ps=month_pairs(db,q,scope,group);rows=[];top=[k for k in legend if k!='이 외']
    for bucket in legend:
        row={'부적합':bucket}
        for p,a,b,before,after in ps:
            vals=[]
            for rs in [before,after]:
                total=core.aggregate(rs);n=sum(r['scrap'] for r in rs if core.eligible(r) and (r[field] not in top if bucket=='이 외' else r[field]==bucket));vals.append(100*n/total['input'] if total['input'] else None)
            prefix=p['key']+' '+p['label'];row[prefix+' (%)']=vals[1];row[prefix+' 증감(%p)']=vals[1]-vals[0] if vals[0] is not None and vals[1] is not None else None
        rows.append(row)
    query=dict(q,scope=scope or '전체',groups=[group] if group else q.get('groups',[]))
    cq=reports.comparison_query(query)
    if ps and not q.get('compare_start'):
        last,a,b,before,after=ps[-1];cq=dict(query,start=a,end=b);detail_start=last['start'];detail_end=last['end']
    else:before=core.selected(db,cq);after=core.selected(db,query);detail_start=query['start'];detail_end=query['end']
    detail=reports.compare_rows(before,after,query,['code',field],['제품코드','부적합'])
    return dict(recent_detail_query=dict(query,start=detail_start,end=detail_end),recent_detail_range=detail_start+' ~ '+detail_end,recent_items=rows,recent_details=detail,download_query=query,stack_items=top,comparison_range=cq['start']+' ~ '+cq['end'])

def scrap_csv(db,q,folder):
    field='defect' if q.get('defect_mode')=='raw' else 'defect_group';bucket=q.get('download_bucket');items=q.get('stack_items',[])
    rs=[r for r in core.selected(db,q) if r['scrap'] and core.eligible(r) and (bucket is None or (r[field] not in items if bucket=='이 외' else r[field]==bucket))]
    lookup={(r['source'],r['source_row']):r for r in rs};sources=sorted({r['source'] for r in rs});headers=[];data=[]
    for name in sources:
        path=core.Path(folder)/name;record=db.execute('SELECT sha256 FROM sources WHERE name=?',(name,)).fetchone()
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=record[0]:raise ValueError('원본이 집계 시점과 다릅니다. 원본 재수집 후 다운로드하세요.')
        iterator=iter(core.excel_rows(path));_,head=next(iterator);head=[core.txt(h) or f'열{i+1}' for i,h in enumerate(head)]
        for h in head:
            if h not in headers:headers.append(h)
        for n,row in iterator:
            fact=lookup.get((name,n))
            if fact:data.append(dict(zip(head,row),집계일=fact['date'],집계구분=fact['segment'],원본구분=fact.get('source_segment',fact['segment']),원본파일=name,원본행=n))
    cols=['집계일','집계구분','원본구분','원본파일','원본행']+[c for c in headers if c not in ['집계일','집계구분','원본구분','원본파일','원본행']]
    buf=io.StringIO();writer=csv.DictWriter(buf,fieldnames=cols);writer.writeheader()
    for row in data:writer.writerow({k:("'"+str(v) if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in row.items()})
    return ('\ufeff'+buf.getvalue()).encode('utf-8')
