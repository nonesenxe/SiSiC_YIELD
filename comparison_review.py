"""R05: explicit comparison windows, auditable mass-loss signals and LOT trends."""
from collections import defaultdict
import math,re
import core,reports


def mass_loss(n0,s0,n1,s1,active_months,covered,rows,context):
    """Operational screening, not a validated control limit or causal verdict."""
    reasons=[];upper=None
    if covered and active_months>=2 and n0>=30 and n1>=30 and s0>=5 and n0-s0>=5:
        p=s0/n0
        if n1*p>=5 and n1*(1-p)>=5:
            # Variance of two independent proportions, with historical p estimate.
            upper=min(1,p+3*math.sqrt(p*(1-p)*(1/n0+1/n1)))
            if s1>=5 and s1/n1>upper:
                reasons.append(f'발생률 {100*s1/n1:.2f}% > 직전3개월 기준 3σ 참고 상한 {100*upper:.2f}% (폐기 {s1:g}개)')
    generic={'폐기','불량','ng','해당없음','특이사항없음','없음','-','폐기판정','폐기처리','불합격','외관불량','치수불량'}
    for field,label in [('opinion','원인의견'),('decision_opinion','판정의견')]:
        groups=defaultdict(list)
        for row in rows:
            val=context.get((row['source'],row['source_row']),{}).get(field,'') or ''
            normalized=re.sub(r'[\W_]+','',val).casefold()
            if len(normalized)>=8 and normalized not in generic:groups[normalized].append((row,val.strip()))
        for entries in groups.values():
            lots={r['lot'].strip() for r,_ in entries if r['lot'].strip()}
            quantity=sum(r['scrap'] for r,_ in entries)
            records={(r['source'],r['source_row']) for r,_ in entries}
            if len(records)>=5 and quantity>=5 and quantity>=s1*.5:
                reasons.append(f'동일 {label} {len(records)}건 · {len(lots)} LOT · 폐기 {quantity:g}개 ({100*quantity/s1:.0f}%): '+entries[0][1][:100])
                break
    return {'대량불량':'주의' if reasons else '—','대량불량 근거':' / '.join(reasons),'통계 참고 상한(%)':100*upper if upper is not None else None}


def enrich(d,data,before,after,baseline,q,context,first):
    field='defect' if q.get('defect_mode')=='raw' else 'defect_group'
    agg=lambda rs:core.aggregate(rs,q.get('defects'),q.get('defect_mode','group'))
    start,end=d['range'].split(' ~ ');base_start,base_end=d['baseline_range'].split(' ~ ')
    prev_start=core.month_shift(core.date.fromisoformat(start),-1).isoformat()
    full_month=[r for r in data if prev_start<=r['date']<=base_end]
    definitions=[('matched','직전 1개월 · 대응기간',before,d['compare_range']),
                 ('month','이전 월 전체',full_month,prev_start+' ~ '+base_end),
                 ('quarter','이전 3개월',baseline,d['baseline_range'])]
    d['comparisons']=[]
    for ident,label,rows,period in definitions:
        b,a=agg(rows),agg(after);delta=a['rate']-b['rate'] if a['rate'] is not None and b['rate'] is not None else None
        pairs=reports.compare_rows(rows,after,q,['code',field],['제품코드','부적합'])
        rising=sorted([r for r in pairs if (r['전체율 기여변화(%p)'] or 0)>0],key=lambda r:-r['전체율 기여변화(%p)'])[:5]
        falling=sorted([r for r in pairs if (r['전체율 기여변화(%p)'] or 0)<0],key=lambda r:r['전체율 기여변화(%p)'])[:5]
        dates=period.split(' ~ ')
        d['comparisons'].append(dict(id=ident,label=label,compare_range=period,range=d['range'],before=b,after=a,delta=delta,rows=pairs,rising=rising,falling=falling,
            residual=delta-sum(r['전체율 기여변화(%p)'] for r in rising+falling) if delta is not None else None,
            comparison_days=(core.date.fromisoformat(dates[1])-core.date.fromisoformat(dates[0])).days+1,
            current_days=(core.date.fromisoformat(end)-core.date.fromisoformat(start)).days+1,coverage=dates[0]>=first))
    bycode=defaultdict(list);items=defaultdict(list)
    for r in data:
        if r['date']>=start[:7]+'-01' and r['date']<start:continue
        bycode[core.analysis_code(r)].append(r)
        if r['scrap'] and core.eligible(r) and (not q.get('defects') or r[field] in q['defects']):items[(core.analysis_code(r),r[field])].append(r)
    d['evidence']={};d['lot_series']={};lookup={}
    for index,(key,rows) in enumerate(sorted(items.items())):
        token=str(index);lookup[key]=token;trend=[]
        for p in core.periods(base_start,end,'month'):
            pa=max(p['start'],start) if p['key']==start[:7] else p['start']
            rs=[r for r in bycode[key[0]] if pa<=r['date']<=p['end']]
            a=core.aggregate(rs);scrap=sum(r['scrap'] for r in rows if pa<=r['date']<=p['end'])
            trend.append(dict(period=p['key'],start=pa,end=p['end'],production=a['production'],input=a['input'],scrap=scrap,other_scrap=a['scrap']-scrap,rate=100*scrap/a['input'] if a['input'] else None))
        d['lot_series'][token]=trend
        evidence=[]
        for x in rows:
            c=context.get((x['source'],x['source_row']),{})
            seg=core.SCOPE_LABELS.get(x['segment'],x['segment'])
            if x['segment'] in ('NP','EP'):seg='개발('+x['segment']+')'
            evidence.append({'제품군':x['product_group'],'제품코드':x['code'],'양산/개발 구분':seg,'LOT':x['lot'],
              '집계일':x['date'],'발생일':x['occurrence'],'부적합분류':x['defect_group'],'부적합명':x['defect'],'부적합 위치':c.get('defect_location',''),
              '폐기수':x['scrap'],'발견공정':c.get('discovery_process',''),'설비':c.get('equipment',''),'귀책공정':c.get('cause_process',''),
              '추정원인':c.get('presumed_cause',''),'원인의견':c.get('opinion',''),'판정의견':c.get('decision_opinion','')})
        d['evidence'][token]=sorted(evidence,key=lambda r:(r['집계일'],r['LOT']))
    for row in d['queue']:
        key=row['제품코드'],row['부적합'];row['_evidence']=lookup[key]
        rs=[r for r in items[key] if start<=r['date']<=end]
        active=len({r['date'][:7] for r in bycode[key[0]] if base_start<=r['date']<=base_end and r['production']+r['scrap']>0})
        row.update(mass_loss(row['기준 투입수'],row['직전3개월 폐기수'],row['최근월 투입수'],row['조회 폐기수'],active,base_start>=first,rs,context))
        row.pop('주의',None)
        row['최근월 폐기수']=row['조회 폐기수'];row['최근월 폐기율(%)']=row['최근월 발생률(%)'];row['직전3개월 폐기율(%)']=row['직전3개월 발생률(%)']
        reasons=[];types=row['신규 관찰 유형']
        if '미발생 후 발생' in types:reasons.append(f"직전3개월 투입 {row['기준 투입수']:g}개·해당 폐기 0개 → 최근월 해당 폐기 {row['조회 폐기수']:g}개")
        if '재투입' in types:reasons.append(f"과거 투입/생산 기록 있음. 전월 대응기간 투입 0개 → 최근월 {row['최근월 투입수']:g}개")
        if '과거 생산 없음' in types:reasons.append(f"보유자료 범위·선택 조건에서 과거 생산 기록 없음 → 최근월 투입 {row['최근월 투입수']:g}개")
        if '근거 부족' in types:
            why=[]
            if row['기준 투입수']<30:why.append(f"기준 투입 {row['기준 투입수']:g}<30개")
            if row['최근월 투입수']<30:why.append(f"최근 투입 {row['최근월 투입수']:g}<30개")
            if active<2:why.append(f'기준 투입 월 {active}<2개월')
            if base_start<first:why.append('기준기간 자료 미확보')
            reasons.append('비교 근거 부족: '+', '.join(why))
        row['신규 관찰 근거']=' / '.join(reasons) or '해당 없음'
    for comp in d['comparisons']:
        comp['lot_series']={}
        ca,cb=comp['compare_range'].split(' ~ ')
        periods=core.periods(ca,cb,'month')+core.periods(start,end,'month')
        for row in comp['rows']:
            key=row['제품코드'],row['부적합'];token=lookup[key];row['_evidence']=token
            trend=[]
            for period in periods:
                pa,pb=period['start'],period['end']
                rs=[r for r in bycode[key[0]] if pa<=r['date']<=pb]
                total=core.aggregate(rs)
                scrap=sum(r['scrap'] for r in items[key] if pa<=r['date']<=pb)
                trend.append(dict(period=period['key'],start=pa,end=pb,production=total['production'],input=total['input'],scrap=scrap,other_scrap=total['scrap']-scrap,rate=100*scrap/total['input'] if total['input'] else None))
            comp['lot_series'][token]=trend
    d['mass_loss_rule']='대량불량 주의는 확정 판정이 아닙니다. 통계: 기준 3개월 중 2개월 이상 투입, 기준/현재 각 30개 이상, 기준 불량·비불량 각 5개 이상, 현재 기대 불량·비불량 각 5개 이상에서 3σ 참고 상한 초과. 의견: 같은 제품×부적합의 최근월에 공백·기호를 제외한 동일 의견(8자 이상)이 서로 다른 폐기행 5건 이상·폐기 5개 이상·해당 폐기의 50% 이상을 차지할 때. 빈 의견과 단순 폐기 판정은 제외합니다.'
    return d
