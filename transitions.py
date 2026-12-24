"""Legacy transition records for reference; classification always uses raw fact segments."""
import core

def validate(db,code,effective_date,segment):
    code=core.txt(code);effective_date=core.parse_date(effective_date)
    if not db.execute('SELECT 1 FROM products WHERE code=?',(code,)).fetchone():raise ValueError('등록된 제품코드를 선택하세요.')
    if segment not in core.SEGMENTS:raise ValueError('구분은 양산 / NP / EP 중 선택하세요. 개발은 NP와 EP로 구분합니다.')
    return code,effective_date,segment

def save(db,actor,payload):
    reason=core.txt(payload.get('reason'))
    if not reason:raise ValueError('변경 사유를 입력하세요.')
    code,day,seg=validate(db,payload.get('code'),payload.get('effective_date'),payload.get('segment'))
    db.execute('BEGIN IMMEDIATE')
    try:
        row=db.execute('SELECT * FROM segment_history WHERE code=? AND effective_date=?',(code,day)).fetchone()
        if (row['version'] if row else 0)!=int(payload.get('version',0)):raise ValueError('분류 이력 변경 충돌: 새로 조회하세요.')
        if payload.get('delete'):
            if not row:raise ValueError('삭제할 이력이 없습니다.')
            db.execute('DELETE FROM segment_history WHERE code=? AND effective_date=?',(code,day));after=None
        else:
            db.execute('INSERT INTO segment_history VALUES(?,?,?,1) ON CONFLICT(code,effective_date) DO UPDATE SET segment=excluded.segment,version=segment_history.version+1',(code,day,seg))
            after=dict(db.execute('SELECT * FROM segment_history WHERE code=? AND effective_date=?',(code,day)).fetchone())
        core.audit(db,actor,'segment_history',code+' / '+day,dict(row) if row else None,after,reason)
        db.commit();return after
    except Exception:db.rollback();raise

def enrich(db,products,asof):
    histories={};original={}
    for r in db.execute('SELECT * FROM segment_history ORDER BY effective_date'):histories.setdefault(r['code'],[]).append(dict(r))
    for r in db.execute('SELECT code,segment,MAX(date) last FROM facts WHERE date<=? GROUP BY code,segment',(asof,)):
        original.setdefault(r['code'],[]).append(dict(r))
    for p in products:
        hs=histories.get(p['code'],[]);effective=[r for r in hs if r['effective_date']<=asof];raw=original.get(p['code'],[])
        # Mixed raw LOT classification is deliberately not collapsed to a guessed single segment.
        last_raw=max((r['last'] for r in raw),default=None)
        p['current_segment']=' / '.join(sorted({r['segment'] for r in raw if r['last']==last_raw})) or '원본 미등록'
        p['source_segments']=' / '.join(sorted({r['segment'] for r in raw}))
        p['last_fact_date']=last_raw or ''
        p['segment_effective_date']=''
        p['segment_asof']=asof;p['segment_history']=hs
    return products
