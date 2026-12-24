"""Recent-month and recent-flow views, composed from the same filtered facts."""
from collections import defaultdict
import core,reports

def enrich(d,data,before,after,baseline,q):
    field='defect' if q.get('defect_mode')=='raw' else 'defect_group'
    aggregate=lambda rs:core.aggregate(rs,q.get('defects'),q.get('defect_mode','group'))
    t0,t1=d['before']['input'],d['after']['input'];tb=aggregate(baseline)['input']
    b=reports.buckets(before,q,['product_group']);a=reports.buckets(after,q,['product_group']);groups=[]
    for key in sorted(b[3]|a[3]):
        n0,n1=b[0][key],a[0][key];w0=n0/t0 if t0 else None;w1=n1/t1 if t1 else None
        r0=b[2][key]/n0 if n0 else None;r1=a[2][key]/n1 if n1 else None
        valid=t0 and t1;both=n0 and n1
        mix=100*(w1-w0)*(r0+r1)/2 if valid and both else 0 if valid else None
        rate=100*(r1-r0)*(w0+w1)/2 if valid and both else 0 if valid else None
        entry=100*((w1 or 0)*(r1 or 0)-(w0 or 0)*(r0 or 0)) if valid and not both else 0 if valid else None
        groups.append({'제품군':key[0],'전월 투입비율(%)':100*w0 if w0 is not None else None,'최근월 투입비율(%)':100*w1 if w1 is not None else None,
         '투입비율 변화(%p)':100*(w1-w0) if valid else None,'전월 자체 폐기율(%)':100*r0 if r0 is not None else None,'최근월 자체 폐기율(%)':100*r1 if r1 is not None else None,
         '투입구성 영향(%p)':mix,'군내 폐기율 영향(%p)':rate,'신규·중단 영향(%p)':entry,
         '전체 투입 대비 전월 폐기율(%)':100*b[2][key]/t0 if t0 else None,'전체 투입 대비 최근월 폐기율(%)':100*a[2][key]/t1 if t1 else None,
         '지표 영향(전월대비 %p)':mix+rate+entry if valid else None})
    d['family_changes']=groups
    d['rising']=sorted([r for r in d['drivers'] if (r['전체율 기여변화(%p)'] or 0)>0],key=lambda r:(-r['전체율 기여변화(%p)'],r['제품코드'],r['부적합']))[:5]
    d['falling']=sorted([r for r in d['drivers'] if (r['전체율 기여변화(%p)'] or 0)<0],key=lambda r:(r['전체율 기여변화(%p)'],r['제품코드'],r['부적합']))[:5]
    d['residual']=d['delta']-sum(r['전체율 기여변화(%p)'] for r in d['rising']+d['falling']) if d['delta'] is not None else None
    end=d['query']['end'];flow_start=max(q['start'],core.month_shift(core.date.fromisoformat(end).replace(day=1),-2).isoformat())
    months=core.periods(flow_start,end,'month');d['flow_months']=months
    percode=defaultdict(list)
    for r in data:percode[core.analysis_code(r)].append(r)
    d['product_trends']=[]
    for code,rs in percode.items():
        vals=[aggregate([r for r in rs if p['start']<=r['date']<=p['end']]) for p in months]
        rates=[v['rate'] for v in vals];complete=len(rates)==3 and all(v is not None for v in rates) and not any(p['partial'] for p in months)
        enough=complete and all(v['input']>=30 for v in vals)
        direction='연속 상승' if enough and rates[0]<rates[1]<rates[2] else '연속 하락' if enough and rates[0]>rates[1]>rates[2] else '등락' if enough else '관찰 자료 부족·부분월'
        if any(v['scrap'] for v in vals):d['product_trends'].append({'제품코드':code,'제품군':rs[0]['product_group'],'흐름':direction,'기간': [p['key'] for p in months],'rates':rates,'inputs':[v['input'] for v in vals],'scraps':[v['selected_scrap'] for v in vals]})
    d['product_trends'].sort(key=lambda r:-sum(r['scraps']))
    historical=reports.compare_rows(baseline,after,q,['code',field],['제품코드','부적합']);hist={(r['제품코드'],r['부적합']):r for r in historical}
    loss={k:r['비교 폐기수']+r['조회 폐기수'] for k,r in hist.items()};top=set(sorted(loss,key=lambda k:(-loss[k],k))[:5])
    for row in d['queue']:
        key=(row['제품코드'],row['부적합']);h=hist[key];rs=percode[key[0]]
        monthly=[sum(r['scrap'] for r in rs if p['start']<=r['date']<=p['end'] and core.eligible(r) and r[field]==key[1]) for p in months]
        active_months=sum(any(r['production']+r['scrap']>0 and p['start']<=r['date']<=p['end'] for r in rs) for p in core.periods(d['baseline_range'].split(' ~ ')[0],d['baseline_range'].split(' ~ ')[1],'month'))
        flags=[];enough=row['초과 폐기 추정(개)'] is not None and active_months>=2
        if not enough:row['초과 폐기 추정(개)']=None
        observations=[]
        if h['비교 투입']>0 and h['비교 폐기수']==0:
            observations.append('기존 투입 · 직전3개월 미발생 후 발생')
        if row['전월 투입수']==0 and row['최근월 투입수']>0:
            if h['비교 투입']>0 or d['past_production'].get(key[0],0)>0:
                observations.append('전월 미투입 후 재투입')
            else:
                observations.append('자료범위 내 과거 생산 없음')
        if not enough:observations.append('비교 근거 부족')
        if observations:flags.append('신규 관찰')
        row['신규 관찰 유형']=' / '.join(observations) or '해당 없음'
        if enough:
            if (row['초과 폐기 추정(개)'] or 0)>0 and (row['전체율 기여변화(%p)'] or 0)>0 and not row['재고 관련 의견(건)']:flags.append('품질 악화')
            if sum(v>0 for v in monthly)>=2 and key in top:flags.append('고질 불량')
        row['분류']=flags or ['일반 점검'];row['판정']=' · '.join(row['분류'])
        row['직전3개월 발생률(%)']=row['기준 발생률(%)'];row['최근월 발생률(%)']=row['조회 발생률(%)']
        row['직전3개월 투입비율(%)']=100*h['비교 투입']/tb if tb else None
        row['최근월 투입비율(%)']=100*h['조회 투입']/t1 if t1 else None
        row['지표 영향(전월대비 %p)']=row['전체율 기여변화(%p)']
        row['주의']='재고 관련 의견 있음' if row['재고 관련 의견(건)'] else ''
    d['queue'].sort(key=lambda r:(r['초과 폐기 추정(개)'] is not None,r['초과 폐기 추정(개)'] or 0,r['조회 폐기수']),reverse=True)
    d['classification_rules']={'품질 악화':'비교 물량 충분 + 과거 대비 발생률 상승 + 전월 대비 지표 상승 기여. 공정 원인 확정은 아닙니다.',
      '고질 불량':'최근 3개월 중 2개월 이상 발생하며, 직전 3개월+최근 월의 누적 폐기수 상위 5개 제품×부적합. 품질 악화와 중복될 수 있습니다.',
      '신규 관찰':'① 직전 완료 3개월에 해당 제품 투입은 있었으나 해당 부적합이 0건이고 최근 월 발생한 경우(최초 발생을 뜻하지 않음). ② 전월 대응기간 투입 0, 최근 월 투입 >0이며 과거 투입/생산 기록이 있는 재투입. 과거 기록이 없으면 별도 표기. ③ 기준/최근 투입 30개 미만, 기준 투입 월 2개 미만 또는 자료 부족은 비교 근거 부족으로 표시. 유형은 중복될 수 있습니다.'}
    d['report']={'최근 월':d['summary'],'최근 흐름':trend_comment(d['product_trends']),
      '분류별':[{'분류':name,'대상수':sum(name in r['분류'] for r in d['queue'])} for name in d['classification_rules']]}
    d['family_comments']=[change_comment(groups,'투입비율 변화(%p)','투입비율'),change_comment(groups,'지표 영향(전월대비 %p)','전체 투입 대비 폐기율'),d['report']['최근 흐름']]
    code0=reports.buckets(before,q,['code']);code1=reports.buckets(after,q,['code'])
    if t0 and t1:
        diffs=[(k[0],100*code1[0][k]/t1-100*code0[0][k]/t0) for k in code0[3]|code1[3]]
        positives=sorted([x for x in diffs if x[1]>0],key=lambda x:-x[1]);negatives=sorted([x for x in diffs if x[1]<0],key=lambda x:x[1])
        names={core.analysis_code(r):r['product_group'] for r in data}
        d['family_comments'][0]+=' 품목 비중 변화: '+(' / '.join(names[k]+' '+k+f' {v:+.2f}%p' for k,v in positives[:1]+negatives[:1]) or '변화 없음')+'.'
    return d

def change_comment(rows,key,metric):
    up=sorted([r for r in rows if (r[key] or 0)>0],key=lambda r:-r[key]);down=sorted([r for r in rows if (r[key] or 0)<0],key=lambda r:r[key])
    if not any(r[key] is not None for r in rows):return '전월 대응기간 투입 자료가 없어 변화를 계산하지 않았습니다.'
    return '최근 월 '+metric+': '+('상승 '+', '.join(f"{r['제품군']} {r[key]:+.2f}%p" for r in up[:2]) if up else '상승 없음')+' / '+('하락 '+', '.join(f"{r['제품군']} {r[key]:+.2f}%p" for r in down[:2]) if down else '하락 없음')+'.'

def trend_comment(rows):
    up=[r for r in rows if r['흐름']=='연속 상승'];down=[r for r in rows if r['흐름']=='연속 하락']
    def desc(rs):return ', '.join(r['제품코드']+' ('+' → '.join(f'{v:.2f}%' for v in r['rates'])+')' for r in rs[:2])
    return '최근 3개월 자체 폐기율: '+('연속 상승 '+desc(up) if up else '물량 기준을 충족하는 연속 상승 품목 없음')+' / '+('연속 하락 '+desc(down) if down else '물량 기준을 충족하는 연속 하락 품목 없음')+'. 부분월·투입 30개 미만·미투입 월은 연속 추세 판정에서 제외합니다.'
