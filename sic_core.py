"""Independent SiC LOT model. Never imports Si product/defect/customer rules."""
from pathlib import Path
from datetime import date,datetime
from collections import Counter,defaultdict
import io,json,hashlib,re,sqlite3,tempfile,zipfile
import openpyxl
STAGES=('증착','반제품','가공')
FILES={'증착':'증착실적.xlsx','반제품':'반제품실적.xlsx','가공':'가공실적.xlsx','폐기':'폐기이력.xlsx'}
DIMENSIONS={'stage':'공정','type':'A/C Type','group':'제품군','code':'제품코드','segment':'양산/개발','customer':'고객사','category':'부적합 유형','defect':'개별 부적합','split':'분할 전/후','rough':'Rough 전/후','axis':'축','layer':'층','cycle':'차수','tb':'Top/Bottom','graphite':'Graphite','risk':'Layer 위험','lam':'LAM 개발 상세','chamber':'TEL Chamber','batch_note':'증착 특이사항'}
KEYS={'products':'code','rough_process':'process','split_process':'process','semi_defects':'defect','mach_defects':'defect','lam_products':'code','tel_chambers':'code','batch_info':'batch','lot_info':'lot','customers':'prefix'}
def text(v):
    if v is None:return ''
    if isinstance(v,float) and v.is_integer():return str(int(v))
    return str(v).strip()
def day(v):
    if isinstance(v,(date,datetime)):return v.isoformat()[:10]
    s=text(v)
    if re.match(r'^\d{4}-\d{2}-\d{2}',s):
        try:return date.fromisoformat(s[:10]).isoformat()
        except ValueError:pass
    return ''
def proc(v):return text(v).zfill(5)
def mapping(master,table,key,value):return {x[key]:x.get(value,'') for x in master[table]}
def read_excel(blob,kind):
    wb=openpyxl.load_workbook(io.BytesIO(blob),read_only=True,data_only=True,keep_links=False)
    try:
        it=iter(wb.active.values);header=None;line=0
        for row in it:
            line+=1;names=[text(x) for x in row]
            if ('MES LOT' if kind=='폐기' else 'Lot ID') in names:header=names;break
            if line>=10:break
        required={'MES LOT','제품코드','판정결과','DRB엑셀작업용','코드','종류'} if kind=='폐기' else {'Lot ID','제품','공정 완료일','이전공정','이동공정','Ingot Lot','양산/개발'}
        if not header or not required.issubset(header):raise ValueError(f'{kind}: 필수 열 누락 {sorted(required-set(header or []))}')
        rows=[]
        for row in it:
            line+=1
            if any(v is not None for v in row):rows.append({'_row':line,**{k:text(v) for k,v in zip(header,row) if k}})
        if not rows:raise ValueError(kind+' 파일에 데이터가 없습니다.')
        return rows
    finally:wb.close()
def validate_master(master):
    for table,key in KEYS.items():
        seen=set()
        for row in master[table]:
            value=text(row.get(key))
            if not value:raise ValueError(f'{table}: {key} 빈 값')
            if not isinstance(row.get(key),str) or row[key]!=value:raise ValueError(f'{table}: {key}는 앞뒤 공백 없는 문자로 입력하세요.')
            if value in seen:raise ValueError(f'{table}: 중복 키 {value}')
            seen.add(value)
    for r in master['routes']:
        if r.get('stage') not in STAGES or not re.fullmatch(r'\d{5}',text(r.get('previous'))) or not re.fullmatch(r'\d{5}',text(r.get('next'))):raise ValueError('공정경로는 공정명과 5자리 코드를 입력하세요.')
    for r in master['targets']:
        if not 0<=float(r['percent'])<=100:raise ValueError('목표는 0~100%입니다.')
    for s in STAGES:
        bands=sorted([r for r in master['layer_bands'] if r['stage']==s],key=lambda r:float(r['min']))
        for i,r in enumerate(bands):
            if float(r['max'])<=float(r['min']) or (i and float(r['min'])<float(bands[i-1]['max'])):raise ValueError('Layer 구간 중복 또는 역전')
    for r in master['split_process']:
        if r['split'] not in ('분할전','분할후'):raise ValueError('분할 구분은 분할전/분할후로 입력하세요.')
def build(raw,master):
    validate_master(master)
    rate_reference=json.loads((Path(__file__).parent/'sic_lot_reference.json').read_text())
    products={r['code']:r for r in master['products']};customers=mapping(master,'customers','prefix','customer')
    splits=mapping(master,'split_process','process','split');rough=mapping(master,'rough_process','process','rough')
    defs={s:mapping(master,'mach_defects' if s=='가공' else 'semi_defects','defect','category') for s in STAGES}
    batches={r['batch']:r for r in master['batch_info']};lots={r['lot']:r for r in master['lot_info']}
    lam=mapping(master,'lam_products','code','detail');chamber=mapping(master,'tel_chambers','code','chamber')
    routes={(r['stage'],proc(r['previous']),proc(r['next'])) for r in master['routes']}
    records=[];excluded=[];warnings=[];source=[];join=defaultdict(list)
    for s in STAGES:
        for r in raw[s]:
            if day(r.get('공정 완료일')):join[r['Lot ID']].append(r)
    def make(r,s,scrap=False):
        lot=r.get('MES LOT' if scrap else 'Lot ID','');code=r.get('제품코드' if scrap else '제품','')
        batch=r.get('Ingot No.' if scrap else 'Ingot Lot','');p=products.get(code,{})
        info=lots.get(lot,{})
        # LOT-only enrichment. Ambiguous raw attributes remain unclassified, never a fan-out join.
        enrich={}
        if scrap:
            for key in ['축','층','차수','그라파이트 품목명']:
                vals={x.get(key) for x in join[lot] if x.get(key)}
                enrich[key]=next(iter(vals)) if len(vals)==1 else ''
        else:enrich=r
        typ=text(info.get('type')) or (batch[8] if len(batch)>8 and batch[8] in 'AC' else '미분류')
        split=(r.get('SiC 분할여부') or info.get('split') or splits.get(r.get('발생(견)공정'),'')) if scrap else ('분할후' if s=='반제품' else '')
        split=split or '미분류'
        rate=info.get('rate') if info.get('rate') is not None else rate_reference.get(lot);risk='미확인'
        if isinstance(rate,(float,int)):
            for band in master['layer_bands']:
                if band['stage']==s and float(band['min'])<=rate<float(band['max']):risk=band['risk'];break
        defect=r.get('부적합명','') if scrap else ''
        group=p.get('group') or ('소재' if s=='증착' else '반제품' if s=='반제품' else '개발품')
        segment=r.get('개발/양산(Lot Base)' if scrap else '양산/개발','') or '미분류'
        segment={'DEV(NP)':'NP','DEV(EP)':'EP'}.get(segment,segment)
        b=batches.get(batch,{})
        return dict(source=FILES['폐기' if scrap else s],row=r['_row'],date=day(r.get('DRB엑셀작업용' if scrap else '공정 완료일')),lot=lot,code=code,stage=s,kind='폐기' if scrap else '실적',type=typ,group=group,segment=segment,customer='미지정' if code.upper()=='CVD' else customers.get(code[:1].upper(),'미지정'),batch=batch,defect=defect,category=defs[s].get(defect,'미분류') if scrap else '',split=split,rough=rough.get(r.get('발생(견)공정'),'미분류') if scrap else '미분류',axis=text(info.get('axis') or enrich.get('축')) or '미확인',layer=text(info.get('layer') or enrich.get('층')) or '미확인',cycle=text(info.get('cycle') or enrich.get('차수')) or '미확인',tb=r.get('Top/Bottom') or '미확인',graphite=info.get('graphite') or enrich.get('그라파이트 품목명') or '미확인',risk=risk,rate=rate,lam=lam.get(code,'미분류'),chamber=chamber.get(code,'미분류'),batch_note=b.get('note') or '미확인',qty=None if scrap and s=='반제품' and split=='미분류' else 2 if s=='증착' or (scrap and s=='반제품' and split=='분할전') else 1,raw=r)
    for s in STAGES:
        valid=defaultdict(list)
        for r in raw[s]:
            reason=''
            if not day(r.get('공정 완료일')):reason='완료일 없음 / 집계행'
            elif not r.get('Lot ID'):reason='LOT 없음'
            elif (s,proc(r.get('이전공정')),proc(r.get('이동공정'))) not in routes:reason='기준 공정경로 외'
            if reason:excluded.append({'source':FILES[s],'row':r['_row'],'lot':r.get('Lot ID'),'reason':reason,'raw':r});continue
            valid[r['Lot ID']].append(r)
        for lot,rs in valid.items():
            ordered=sorted(rs,key=lambda r:(day(r.get('공정 완료일')),r.get('공정 완료시간',''),r['_row']))
            chosen=ordered[-1];records.append(make(chosen,s))
            for r in ordered[:-1]:excluded.append({'source':FILES[s],'row':r['_row'],'lot':lot,'reason':'동일 공정 LOT의 이전 실적','raw':r})
    seen=set()
    for r in raw['폐기']:
        reason=''
        if r.get('판정결과')!='폐기':reason='폐기 판정 외 (특채 제외)'
        elif r.get('상태')!='최종 승인':reason='최종 승인 아님'
        elif r.get('코드')!='SiC':reason='SiC 소재 외'
        elif not day(r.get('DRB엑셀작업용')) or not r.get('MES LOT'):reason='DRB일 또는 LOT 누락'
        elif r['MES LOT'] in seen:raise ValueError('폐기 LOT 중복: '+r['MES LOT']+' — 원본 중복 판정을 정리한 후 다시 업로드하세요.')
        if reason:excluded.append({'source':FILES['폐기'],'row':r['_row'],'lot':r.get('MES LOT'),'reason':reason,'raw':r});continue
        seen.add(r['MES LOT']);group=products.get(r.get('제품코드'),{}).get('group')
        s='증착' if group=='소재' or r.get('제품코드')=='CVD' else '반제품' if r.get('종류')=='기타' else '가공' if r.get('종류')=='SIC' else None
        if s is None:excluded.append({'source':FILES['폐기'],'row':r['_row'],'lot':r['MES LOT'],'reason':'공정 구분 불명','raw':r});continue
        records.append(make(r,s,True))
    for r in records:
        reason=''
        if r['stage'] in ('증착','반제품') and r['type'] not in ('A','C'):reason='A/C Type 미분류'
        if r['stage']=='반제품' and r['kind']=='폐기' and r['split']=='미분류':reason='분할 전/후 미분류'
        if r['stage']=='가공':
            if r['segment']!='양산':reason='가공 양산 외 (개발 층별 조회 가능)'
            elif r['group'] not in ('Bulk','FRTC','Si-SiC(결합품)','Si-SiC(단품)'):reason='가공 공식 제품군 외'
            elif r['kind']=='실적' and r['group']=='Si-SiC(단품)':reason='가공 공식 분모: 결합품 실적 기준 (엑셀 Graph Datasheet)'
        r['official']=not bool(reason);r['official_reason']=reason
    for k in FILES:
        rr=[r for r in records if r['source']==FILES[k]];dates=[r['date'] for r in rr]
        source.append({'파일':FILES[k],'원본 행':len(raw[k]),'유효 LOT':len(rr),'시작':min(dates) if dates else '', '최종 일자':max(dates) if dates else '', '제외 행':sum(x['source']==FILES[k] for x in excluded)})
    counts=Counter(r['official_reason'] for r in records if r['official_reason'])
    warnings.extend(f'{reason}: {n:,} LOT' for reason,n in counts.items())
    unknown=Counter(k for r in records if r['kind']=='폐기' for k in ['부적합 미분류' if r['category']=='미분류' else '', 'Layer 위험 미확인' if r['risk']=='미확인' else ''] if k)
    warnings.extend(f'{k}: {n:,} LOT' for k,n in unknown.items())
    return {'records':records,'excluded':excluded,'sources':source,'warnings':warnings}
def filtered(rows,q):
    return [r for r in rows if q['start']<=r['date']<=q['end'] and all(not q.get(k) or r[k] in q[k] for k in ('type','group','code','segment','axis','layer','cycle','tb','graphite','risk','split','rough','lam','chamber','batch_note')) and r['customer'] in q.get('customers',[]) ]
def aggregate(rows,stage=None,official=True):
    rs=[r for r in rows if (not stage or r['stage']==stage) and (not official or r['official']) and r['qty'] is not None]
    good=sum(r['qty'] for r in rs if r['kind']=='실적');bad=sum(r['qty'] for r in rs if r['kind']=='폐기');n=good+bad
    return {'production':good,'scrap':bad,'input':n,'rate':100*bad/n if n else None,'lots':len(rs)}
def total(rows):
    a={s:aggregate(rows,s) for s in STAGES};rates=[a[s]['rate'] for s in STAGES]
    if any(r is None for r in rates):return a,None,{}
    d,h,m=[r/100 for r in rates];stack={'증착':100*d*(1-h)*(1-m),'반제품':100*h*(1-m),'가공':100*m}
    return a,sum(stack.values()),stack

def charts(data,master,q,page):
    from core import chart_periods
    rows=filtered(data['records'],q);ps=chart_periods(q);charts=[]
    unrestricted=not any(q.get(k) for k in ('type','group','code','segment','axis','layer','cycle','tb','graphite','risk','split','rough','lam','chamber','batch_note')) and set(q['customers'])=={r['customer'] for r in data['records']}
    targets={(r['period'],r['metric']):float(r['percent']) for r in master['targets']}
    def goal(p,metric):return targets.get((p['key'],metric)) if unrestricted and not p['partial'] else None
    def periods_for(stage,title,subset,official=True,dimension='category'):
        if dimension=='category' and q.get('defects'):dimension='defect'
        scraps=[r for r in subset if r['kind']=='폐기' and (not official or r['official']) and r['qty'] is not None]
        selected=q.get('defects',[]);groups=q.get('categories',[])
        count=Counter()
        for r in scraps:
            if r['date']>=q['end'][:7]+'-01':count[r[dimension]]+=r['qty']
        if not count:
            for r in scraps:count[r[dimension]]+=r['qty']
        legends=(selected if dimension=='defect' else groups) or [k for k,v in count.most_common(5)]
        legends=list(dict.fromkeys(legends))+['이 외'];points=[]
        for p in ps:
            rr=[r for r in subset if p['start']<=r['date']<=p['end']];a=aggregate(rr,stage,official);bad=defaultdict(int)
            for r in rr:
                if r['kind']=='폐기' and (not official or r['official']) and r['qty'] is not None:bad[r[dimension] if r[dimension] in legends else '이 외']+=r['qty']
            points.append({**p,**a,'selected_scrap':a['scrap'],'target':goal(p,stage),'stack':{k:100*bad[k]/a['input'] if a['input'] else None for k in legends}})
        return {'title':title,'kind':'stack','legend':legends,'points':points,'comment':'분모 = 해당 모집단 실적 + 전체 폐기 환산수. 부적합 선택은 분모를 줄이지 않습니다. 미분류 포함. 증착 및 분할 전 반제품 폐기는 2개 환산.'}
    if page=='DASHBOARD':
        points=[]
        for p in ps:
            rr=[r for r in rows if p['start']<=r['date']<=p['end']];aa,rate,stack=total(rr)
            points.append({**p,'rate':rate,'stack':stack,'target':goal(p,'총 폐기율'),'production':0,'selected_scrap':0})
        charts.append({'title':'SiC 총 폐기율','kind':'stack','legend':list(STAGES),'points':points,'comment':'총 폐기율 = 1 − (1−증착 폐기율) × (1−반제품 폐기율) × (1−가공 폐기율). 누적 수량으로 재계산하며 기간별 비율을 평균하지 않습니다. 한 공정이라도 분모가 없으면 총 폐기율은 미산출입니다.'})
        for s in STAGES:charts.append(periods_for(s,s+' 폐기율',[r for r in rows if r['stage']==s]))
    else:
        stage=q.get('stage','가공');subset=[r for r in rows if r['stage']==stage]
        official=q.get('basis','공식 지표')=='공식 지표'
        if page=='층별 대시보드':
            for typ in ('A','C'):
                rr=[r for r in subset if r['type']==typ]
                charts.append(periods_for(stage,stage+' '+typ+' Type',rr,official))
            for g in sorted({r['group'] for r in subset}):
                rr=[r for r in subset if r['group']==g]
                charts.append(periods_for(stage,stage+' · '+g,rr,official))
        else:
            dim=q.get('dimension','category');charts.append(periods_for(stage,stage+' · '+DIMENSIONS[dim],subset,official,dim))
    return charts

def persist_database(data,revision):
    root=Path(tempfile.gettempdir())/'hana_sic'/revision;root.mkdir(parents=True,exist_ok=True);path=root/'sic.sqlite3'
    if not path.exists():
        tmp=root/'building.sqlite3'
        with sqlite3.connect(tmp) as db:
            db.execute('CREATE TABLE records (stage TEXT,date TEXT,lot TEXT,kind TEXT,official INTEGER,payload TEXT)')
            db.executemany('INSERT INTO records VALUES(?,?,?,?,?,?)',[(r['stage'],r['date'],r['lot'],r['kind'],r['official'],json.dumps(r,ensure_ascii=False)) for r in data['records']])
            db.execute('CREATE INDEX records_period ON records(stage,date,lot)')
            db.execute('CREATE TABLE excluded(payload TEXT)');db.executemany('INSERT INTO excluded VALUES(?)',[(json.dumps(r,ensure_ascii=False),) for r in data['excluded']])
        tmp.replace(path)
    return str(path)
