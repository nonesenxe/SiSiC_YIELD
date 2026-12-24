"""Si 폐기율 계산/Excel 수집. 원본 Excel은 읽기 전용으로 처리한다."""
from __future__ import annotations
import calendar
import hashlib
import json
import re
import sqlite3
import customers
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

GROUPS = ['CEL', 'FRTC', '대구경', '일반 RING', '기타']
SEGMENTS = ['양산', 'NP', 'EP']
SCOPE_LABELS = {'전체':'전체','양산':'양산','개발':'개발(EP+NP)','EP':'개발(EP)','NP':'개발(NP)'}
LEVELS = ['T1', 'T2', 'T3', 'T4', 'DISK', 'Parts', 'Ring', 'Wafer', '미등록']

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

class CachedConnection(sqlite3.Connection):
    pass

def connect(path):
    db = sqlite3.connect(path, timeout=30, factory=CachedConnection)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA journal_mode=WAL')
    return db

def schema(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS segment_history(code TEXT NOT NULL, effective_date TEXT NOT NULL,
      segment TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(code,effective_date));
    CREATE TABLE IF NOT EXISTS scrap_context(source TEXT, source_row INTEGER, discovery_process TEXT,
      equipment TEXT, cause_process TEXT, presumed_cause TEXT, opinion TEXT, PRIMARY KEY(source,source_row));
    CREATE TABLE IF NOT EXISTS fact_categories(source TEXT, source_row INTEGER, category TEXT, PRIMARY KEY(source,source_row));
    CREATE TABLE IF NOT EXISTS category_sources(source TEXT PRIMARY KEY, sha256 TEXT);
    CREATE TABLE IF NOT EXISTS products(code TEXT PRIMARY KEY, name TEXT NOT NULL, product_group TEXT NOT NULL,
      difficulty TEXT NOT NULL, evidence TEXT NOT NULL, review TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS defects(name TEXT PRIMARY KEY, defect_group TEXT NOT NULL, category TEXT NOT NULL,
      version INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS product_details(code TEXT PRIMARY KEY, detail TEXT NOT NULL, evidence TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, date TEXT NOT NULL, occurrence TEXT NOT NULL,
      code TEXT NOT NULL, segment TEXT NOT NULL, production REAL NOT NULL, scrap REAL NOT NULL,
      defect TEXT NOT NULL, source TEXT NOT NULL, source_row INTEGER NOT NULL, lot TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS fact_dates ON facts(date,segment,code);
    CREATE TABLE IF NOT EXISTS sources(name TEXT PRIMARY KEY, kind TEXT, start TEXT, end TEXT,
      rows INTEGER, quantity REAL, sha256 TEXT);
    CREATE TABLE IF NOT EXISTS issues(id INTEGER PRIMARY KEY, source TEXT, source_row INTEGER, issue TEXT, detail TEXT);
    CREATE TABLE IF NOT EXISTS targets(period TEXT NOT NULL, scope TEXT NOT NULL, product_group TEXT NOT NULL,
      value REAL NOT NULL CHECK(value>=0 AND value<=100), version INTEGER NOT NULL DEFAULT 1,
      PRIMARY KEY(period,scope,product_group));
    CREATE TABLE IF NOT EXISTS target_classes(period TEXT NOT NULL, scope TEXT NOT NULL, product_group TEXT NOT NULL,
      difficulty TEXT NOT NULL, value REAL NOT NULL CHECK(value>=0 AND value<=100), version INTEGER NOT NULL DEFAULT 1,
      PRIMARY KEY(period,scope,product_group,difficulty));
    CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL,
      entity TEXT NOT NULL, item TEXT NOT NULL, before_json TEXT, after_json TEXT, reason TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, salt TEXT, password_hash TEXT,
      role TEXT NOT NULL CHECK(role IN ('admin','editor','viewer')));
    ''')
    if 'decision_opinion' not in {r[1] for r in db.execute('PRAGMA table_info(scrap_context)')}:
        db.execute("ALTER TABLE scrap_context ADD COLUMN decision_opinion TEXT NOT NULL DEFAULT ''")
    if 'defect_location' not in {r[1] for r in db.execute('PRAGMA table_info(scrap_context)')}:
        db.execute("ALTER TABLE scrap_context ADD COLUMN defect_location TEXT NOT NULL DEFAULT ''")
    db.executescript('CREATE TABLE IF NOT EXISTS product_customers(code TEXT PRIMARY KEY, customer TEXT NOT NULL); CREATE TABLE IF NOT EXISTS fact_customers(source TEXT, source_row INTEGER, customer TEXT NOT NULL, PRIMARY KEY(source,source_row));')
    db.commit()

def audit(db, actor, entity, key, before, after, reason):
    db.execute('INSERT INTO audit(at,actor,entity,item,before_json,after_json,reason) VALUES(?,?,?,?,?,?,?)',
      (now(), actor, entity, key, json.dumps(before,ensure_ascii=False), json.dumps(after,ensure_ascii=False), reason))

def txt(v):
    return '' if v is None else str(v).strip()

def segment(v):
    s = txt(v).upper().replace(' ', '')
    if s in ('PROD', '양산'): return '양산'
    if s in ('NP', 'DEV(NP)'): return 'NP'
    if s in ('EP', 'DEV(EP)'): return 'EP'
    raise ValueError(f'알 수 없는 개발/양산 값: {v}')

def parse_date(v):
    if isinstance(v, datetime): return v.date().isoformat()
    if isinstance(v, date): return v.isoformat()
    return date.fromisoformat(txt(v)[:10]).isoformat()

def drb_date(a):
    c=txt(a.get('DRB'));d=txt(a.get('DRB엑셀작업용'))
    cd=parse_date(c) if c else None;dd=parse_date(d) if d else None
    if cd and dd and cd!=dd:raise ValueError(f'DRB C열({cd})과 D열({dd}) 날짜 불일치')
    if not (dd or cd):raise ValueError('DRB C/D열 날짜가 모두 비어 있습니다.')
    return dd or cd

def excel_rows(path):
    import openpyxl
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheet = book.worksheets[0]
    sheet.reset_dimensions()  # MES export incorrectly declares A1:A1.
    try:
        yield from enumerate(sheet.values, 1)
    finally:
        book.close()

def import_files(db, folder, actor='system'):
    """Transactional full-year replacement. User-edited mappings/targets remain intact."""
    folder = Path(folder)
    prod_files = sorted(folder.glob('*년 생산실적.xlsx'))
    scrap_files = sorted(folder.glob('*년 폐기현황.xlsx'))
    if not prod_files or not scrap_files: raise ValueError('연도별 생산실적/폐기현황 파일이 필요합니다.')
    def years(paths): return {re.search(r'(\d{2,4})년', p.name).group(1) for p in paths}
    if years(prod_files) != years(scrap_files): raise ValueError('생산/폐기 파일의 연도 쌍이 일치하지 않습니다.')
    master_file = folder / '기준정보 및 그래프의 예시.xlsx'
    shape_map = {x.upper(): x for x in GROUPS}
    master = {}
    defect_map = {}
    last_group = ''
    for n, row in excel_rows(master_file):
        r = list(row) + [None]*16
        if n <= 2: continue
        if txt(r[1]) in GROUPS: last_group = txt(r[1])
        if txt(r[2]) and last_group: shape_map[txt(r[2]).upper()] = last_group
        if txt(r[4]) and txt(r[10]).upper() == 'SI':
            code = txt(r[4]); group = shape_map.get(txt(r[5]).upper(), '미분류')
            level = txt(r[6]) if txt(r[6]) in LEVELS else '미등록'
            if code in master and master[code][:2] != (group,level):
                raise ValueError(f'기준정보 제품코드 중복 충돌: {code}')
            master[code] = (group, level)
        if txt(r[13]): defect_map[txt(r[13])] = (txt(r[14]) or txt(r[12]) or '미분류', txt(r[15]))
    facts, source_records, issues = [], [], []
    candidates, names, shapes = defaultdict(list), {}, defaultdict(set)
    production_segments = defaultdict(set)
    for p in prod_files:
        headers = None; daily = []; count = 0; quantity = 0
        for n, r in excel_rows(p):
            if '제품' in r and '합계' in r:
                headers = list(r)
                daily = [(i,parse_date(v)) for i,v in enumerate(r) if re.fullmatch(r'\d{4}-\d{2}-\d{2}',txt(v))]
                continue
            if headers is None or not daily or len(r)<6 or txt(r[1]) in ('', '제품'): continue
            code = txt(r[1])
            if not re.fullmatch(r'[A-Za-z0-9]+-[A-Za-z0-9]+',code):
                if txt(r[0]) in ('합계','총계') or code.upper() in ('합계','총계','SUM','TOTAL'): continue
                raise ValueError(f'{p.name}:{n} 제품코드 형식 확인 필요: {code}')
            seg = segment(r[3]); names[code] = txt(r[2]); shapes[code].add(txt(r[0]))
            production_segments[code].add(seg)
            row_total = 0
            for i,d in daily:
                v = r[i] if i<len(r) else None
                q = 0 if v is None or txt(v)=='' else float(v)
                if q<0 or q!=int(q): raise ValueError(f'{p.name}:{n} 비정상 수량 {q}')
                row_total += q
                if q:
                    facts.append((d,d,code,seg,q,0,'',p.name,n,''))
            expected = float(r[5] or 0)
            if abs(row_total-expected)>1e-8: raise ValueError(f'{p.name}:{n} 합계({expected})와 일자합({row_total}) 불일치')
            count += 1; quantity += row_total
        if not daily or not count: raise ValueError(f'{p.name}에서 생산 데이터를 찾을 수 없습니다.')
        source_records.append((p.name,'생산',min(d for _,d in daily),max(d for _,d in daily),count,quantity,hashlib.sha256(p.read_bytes()).hexdigest()))
    lots = {}
    for p in scrap_files:
        rows = iter(excel_rows(p)); _, head = next(rows); count=0; dates=[]
        for n, r in rows:
            if not any(v is not None for v in r): continue
            a = dict(zip(head,r))
            if txt(a.get('코드')).upper() != 'SI' or txt(a.get('판정결과'))!='폐기':
                issues.append((p.name,n,'대상 제외','Si / 폐기 판정 외 행')); continue
            d = drb_date(a); occurrence = parse_date(a['발생일엑셀작업용']) if txt(a.get('발생일엑셀작업용')) else d
            code = txt(a['제품코드']); seg = segment(a['개발/양산(Lot Base)'])
            defect = txt(a['부적합명']) or '미등록'; lot=txt(a['MES LOT'])
            names.setdefault(code,txt(a['제품명'])); production_segments[code].add(seg)
            raw_group = txt(a.get('형상(상세)')) or txt(a.get('구분'))
            group = shape_map.get(raw_group.upper(), shape_map.get(txt(a.get('구분')).upper(),'미분류'))
            candidates[code].append((d,group,raw_group))
            if lot and lot in lots:
                issues.append((p.name,n,'동일 LOT 중복 의심',f'{lot} / 이전 {lots[lot]} / 원본 행수 기준으로 모두 포함'))
            if lot: lots[lot]=f'{p.name}:{n}'
            facts.append((d,occurrence,code,seg,0,1,defect,p.name,n,lot)); count+=1; dates.append(d)
        if not count: raise ValueError(f'{p.name}에 유효 폐기자료가 없습니다.')
        source_records.append((p.name,'폐기',min(dates),max(dates),count,count,hashlib.sha256(p.read_bytes()).hexdigest()))
    db.execute('BEGIN IMMEDIATE')
    try:
        old_count=db.execute('SELECT COUNT(*) FROM facts').fetchone()[0]
        db.execute('DELETE FROM facts'); db.execute('DELETE FROM sources'); db.execute('DELETE FROM issues')
        db.executemany('INSERT INTO facts(date,occurrence,code,segment,production,scrap,defect,source,source_row,lot) VALUES(?,?,?,?,?,?,?,?,?,?)',facts)
        db.executemany('INSERT INTO sources VALUES(?,?,?,?,?,?,?)',source_records)
        db.executemany('INSERT INTO issues(source,source_row,issue,detail) VALUES(?,?,?,?)',issues)
        for code in sorted(set(names)|set(master)):
            base,level=master.get(code,('미분류','미등록'))
            evidence='기준정보'; review=[]; group=base
            valid = sorted(x for x in candidates.get(code,[]) if x[1] in GROUPS)
            if valid:
                latest=valid[-1]; group=latest[1]; evidence=f'폐기현황 최근 승인일 {latest[0]} / {latest[2]}'
                if base in GROUPS and base!=group: review.append(f'기준정보 {base} → {group}')
                if len(set(x[1] for x in valid))>1: review.append('폐기현황 분류 충돌: 최신 승인일 채택')
            elif group=='미분류':
                mapped={shape_map.get(x.upper()) for x in shapes[code]}-{None}
                if len(mapped)==1: group=mapped.pop(); evidence='생산 제품형상 매핑'
            if group=='미분류': review.append('제품군 확인 필요')
            if level=='미등록' and '양산' in production_segments[code]: review.append('양산 난이도 미등록')
            new={'code':code,'name':names.get(code,''),'product_group':group,'difficulty':level,'evidence':evidence,'review':' / '.join(review)}
            old=db.execute('SELECT * FROM products WHERE code=?',(code,)).fetchone()
            if old is None:
                db.execute('INSERT INTO products(code,name,product_group,difficulty,evidence,review) VALUES(:code,:name,:product_group,:difficulty,:evidence,:review)',new)
                audit(db,actor,'products',code,None,new,'초기 자동 분류')
            elif old['version']==1 and any(old[k]!=new[k] for k in new):
                db.execute('UPDATE products SET name=:name,product_group=:product_group,difficulty=:difficulty,evidence=:evidence,review=:review WHERE code=:code',new)
                audit(db,actor,'products',code,dict(old),new,'원본 재수집 자동 분류')
        all_defects={f[6] for f in facts if f[5]}
        for name in sorted(all_defects|set(defect_map)):
            dg,cat=defect_map.get(name,('미분류',''))
            if db.execute('SELECT 1 FROM defects WHERE name=?',(name,)).fetchone() is None:
                db.execute('INSERT INTO defects(name,defect_group,category) VALUES(?,?,?)',(name,dg,cat))
                audit(db,actor,'defects',name,None,{'defect_group':dg,'category':cat},'초기 자동 분류')
        audit(db,actor,'import','all',{'facts':old_count},{'facts':len(facts),'sources':source_records},'연도별 파일 재수집; 수정 기준정보 보존')
        db.commit()
    except Exception:
        db.rollback(); raise
    return {'facts':len(facts),'production':sum(f[4] for f in facts),'scrap':sum(f[5] for f in facts),'issues':len(issues)}

def migrate_classes(db, folder):
    """Restore explicit source Classes in old automatically generated mappings only."""
    source=Path(folder)/'기준정보 및 그래프의 예시.xlsx'
    if not source.exists():return
    with db:
        for n,r in excel_rows(source):
            if n<=2 or len(r)<11 or txt(r[10])!='Si' or txt(r[6]) not in LEVELS[:-1]:continue
            old=db.execute('SELECT * FROM products WHERE code=?',(txt(r[4]),)).fetchone()
            if old and old['difficulty']=='미등록' and old['version']==1:
                review=old['review'].replace('양산 난이도 미등록','').strip(' /')
                db.execute('UPDATE products SET difficulty=?,review=?,version=version+1 WHERE code=?',(txt(r[6]),review,old['code']))
                after=dict(db.execute('SELECT * FROM products WHERE code=?',(old['code'],)).fetchone())
                audit(db,'system','products',old['code'],dict(old),after,'엑셀 원본 Class 복원')

def sync_details(db,folder,force=False):
    if not force and db.execute('SELECT COUNT(*) FROM product_details').fetchone()[0]:return
    folder=Path(folder);found={}
    for p in sorted(folder.glob('*년 폐기현황.xlsx')):
        rows=iter(excel_rows(p));_,head=next(rows)
        for n,r in rows:
            a=dict(zip(head,r))
            if txt(a.get('코드'))!='Si':continue
            code=txt(a.get('제품코드'));detail=txt(a.get('형상(상세)')) or txt(a.get('구분'))
            if not code or detail in ('','N/A','Si-SiC'):continue
            stamp=txt(a.get('DRB엑셀작업용'))
            if code not in found or stamp>=found[code][0]:found[code]=(stamp,detail,p.name+':'+str(n))
    source=folder/'기준정보 및 그래프의 예시.xlsx'
    if source.exists():
        for n,r in excel_rows(source):
            if n>2 and len(r)>10 and txt(r[10])=='Si' and txt(r[4]) not in found:
                found[txt(r[4])]=('',txt(r[5]) or '미등록','제품 기준정보')
    with db:
        for row in db.execute('SELECT code FROM products').fetchall():
            code=row['code'];_,detail,evidence=found.get(code,('','미등록','상세형상 근거 없음'))
            old=db.execute('SELECT * FROM product_details WHERE code=?',(code,)).fetchone()
            if old and (old['evidence']=='엑셀 업로드' or (old['detail']==detail and old['evidence']==evidence)):continue
            db.execute('INSERT INTO product_details VALUES(?,?,?) ON CONFLICT(code) DO UPDATE SET detail=excluded.detail,evidence=excluded.evidence',(code,detail,evidence))
            audit(db,'system','product_details',code,dict(old) if old else None,{'detail':detail,'evidence':evidence},'원본 상세형상 동기화')

def sync_categories(db,folder):
    """Derive row classifications from unchanged source files; preserve edited masters."""
    for src in db.execute("SELECT name,sha256 FROM sources WHERE kind='폐기'").fetchall():
        old=db.execute('SELECT sha256 FROM category_sources WHERE source=?',(src['name'],)).fetchone()
        if old and old[0]==src['sha256']:continue
        path=Path(folder)/src['name']
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest()!=src['sha256']:continue
        it=iter(excel_rows(path));_,head=next(it);idx=list(head).index('부적합 구분') if '부적합 구분' in head else None
        vals=[(src['name'],n,txt(row[idx]) or '미등록') for n,row in it] if idx is not None else []
        with db:
            db.execute('DELETE FROM fact_categories WHERE source=?',(src['name'],))
            db.executemany('INSERT INTO fact_categories VALUES(?,?,?)',vals)
            db.execute('INSERT OR REPLACE INTO category_sources VALUES(?,?)',(src['name'],src['sha256']))

def eligible(r):
    return r.get('category_selected',True)

def resolve_defect_filters(db,q):
    """Union of parents; an empty child set means all children of that parent."""
    filters=q.get('defect_filters',{})
    if not filters:return q
    q=dict(q);valid=[dict(r) for r in db.execute('SELECT name,defect_group FROM defects')]
    raw=q.get('defect_mode')=='raw' or any(bool(v) for v in filters.values())
    if raw:
        selected_names=[r['name'] for r in valid if r['defect_group'] in filters and (not filters[r['defect_group']] or r['name'] in filters[r['defect_group']])]
        q.update(defect_mode='raw',defects=selected_names or ['__NO_MATCH__'])
    else:q.update(defect_mode='group',defects=list(filters))
    return q

def weeknum(d):
    if isinstance(d,str): d=date.fromisoformat(d)
    first=date(d.year,1,1)
    return ((d-first).days+(first.weekday()+1)%7)//7+1

def month_shift(d,n):
    v=d.year*12+d.month-1+n; y,m=divmod(v,12)
    return date(y,m+1,1)

def periods(start,end,grain,counts=None):
    start=date.fromisoformat(start); end=date.fromisoformat(end)
    out=[]
    if grain=='year':
        for y in range(start.year,end.year+1):
            a=date(y,1,1); b=date(y,12,31)
            out.append((f'{y}',f'Y{y%100:02d}'+('(YTD)' if y==end.year and end<b else ''),a,b))
    elif grain in ('quarter','month'):
        step=3 if grain=='quarter' else 1
        a=date(start.year,((start.month-1)//3)*3+1 if step==3 else start.month,1)
        while a<=end:
            b=month_shift(a,step)-timedelta(days=1)
            key=f'{a.year}-Q{(a.month-1)//3+1}' if step==3 else a.strftime('%Y-%m')
            label=(f'Q{(a.month-1)//3+1}'+('(QTD)' if end<b else '')) if step==3 else (f'M{a.month:02d}'+('(MTD)' if end<b else ''))
            out.append((key,label,a,b));a=b+timedelta(days=1)
    elif grain=='week':
        a=start-timedelta(days=(start.weekday()+1)%7)
        a=max(a,date(start.year,1,1))
        while a<=end:
            b=min(a+timedelta(days=6-(a.weekday()+1)%7),date(a.year,12,31))
            out.append((f'{a.year}-W{weeknum(a):02d}',f'WW{weeknum(a):02d}',a,b));a=b+timedelta(days=1)
    else: raise ValueError('잘못된 기간 단위')
    if counts: out=out[-int(counts):]
    return [{'key':k,'label':l,'start':max(a,start).isoformat(),'end':min(b,end).isoformat(),'grain':grain,
             'partial':a<start or b>end} for k,l,a,b in out]

def scope_segments(scope):
    if scope=='전체': return SEGMENTS
    if scope=='개발': return ['NP','EP']
    if scope in SEGMENTS: return [scope]
    raise ValueError('구분 값 오류')

def analysis_code(row):
    return row.get('analysis_code') or (row['code']+' ['+row['segment']+']')

def raw_code(label):
    return re.sub(r' \[(?:양산|NP|EP)\]$','',label)

def dimension_value(row,field):
    return analysis_code(row) if field=='code' else row[field]

def duplicate_lots(db):
    groups=defaultdict(list)
    for r in db.execute("SELECT * FROM facts WHERE scrap>0 AND UPPER(TRIM(code)) NOT LIKE 'H%' AND TRIM(lot)<>'' ORDER BY lot,source,source_row"):
        groups[txt(r['lot']).upper()].append(dict(r))
    out=[]
    for lot,rs in groups.items():
        if len(rs)<2:continue
        for r in rs:out.append({'LOT':lot,'중복 행수':len(rs),'제품코드':r['code'],'양산/NP/EP':r['segment'],'집계일':r['date'],'부적합':r['defect'],'폐기수':r['scrap'],'원본파일':r['source'],'원본행':r['source_row']})
    return out

def selected(db,q,scope=None,group=None,start=None,end=None):
    where=['f.date>=?','f.date<=?',"UPPER(TRIM(f.code)) NOT LIKE 'H%'"];args=[start or q['start'],end or q['end']]
    segs=scope_segments(scope or q.get('scope','전체'))
    if q.get('scopes') and scope is None:segs=sorted({seg for v in q['scopes'] for seg in scope_segments(v)})
    where.append('f.segment IN ('+','.join('?' for _ in segs)+')');args+=segs
    group_sql="CASE WHEN p.product_group IN ('CEL','FRTC','대구경','일반 RING','기타') THEN p.product_group ELSE '미분류' END"
    level_sql="COALESCE(NULLIF(p.difficulty,''),'미등록')"
    for field,values in [(group_sql,[group] if group else q.get('groups',[])),(level_sql,q.get('levels',[])),('f.code',q.get('codes',[]))]:
        if values:where.append(field+' IN ('+','.join('?' for _ in values)+')');args+=values
    for parent,children in q.get('detail_filters',{}).items():
        if children:
            where.append('('+group_sql+"<>? OR COALESCE(pd.detail,'미등록') IN ("+','.join('?' for _ in children)+'))');args += [parent]+children
    customer_sql=customers.sql()
    if 'customers' in q and not q['customers'] and q.get('customer_filter_active'):
        where.append('0=1')
    if q.get('customers'):
        where.append(customer_sql+' IN ('+','.join('?' for _ in q['customers'])+')');args+=q['customers']
    sql='SELECT f.*, '+customer_sql+' AS customer, '+group_sql+' AS product_group, '+level_sql+" AS difficulty, COALESCE(p.name,f.code) AS product_name, COALESCE(fc.category,'미등록') AS scrap_category, COALESCE(pd.detail,'미등록') AS product_detail, COALESCE(d.defect_group,'미분류') AS defect_group FROM facts f LEFT JOIN products p ON p.code=f.code LEFT JOIN fact_categories fc ON fc.source=f.source AND fc.source_row=f.source_row LEFT JOIN product_details pd ON pd.code=f.code LEFT JOIN defects d ON d.name=f.defect WHERE "+' AND '.join(where)
    key=(sql,tuple(args),tuple(q.get('scrap_categories') or []),db.total_changes)
    cache=getattr(db,'selection_cache',{})
    if key in cache:return [dict(r) for r in cache[key]]
    result=[dict(r,source_segment=r['segment'],analysis_code=r['code']+' ['+r['segment']+']',category_selected=not q.get('scrap_categories') or r['scrap_category'] in q['scrap_categories']) for r in db.execute(sql,args)]
    if len(cache)>=96:cache.clear()
    cache[key]=result;db.selection_cache=cache
    return [dict(r) for r in result]

def aggregate(rows,defects=None,mode='group'):
    production=sum(r['production'] for r in rows); scrap=sum(r['scrap'] for r in rows)
    num=sum(r['scrap'] for r in rows if eligible(r) and (not defects or r['defect_group' if mode=='group' else 'defect'] in defects))
    den=production+scrap
    return {'production':production,'scrap':scrap,'selected_scrap':num,'input':den,'rate':100*num/den if den else None}

def get_target(db,p,scope,groups,q):
    # Show only an exact population target, never an averaged or inherited target.
    if p['grain']=='week' or (q.get('customer_filter_active') and not q.get('customers_all')) or (q.get('customers') and not q.get('customers_all')) or q.get('codes') or q.get('defects') or q.get('scrap_categories') or any(q.get('detail_filters',{}).values()):return None
    if len(groups)>1:return None
    group=groups[0] if groups else '전체';levels=q.get('levels') or []
    if len(levels)>1:return None
    if levels:
        r=db.execute('SELECT value FROM target_classes WHERE period=? AND scope=? AND product_group=? AND difficulty=?',(p['key'],scope,group,levels[0])).fetchone()
    else:r=db.execute('SELECT value FROM targets WHERE period=? AND scope=? AND product_group=?',(p['key'],scope,group)).fetchone()
    return r[0] if r else None

def series(db,rows,ps,q,scope,groups,stack=False):
    field='defect_group' if q.get('defect_mode','group')=='group' else 'defect'
    chosen=q.get('defects',[])
    eligible=[r for r in rows if r['scrap'] and (not chosen or r[field] in chosen)]
    rank=Counter()
    for r in eligible:rank[r[field]]+=r['scrap']
    top=[x for x,_ in rank.most_common(5)]
    result=[]
    for p in ps:
        rs=[r for r in rows if p['start']<=r['date']<=p['end']]
        a=aggregate(rs,chosen,q.get('defect_mode','group')); parts=Counter()
        if stack:
            for r in rs:
                if r['scrap'] and (not chosen or r[field] in chosen):parts[r[field] if r[field] in top else '이 외']+=r['scrap']
        result.append(dict(p,**a,target=get_target(db,p,scope,groups,q),stack={k:100*v/a['input'] if a['input'] else None for k,v in parts.items()}))
    return {'points':result,'kind':'stack' if stack else 'line','legend':(top+(['이 외'] if len(rank)>5 else [])) if stack else []}

def monthly_notes(db,q,ps,scope,group=None):
    months=[p for p in ps if p['grain']=='month']
    if not months:return []
    start=month_shift(date.fromisoformat(months[0]['start']),-1).isoformat()
    rows=selected(db,q,scope,group,start=start,end=months[-1]['end'])
    earliest=db.execute("SELECT MIN(start) FROM sources WHERE kind='생산'").fetchone()[0]
    field='defect_group' if q.get('defect_mode','group')=='group' else 'defect'
    chosen=q.get('defects',[]);notes=[]
    for p in months:
        current=date.fromisoformat(p['start']);previous=month_shift(current,-1)
        last=calendar.monthrange(previous.year,previous.month)[1]
        b0=previous.replace(day=min(current.day,last)).isoformat()
        b1=previous.replace(day=min(date.fromisoformat(p['end']).day,last)).isoformat()
        # Full months compare full prior months, including differing day counts.
        if not p['partial']:b1=previous.replace(day=last).isoformat()
        before=[r for r in rows if b0<=r['date']<=b1];after=[r for r in rows if p['start']<=r['date']<=p['end']]
        x=aggregate(before,chosen,q.get('defect_mode','group'));y=aggregate(after,chosen,q.get('defect_mode','group'))
        if b0<earliest or not x['input'] or not y['input']:
            notes.append({'month':p['label'],'text':'전월 또는 당월 비교 자료/투입수 부족으로 증감 해석 미산출.'});continue
        text=f"폐기율 {y['rate']-x['rate']:+.2f}%p, 폐기수 {y['selected_scrap']-x['selected_scrap']:+,.0f}건 ({x['selected_scrap']:,.0f}→{y['selected_scrap']:,.0f})."
        if p['partial']:text+=f' 부분기간 비교: {b0}~{b1} 대비.'
        for field_key,label in [('product_group','제품군'),(field,'부적합')]:
            buckets=[defaultdict(lambda:[0,0]) for _ in range(2)]
            for j,rs in enumerate([before,after]):
                for r in rs:
                    v=buckets[j][r[field_key]];v[0]+=r['production']+r['scrap']
                    if not chosen or r[field] in chosen:v[1]+=r['scrap']
            impacts=[]
            for k in set(buckets[0])|set(buckets[1]):
                if not k:continue
                a=buckets[0][k];b=buckets[1][k];impact=100*(b[1]/y['input']-a[1]/x['input'])
                impacts.append((impact,k,a,b))
            increases=sorted([v for v in impacts if v[0]>1e-10],reverse=True)
            if increases:
                impact,k,a,b=increases[0];text+=f" {label} 상승기여 최대: {k} {impact:+.2f}%p, 폐기 {a[1]:,.0f}→{b[1]:,.0f}건."
                if field_key=='product_group' and a[0] and b[0]:text+=f" 해당 군 폐기율 {100*a[1]/a[0]:.2f}→{100*b[1]/b[0]:.2f}%."
            elif label=='부적합':text+=' 상승기여 부적합 없음.'
        text+=' 수치상 기여이며 원인 확정은 아닙니다.'
        notes.append({'month':p['label'],'text':text})
    return notes

def stratified_series(db,rows,ps,q,scope,group):
    field='defect_group' if q.get('defect_mode','group')=='group' else 'defect'
    cutoff=db.execute("SELECT MAX(end) FROM sources WHERE kind='생산'").fetchone()[0]
    ranking_end=min(q['end'],cutoff);ranking_start=max(q['start'],ranking_end[:7]+'-01')
    if q.get('worst_start') or q.get('worst_end'):
        ranking_start=q.get('worst_start','');ranking_end=q.get('worst_end','')
        if not ranking_start or not ranking_end or date.fromisoformat(ranking_start)>date.fromisoformat(ranking_end):raise ValueError('WORST 기준 시작·종료일을 확인하세요.')
    ranking_rows=selected(db,q,None if q.get('scopes') else scope,None if group=='전체' else group,start=ranking_start,end=ranking_end)
    rank=Counter()
    for r in ranking_rows:
        if ranking_start<=r['date']<=ranking_end and r['scrap'] and eligible(r) and (not q.get('defects') or r[field] in q['defects']):rank[r[field]]+=r['scrap']
    manual=q.get('stack_mode')=='selected'
    top=list(dict.fromkeys(q.get('stack_items',[]))) if manual else [k for k,v in sorted(rank.items(),key=lambda x:(-x[1],x[0]))[:5]]
    if manual and not top:raise ValueError('선택 부적합 + 이 외 모드에서는 항목을 하나 이상 선택하세요.')
    clean=dict(q,defects=[]);points=[]
    for p in ps:
        rs=[r for r in rows if p['start']<=r['date']<=p['end']];a=aggregate(rs);parts=Counter()
        for r in rs:
            if r['scrap'] and eligible(r):parts[r[field] if r[field] in top else '이 외']+=r['scrap']
        points.append(dict(p,**a,target=get_target(db,p,scope,[group],clean),stack={k:100*v/a['input'] if a['input'] else None for k,v in parts.items()}))
    detail_start=ranking_start if q.get('detail_period','latest')=='latest' else q['start']
    detail_end=ranking_end if q.get('detail_period','latest')=='latest' else q['end']
    ds=[r for r in rows if detail_start<=r['date']<=detail_end];totals=defaultdict(lambda:[0,0]);counts=Counter();raw=defaultdict(set)
    for r in ds:
        totals[analysis_code(r)][0]+=r['production'];totals[analysis_code(r)][1]+=r['scrap']
        if r['scrap']:counts[(analysis_code(r),r[field])]+=r['scrap'];raw[(analysis_code(r),r[field])].add(r['defect'])
    details=[]
    for (code,defect),n in sorted(counts.items(),key=lambda x:(-x[1],x[0])):
        prod,scrap=totals[code];den=prod+scrap
        details.append({'제품코드':code,'부적합':defect,'개별항목':', '.join(sorted(raw[(code,defect)])),'차트구분':defect if defect in top else '이 외','생산실적':prod,'전체 폐기수':scrap,'해당 폐기수':n,'분모':den,'발생률(%)':100*n/den if den else None})
    import chart_analysis
    extras=chart_analysis.stack_tables(db,q,scope,group,top+(['이 외'] if '이 외' not in top else [])) if q.get('chart_tables') else {}
    if q.get('chart_tables'):
        import diagnostics
        dq=dict(q,scope=scope or '전체',groups=[group] if group!='전체' else q.get('groups',[]),defects=[],defect_filters={})
        extras['diagnostic']=diagnostics.analyze(db,dq)
        extras['layer_report']=True
    return dict(extras,**{'points':points,'kind':'stack','legend':top+(['이 외'] if '이 외' not in top else []),'ranking_month':ranking_end[:7],'ranking_range':ranking_start+' ~ '+ranking_end,
      'details':details,'detail_range':f'{detail_start} ~ {detail_end}',
      'monthly_notes':monthly_notes(db,clean,ps,scope,group)})

def metadata(db):
    sources=[dict(r) for r in db.execute('SELECT * FROM sources ORDER BY name')]
    prod=[r for r in sources if r['kind']=='생산']
    products=[dict(r) for r in db.execute("SELECT p.*,COALESCE(pd.detail,'미등록') AS detail FROM products p LEFT JOIN product_details pd ON pd.code=p.code ORDER BY p.code")]
    known={r['code'] for r in products}
    for r in db.execute("SELECT DISTINCT code FROM facts WHERE UPPER(TRIM(code)) NOT LIKE 'H%' ORDER BY code"):
        if r['code'] not in known:products.append(dict(code=r['code'],name=r['code'],product_group='미분류',difficulty='미등록',detail='미등록',evidence='원본 실적 · 기준정보 미등록',review='제품군 등록 필요',version=0))
    products=[r for r in products if not r['code'].strip().upper().startswith('H')]
    import transitions
    products=transitions.enrich(db,products,max(r['end'] for r in prod))
    for r in products:
        r['customer_prefix']=r['code'].strip()[:1].upper();r['customers']=[customers.customer(r['code'])];r['customer']=r['customers'][0]
    customer_options=list(customers.MAPPING.values())+(['미등록'] if any(r['customer']=='미등록' for r in products) else [])
    return {'customers':customer_options,'customer_mapping':customers.MAPPING,'customer_policy':'product_prefix', 'duplicate_lots':duplicate_lots(db),'segment_policy':'source','segment_history':[dict(r) for r in db.execute('SELECT * FROM segment_history ORDER BY code,effective_date')],'start':min(r['start'] for r in prod),'end':max(r['end'] for r in prod),'sources':sources,
      'groups':GROUPS+['미분류'],'levels':LEVELS,'products':products,
      'defects':[dict(r) for r in db.execute('SELECT * FROM defects ORDER BY name')],
      'issues':[dict(r) for r in db.execute('SELECT * FROM issues')],
      'review_count':sum(bool(r['review']) for r in products),
      'targets':[dict(r,difficulty='전체') for r in db.execute('SELECT * FROM targets ORDER BY period,scope,product_group')]+[dict(r) for r in db.execute('SELECT * FROM target_classes ORDER BY period,scope,product_group,difficulty')]}

def chart_periods(q,weekly=False):
    if q.get('grain','mixed')!='mixed':
        count=q.get({'year':'years','quarter':'quarters','month':'months','week':'weeks'}[q['grain']]) if q.get('period_config') else None
        return [] if count is not None and int(count)<=0 else periods(q['start'],q['end'],q['grain'],count)
    specs=[('year',int(q.get('years',3))),('quarter',int(q.get('quarters',3))),('month',int(q.get('months',3)))]
    if weekly or (q.get('period_config') and int(q.get('weeks',0))>0):specs.append(('week',int(q.get('weeks',4))))
    return [p for grain,count in specs if count>0 for p in periods(q['start'],q['end'],grain,count)]

def commentary(points):
    ps=[p for p in points if p['grain']=='month' and p['rate'] is not None]
    if len(ps)<2:ps=[p for p in points if p['rate'] is not None]
    if not ps:return '해당 조건의 투입수(생산+폐기)가 없어 폐기율을 계산할 수 없습니다.'
    p=ps[-1]; out=f"{p['label']} 폐기율 {p['rate']:.2f}%, 생산 {p['production']:,.0f}, 폐기 {p['selected_scrap']:,.0f}."
    if len(ps)>1:
        prior=ps[-2];out+=f" 직전 표시기간 대비 {p['rate']-prior['rate']:+.2f}%p."
    if p['stack']:
        k=max(p['stack'],key=p['stack'].get);out+=f" 최대 구성항목은 {k} ({p['stack'][k]:.2f}%p)."
    if p['target'] is not None:out+=f" 목표 대비 {p['rate']-p['target']:+.2f}%p."
    if p['partial']:out+=' 진행 중이거나 일부만 선택된 기간입니다.'
    return out

def group_comparison_charts(rows,ps,scope,db=None,q=None):
    groups=GROUPS+[g for g in sorted({r['product_group'] for r in rows}) if g not in GROUPS]
    share=[];contribution=[];trend=[]
    for period in ps:
        rs=[r for r in rows if period['start']<=r['date']<=period['end']];total=aggregate(rs)
        by={g:aggregate([r for r in rs if r['product_group']==g]) for g in groups}
        base=dict(period,production=total['production'],selected_scrap=total['scrap'],target=None)
        share.append(dict(base,rate=100 if total['input'] else None,stack={g:100*a['input']/total['input'] if total['input'] else None for g,a in by.items()}))
        contribution.append(dict({**base,'target':get_target(db,period,scope,[],q or {}) if db else None},rate=total['rate'],stack={g:100*a['scrap']/total['input'] if total['input'] else None for g,a in by.items()}))
        trend.append(dict(base,rate=None,stack={g:a['rate'] for g,a in by.items()}))
    prefix='Si '+SCOPE_LABELS[scope]+' · '
    return [dict(title=prefix+'① 제품군 투입비율 변화',kind='stack',unit='mix',legend=groups,points=share,comment='제품군 투입수 ÷ 전체 투입수 × 100. 투입수 = 생산실적 + 폐기수. 합계 100%.'),
            dict(title=prefix+'② 전체 투입수 대비 제품군 폐기율',kind='stack',legend=groups,points=contribution,comment='제품군 폐기수 ÷ 전체 투입수 × 100. 누적 합계는 해당 구분의 전체 폐기율.'),
            dict(title=prefix+'③ 제품군 자체 폐기율 추세',kind='multi',legend=groups,points=trend,comment='제품군 폐기수 ÷ 해당 제품군 투입수 × 100. 각 선의 분모는 해당 제품군이며 선끼리 합산하지 않습니다.')]

def dashboard(db,q):
    q=resolve_defect_filters(db,q)
    ps=chart_periods(q); charts=[]; metrics=[]
    for scope in ['전체','양산','개발','NP','EP']:
        rows=selected(db,q,scope); s=series(db,rows,ps,q,scope,q.get('groups',[]))
        import chart_analysis
        import diagnostics
        extras={'diagnostic':diagnostics.analyze(db,dict(q,scope=scope,scopes=[]))} if q.get('chart_tables') else {}
        groupcharts=group_comparison_charts(rows,ps,scope,db,q)
        for i,c in enumerate(groupcharts):
            c['hide_summary']=True;c['comment']=extras.get('diagnostic',{}).get('family_comments',['','',''])[i]
        charts.append(dict(s,**extras,hide_summary=True,group_charts=groupcharts,title='Si '+SCOPE_LABELS[scope],comment=commentary(s['points']),monthly_notes=monthly_notes(db,q,ps,scope)))
        anchor=date.fromisoformat(min(q['end'],db.execute("SELECT MAX(end) FROM sources WHERE kind='생산'").fetchone()[0]))
        recent=[]
        for title,begin in [('최근 연',anchor.replace(month=1,day=1)),('최근 분기',anchor.replace(month=((anchor.month-1)//3)*3+1,day=1)),('최근 월',anchor.replace(day=1))]:
            recent.append(dict(title=title,start=begin.isoformat(),end=anchor.isoformat(),**aggregate(selected(db,q,scope,start=begin.isoformat(),end=anchor.isoformat()),q.get('defects'),q.get('defect_mode','group'))))
        for r,grain in zip(recent,['year','quarter','month']):
            pp=periods(r['start'],r['end'],grain)[-1];r['target']=get_target(db,pp,scope,q.get('groups',[]),q)
            r['gap']=r['rate']-r['target'] if r['rate'] is not None and r['target'] is not None else None
        metrics.append(dict(scope=SCOPE_LABELS[scope],recent=recent,**aggregate(rows,q.get('defects'),q.get('defect_mode','group'))))
    return {'charts':charts,'metrics':metrics}

def stratified(db,q):
    q=resolve_defect_filters(db,q)
    if q.get('defect_filters'):q=dict(q,stack_mode='selected',stack_items=q['defects'])
    q=dict(q,defects=[])
    ps=chart_periods(q,True); charts=[]
    scopes=(['전체'] if q.get('stratified_tabs') else [])+['양산','개발','NP','EP']
    if q.get('custom_layer') and q.get('scope','전체')!='전체':
        scope_segments(q['scope'])
        scopes=[q['scope']]
    for scope in scopes:
        for group in q.get('groups') or GROUPS+['미분류']:
            rows=selected(db,q,scope,group)
            if not rows:continue
            s=stratified_series(db,rows,ps,q,scope,group)
            label='선택 항목 + 이 외' if q.get('stack_mode')=='selected' else f"{s['ranking_month']} Worst 5 + 이 외"
            charts.append(dict(s,scope=scope,product_group=group,title=f'{SCOPE_LABELS[scope]} · {group} {label}',comment=commentary(s['points'])))
    return {'charts':charts}

def analysis(db,q):
    q=resolve_defect_filters(db,q)
    anchor=date.fromisoformat(q.get('anchor',q['end'][:7])+'-01')
    start=month_shift(anchor,-2).isoformat(); end=(month_shift(anchor,3)-timedelta(days=1)).isoformat()
    meta=metadata(db); cutoff=meta['end']; end=min(end,cutoff)
    if start>end:return {'charts':[],'contributions':[],'defect_changes':[],'comment':'선택 월이 자료 범위를 벗어납니다.'}
    rows=selected(db,q,start=start,end=end)
    ps=chart_periods(dict(q,start=start,end=end),True) if q.get('period_config') else periods(start,end,'month'); s=series(db,rows,ps,q,q.get('scope','전체'),q.get('groups',[]),True)
    # Comparison windows are fixed: -2/-1 months versus +1/+2; selected month shown, excluded from comparison.
    b0=month_shift(anchor,-2).isoformat(); b1=(anchor-timedelta(days=1)).isoformat()
    a0=month_shift(anchor,1).isoformat(); a1=(month_shift(anchor,3)-timedelta(days=1)).isoformat()
    before=[r for r in rows if b0<=r['date']<=b1];after=[r for r in rows if a0<=r['date']<=a1]
    ag0=aggregate(before,q.get('defects'),q.get('defect_mode','group'));ag1=aggregate(after,q.get('defects'),q.get('defect_mode','group'))
    complete=b0>=meta['start'] and a1<=cutoff
    changes=[]; defects=[]
    field='defect_group' if q.get('defect_mode','group')=='group' else 'defect'
    if ag0['input'] and ag1['input']:
        for key in sorted({analysis_code(r) for r in before+after}):
            x=aggregate([r for r in before if analysis_code(r)==key],q.get('defects'),q.get('defect_mode','group'))
            y=aggregate([r for r in after if analysis_code(r)==key],q.get('defects'),q.get('defect_mode','group'))
            changes.append({'제품코드':key,'전 생산':x['production'],'후 생산':y['production'],'전 폐기':x['selected_scrap'],'후 폐기':y['selected_scrap'],
              '전 폐기율(%)':x['rate'],'후 폐기율(%)':y['rate'],'전 투입비중(%)':100*x['input']/ag0['input'],
              '후 투입비중(%)':100*y['input']/ag1['input'],'전체율 변화기여(%p)':100*(y['selected_scrap']/ag1['input']-x['selected_scrap']/ag0['input'])})
        changes.sort(key=lambda r:abs(r['전체율 변화기여(%p)']),reverse=True)
        for key in sorted({r[field] for r in before+after if r['scrap']}):
            if q.get('defects') and key not in q['defects']: continue
            x=sum(r['scrap'] for r in before if r[field]==key);y=sum(r['scrap'] for r in after if r[field]==key)
            defects.append({'폐기항목':key,'전 폐기':x,'후 폐기':y,'전체율 변화기여(%p)':100*(y/ag1['input']-x/ag0['input'])})
        defects.sort(key=lambda r:abs(r['전체율 변화기여(%p)']),reverse=True)
    comment=f'전 2개월 {b0}~{b1}, 후 2개월 {a0}~{a1} 비교. 기준 월은 비교에서 제외하고 그래프에 표시합니다. '
    if not complete: comment+='후속 월 미도래 또는 자료 범위 부족으로 부분 비교이며 확정 해석할 수 없습니다. '
    if changes:
        top=changes[0];comment+=f"전체 폐기율 변화 {ag1['rate']-ag0['rate']:+.2f}%p 중 절대 기여 최대 품목은 {top['제품코드']} ({top['전체율 변화기여(%p)']:+.2f}%p). "
    comment+='기여도는 수치 분해이며 원인 확정이 아닙니다. 생산량·투입비중·품목별 폐기율을 함께 확인하세요.'
    return {'charts':[dict(s,title='기준 월 전후 5개월 추세',comment=commentary(s['points']))],
      'before':ag0,'after':ag1,'complete':complete,'contributions':changes,'defect_changes':defects,'comment':comment}

def save_edit(db,actor,entity,payload):
    if entity=='segment_history':
        import transitions
        return transitions.save(db,actor,payload)
    reason=txt(payload.get('reason'))
    if not reason:raise ValueError('수정 사유를 입력하세요.')
    db.execute('BEGIN IMMEDIATE')
    try:
        if entity=='products':
            key=txt(payload['code']);row=db.execute('SELECT * FROM products WHERE code=?',(key,)).fetchone()
            if row is None:
                if int(payload.get('version',0))!=0:raise ValueError('제품 변경 충돌: 다시 조회하세요.')
                if not db.execute('SELECT 1 FROM facts WHERE code=?',(key,)).fetchone():raise ValueError('실적에 없는 제품코드입니다.')
                db.execute("INSERT INTO products VALUES(?,?,'미분류','미등록','사용자 등록','',0)",(key,txt(payload.get('name')) or key))
                row=db.execute('SELECT * FROM products WHERE code=?',(key,)).fetchone()
            if payload['product_group'] not in GROUPS+['미분류'] or payload['difficulty'] not in LEVELS:raise ValueError('분류/난이도 값 오류')
            if row['version']!=int(payload['version']):raise ValueError('다른 사용자가 수정했습니다. 새로고침 후 다시 저장하세요.')
            db.execute('UPDATE products SET product_group=?,difficulty=?,review=?,evidence=?,version=version+1 WHERE code=?',
              (payload['product_group'],payload['difficulty'],txt(payload.get('review')),'사용자 수정',key))
            detail=txt(payload.get('detail'))
            if 'detail' in payload:
                old_detail=db.execute('SELECT detail FROM product_details WHERE code=?',(key,)).fetchone()
                audit(db,actor,'product_details',key,{'detail':old_detail[0] if old_detail else None},{'detail':detail or '미등록'},reason)
                db.execute("INSERT INTO product_details VALUES(?,?,'사용자 수정') ON CONFLICT(code) DO UPDATE SET detail=excluded.detail,evidence=excluded.evidence",(key,detail or '미등록'))
            if 'name' in payload:db.execute('UPDATE products SET name=? WHERE code=?',(txt(payload['name']),key))
            after=dict(db.execute('SELECT * FROM products WHERE code=?',(key,)).fetchone())
        elif entity=='defects':
            key=txt(payload['name']);row=db.execute('SELECT * FROM defects WHERE name=?',(key,)).fetchone()
            if row is None or row['version']!=int(payload['version']):raise ValueError('변경 충돌: 새로고침 필요')
            if not txt(payload['defect_group']):raise ValueError('그룹명 필수')
            db.execute('UPDATE defects SET defect_group=?,category=?,version=version+1 WHERE name=?',(txt(payload['defect_group']),txt(payload.get('category')),key))
            after=dict(db.execute('SELECT * FROM defects WHERE name=?',(key,)).fetchone())
        elif entity=='targets':
            period=txt(payload['period']);scope=txt(payload['scope']);group=txt(payload['product_group']);value=float(payload['value']);difficulty=txt(payload.get('difficulty')) or '전체'
            if not re.fullmatch(r'20\d{2}(-Q[1-4]|-(0[1-9]|1[0-2]))?',period):raise ValueError('기간 형식: 2026 / 2026-Q1 / 2026-01')
            if scope not in ['전체','양산','개발','NP','EP'] or group not in GROUPS+['전체','미분류'] or not 0<=value<=100 or difficulty not in LEVELS+['전체']:raise ValueError('목표 값 오류')
            table='targets' if difficulty=='전체' else 'target_classes'
            cols=['period','scope','product_group']+([] if difficulty=='전체' else ['difficulty'])
            vals=[period,scope,group]+([] if difficulty=='전체' else [difficulty]);where=' AND '.join(k+'=?' for k in cols)
            key=' / '.join(vals);row=db.execute('SELECT * FROM '+table+' WHERE '+where,vals).fetchone()
            if (row['version'] if row else 0)!=int(payload.get('version',0)):raise ValueError('목표 변경 충돌: 새로고침 필요')
            if payload.get('delete'):
                db.execute('DELETE FROM '+table+' WHERE '+where,vals);after=None
            else:
                db.execute('INSERT INTO '+table+' VALUES('+','.join('?' for _ in vals)+',?,1) ON CONFLICT('+','.join(cols)+') DO UPDATE SET value=excluded.value,version='+table+'.version+1',vals+[value])
                after=dict(db.execute('SELECT * FROM '+table+' WHERE '+where,vals).fetchone())
        else:raise ValueError('수정 대상 오류')
        audit(db,actor,entity,key,dict(row) if row else None,after,reason);db.commit()
        return after
    except Exception:db.rollback();raise
