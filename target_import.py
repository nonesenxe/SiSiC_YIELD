"""Read annual/quarter/month horizontal target sheets supplied by the business."""
import io,re,math
from decimal import Decimal,ROUND_HALF_UP
import openpyxl
import core

def rounded(value):return float(Decimal(str(value)).quantize(Decimal('0.1'),rounding=ROUND_HALF_UP))
def read_wide(raw):
    book=openpyxl.load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
    formulas=openpyxl.load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
    formula_cells={(ws.title,c.coordinate) for ws in formulas for row in ws for c in row if c.data_type=='f'}
    formulas.close()
    rows={};errors=[]
    try:
        for sheet in book:
            scope=None;group=None;periods={}
            for cells in sheet:
                vals=[c.value for c in cells];b=core.txt(vals[1]) if len(vals)>1 else '';c=core.txt(vals[2]) if len(vals)>2 else ''
                year=next((int(m[1])+2000 if len(m[1])==2 else int(m[1]) for v in vals if (m:=re.fullmatch(r'Y(\d{2}|20\d{2})',core.txt(v),re.I))),None)
                if year:
                    marker=b.upper()
                    scope='EP' if 'EP' in marker else 'NP' if 'NP' in marker else '양산' if '양산' in marker else '개발' if '개발' in marker else '전체' if '전체' in marker else None
                    if scope is None:errors.append(f'{sheet.title} {cells[0].row}행: 구분을 확인하세요.');continue
                    group=None;periods={}
                    for j,v in enumerate(vals):
                        v=core.txt(v)
                        if re.fullmatch(r'Y(?:\d{2}|20\d{2})',v,re.I):periods[j]=str(year)
                        elif m:=re.fullmatch(r'Y(?:\d{2}|20\d{2})\s*Q([1-4])',v,re.I):periods[j]=f'{year}-Q{m[1]}'
                        elif m:=re.fullmatch(r'M(0?[1-9]|1[0-2])',v,re.I):periods[j]=f'{year}-{int(m[1]):02}'
                    continue
                if not scope or not periods or not any(j<len(vals) and (vals[j] is not None or (sheet.title,cells[j].coordinate) in formula_cells) for j in periods):continue
                difficulty='전체'
                if b:
                    name=re.sub(r'\s*Total$','',b,flags=re.I).strip()
                    if name in ('Si 양산','폐기율 목표','전체','양산','Si EP','Si NP'):group='전체'
                    elif name.replace(' ','')=='일반RING':group='일반 RING'
                    elif name.startswith('기타('):group='기타';difficulty=name[3:-1]
                    elif name in core.GROUPS:group=name
                    else:errors.append(f'{sheet.title} {cells[0].row}행: 제품군 {b} 인식 불가');continue
                if c in core.LEVELS:difficulty=c
                elif c.startswith('기타('):difficulty=c[3:-1]
                elif c not in ('','Total','개선목표','전체'):errors.append(f'{sheet.title} {cells[0].row}행: Class {c} 인식 불가');continue
                if group is None or difficulty not in core.LEVELS+['전체']:errors.append(f'{sheet.title} {cells[0].row}행: 제품군/Class 오류');continue
                for j,period in periods.items():
                    cell=cells[j];v=cell.value
                    if v is None or v=='':
                        if (sheet.title,cell.coordinate) in formula_cells:errors.append(f'{sheet.title}!{cell.coordinate}: 수식 계산값이 없습니다. Excel에서 계산·저장하거나 값으로 붙여넣으세요.')
                        continue
                    try:
                        value=float(v.replace('%','')) if isinstance(v,str) and '%' in v else float(v)*(100 if '%' in cell.number_format else 1)
                        if not math.isfinite(value) or not 0<=value<=100:raise ValueError()
                        value=rounded(value);key=(period,scope,group,difficulty)
                        if key in rows and rows[key]['value']!=value:raise ValueError('중복 목표가 소수점 1자리 기준으로 다릅니다.')
                        rows[key]=dict(period=period,scope=scope,product_group=group,difficulty=difficulty,value=value,source=sheet.title+'!'+cell.coordinate)
                    except (ValueError,TypeError) as e:errors.append(f'{sheet.title}!{cell.coordinate}: '+(str(e) or '목표 숫자 오류'))
        if not rows and not errors:errors.append('가로형 목표표에 Y26 / Y26 Q1 / M01 형식의 기간과 양산 Si / Si EP 구분이 필요합니다.')
        return list(rows.values()),errors
    finally:book.close()

def plan(db,raw):
    rows,errors=read_wide(raw);changes=[]
    for r in rows:
        t='targets' if r['difficulty']=='전체' else 'target_classes';cols=['period','scope','product_group']+([] if t=='targets' else ['difficulty']);vals=[r[k] for k in cols]
        old=db.execute('SELECT '+','.join(cols)+',value FROM '+t+' WHERE '+' AND '.join(c+'=?' for c in cols),vals).fetchone()
        before=dict(old) if old else None;after={k:r[k] for k in cols+['value']}
        if old and rounded(old['value'])==r['value']:continue
        changes.append(dict(sheet=r['source'].split('!')[0],row=r['source'].split('!')[1],entity=t,key=' / '.join(vals),before=before,after=after))
    return changes,errors,len(rows)
