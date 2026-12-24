"""Validate Excel uploads completely, then commit changed rows atomically."""
import base64, hashlib, io, json, re, zipfile
import openpyxl
import core

HEADERS={'분류전환이력':['제품코드','적용일','구분'], '제품기준정보':['제품코드','제품명','제품군','상세형상','Class'], '부적합기준정보':['부적합명','부적합유형','분류'], '목표':['기간','구분','제품군','목표(%)']}

def snapshot(db):
    values={t:[tuple(r) for r in db.execute('SELECT * FROM '+t+' ORDER BY 1,2')] for t in ['products','product_details','defects','targets','target_classes','segment_history']}
    return hashlib.sha256(json.dumps(values,ensure_ascii=False).encode()).hexdigest()

def preview(db,q):
    try:raw=base64.b64decode(q['file'],validate=True)
    except Exception:raise ValueError('업로드 파일을 읽을 수 없습니다.')
    if len(raw)>10_000_000:raise ValueError('엑셀은 10MB 이하로 업로드하세요.')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if sum(x.file_size for x in z.infolist())>60_000_000:raise ValueError('압축 해제한 엑셀 크기가 너무 큽니다.')
        book=openpyxl.load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
    except Exception:raise ValueError('정상적인 .xlsx 파일을 업로드하세요.')
    if q.get('kind')=='targets' and '목표' not in book.sheetnames:
        book.close()
        import target_import
        changes,errors,count=target_import.plan(db,raw)
        return {'changes':changes,'errors':errors,'count':count,'snapshot':snapshot(db),'file_hash':hashlib.sha256(raw).hexdigest()}
    allowed=['목표'] if q.get('kind')=='targets' else ['제품기준정보','부적합기준정보','분류전환이력']
    changes=[];errors=[];seen=set();count=0
    try:
        if not any(s in book.sheetnames for s in allowed):raise ValueError('필요한 시트: '+', '.join(allowed))
        for sheet in allowed:
            if sheet not in book.sheetnames:continue
            rows=iter(book[sheet].iter_rows());header=next(rows,[])
            if [core.txt(c.value) for c in header][:len(HEADERS[sheet])]!=HEADERS[sheet]:raise ValueError(sheet+' 열 이름이 양식과 다릅니다.')
            class_column=next((i for i,c in enumerate(header) if core.txt(c.value)=='Class'),None) if sheet=='목표' else None
            for n,cells in enumerate(rows,2):
                vals=[c.value for c in cells][:len(HEADERS[sheet])]
                if not any(v is not None and v!='' for v in vals):continue
                count+=1
                if count>25000:raise ValueError('최대 25,000행까지 지원합니다.')
                try:
                    if any(c.data_type=='f' for c in cells):raise ValueError('수식 대신 값을 입력하세요.')
                    vals += ['']*(len(HEADERS[sheet])-len(vals));v=dict(zip(HEADERS[sheet],map(core.txt,vals)))
                    if sheet=='분류전환이력':
                        import transitions
                        seg={'개발(NP)':'NP','개발(EP)':'EP','개발(EP+NP)':'개발'}.get(v['구분'],v['구분'])
                        code,day,seg=transitions.validate(db,v['제품코드'],v['적용일'],seg)
                        table='segment_history';key=code+' / '+day
                        old=db.execute('SELECT code,effective_date,segment FROM segment_history WHERE code=? AND effective_date=?',(code,day)).fetchone()
                        after={'code':code,'effective_date':day,'segment':seg}
                    elif sheet=='제품기준정보':
                        key=v['제품코드'];table='products'
                        if not re.fullmatch(r'[A-Za-z0-9]+-[A-Za-z0-9]+',key):raise ValueError('제품코드 형식 오류')
                        if v['제품군'] not in core.GROUPS+['미분류'] or v['Class'] not in core.LEVELS:raise ValueError('제품군 또는 Class 오류')
                        old=db.execute("SELECT p.code,p.name,p.product_group,COALESCE(d.detail,'미등록') detail,p.difficulty FROM products p LEFT JOIN product_details d ON p.code=d.code WHERE p.code=?",(key,)).fetchone()
                        after={'code':key,'name':v['제품명'],'product_group':v['제품군'],'detail':v['상세형상'] or '미등록','difficulty':v['Class']}
                    elif sheet=='부적합기준정보':
                        key=v['부적합명'];table='defects'
                        if not key or not v['부적합유형']:raise ValueError('부적합명·부적합유형 필수')
                        old=db.execute('SELECT name,defect_group,category FROM defects WHERE name=?',(key,)).fetchone()
                        after={'name':key,'defect_group':v['부적합유형'],'category':v['분류']}
                    else:
                        if not v['목표(%)']:continue
                        table='targets';period=v['기간'];scope={'개발(EP+NP)':'개발','개발(NP)':'NP','개발(EP)':'EP'}.get(v['구분'],v['구분']);group=v['제품군'];value=float(v['목표(%)'])
                        if '%' in cells[3].number_format:value*=100
                        if not re.fullmatch(r'20\d{2}(-Q[1-4]|-(0[1-9]|1[0-2]))?',period):raise ValueError('기간: 2026 / 2026-Q1 / 2026-01')
                        if scope not in core.SCOPE_LABELS or group not in core.GROUPS+['전체','미분류'] or not 0<=value<=100:raise ValueError('구분·제품군·목표값 오류')
                        difficulty=(core.txt(cells[class_column].value) if class_column is not None and class_column<len(cells) else '') or '전체'
                        if difficulty not in core.LEVELS+['전체']:raise ValueError('Class 값 오류')
                        table='targets' if difficulty=='전체' else 'target_classes'
                        cols=['period','scope','product_group']+([] if difficulty=='전체' else ['difficulty']);values=[period,scope,group]+([] if difficulty=='전체' else [difficulty])
                        key=' / '.join(values);old=db.execute('SELECT '+','.join(cols)+',value FROM '+table+' WHERE '+' AND '.join(c+'=?' for c in cols),values).fetchone()
                        after=dict(zip(cols,values),value=value)
                    if (table,key) in seen:raise ValueError('키 중복: '+key)
                    seen.add((table,key));before=dict(old) if old else None
                    if before!=after:changes.append({'sheet':sheet,'row':n,'entity':table,'key':key,'before':before,'after':after})
                except (ValueError,TypeError) as e:errors.append(f'{sheet} {n}행: {e}')
    finally:book.close()
    return {'changes':changes,'errors':errors,'count':count,'snapshot':snapshot(db),'file_hash':hashlib.sha256(raw).hexdigest()}

def commit(db,actor,q):
    if not core.txt(q.get('reason')):raise ValueError('수정 사유를 입력하세요.')
    db.execute('BEGIN IMMEDIATE')
    try:
        plan=preview(db,q)
        if plan['errors']:raise ValueError('검증 오류를 수정하세요: '+' / '.join(plan['errors'][:5]))
        if q.get('snapshot')!=plan['snapshot'] or q.get('file_hash')!=plan['file_hash']:raise ValueError('파일 또는 기준정보가 변경되었습니다. 미리보기를 다시 실행하세요.')
        for c in plan['changes']:
            a=c['after'];t=c['entity']
            if t=='products':
                db.execute("INSERT INTO products(code,name,product_group,difficulty,evidence,review,version) VALUES(?,?,?,?,'엑셀 업로드','',2) ON CONFLICT(code) DO UPDATE SET name=excluded.name,product_group=excluded.product_group,difficulty=excluded.difficulty,evidence='엑셀 업로드',version=products.version+1",(a['code'],a['name'],a['product_group'],a['difficulty']))
                db.execute("INSERT INTO product_details VALUES(?,?,'엑셀 업로드') ON CONFLICT(code) DO UPDATE SET detail=excluded.detail,evidence=excluded.evidence",(a['code'],a['detail']))
            elif t=='segment_history':
                db.execute('INSERT INTO segment_history VALUES(?,?,?,1) ON CONFLICT(code,effective_date) DO UPDATE SET segment=excluded.segment,version=segment_history.version+1',(a['code'],a['effective_date'],a['segment']))
            elif t=='defects':
                db.execute('INSERT INTO defects VALUES(?,?,?,2) ON CONFLICT(name) DO UPDATE SET defect_group=excluded.defect_group,category=excluded.category,version=defects.version+1',(a['name'],a['defect_group'],a['category']))
            else:
                cols=['period','scope','product_group']+(['difficulty'] if t=='target_classes' else [])
                db.execute('INSERT INTO '+t+' VALUES('+','.join('?' for _ in cols)+',?,1) ON CONFLICT('+','.join(cols)+') DO UPDATE SET value=excluded.value,version='+t+'.version+1',[a[k] for k in cols]+[a['value']])
            core.audit(db,actor,t,c['key'],c['before'],a,q['reason']+' / 엑셀 업로드')
        db.commit();return {'updated':len(plan['changes'])}
    except Exception:db.rollback();raise
