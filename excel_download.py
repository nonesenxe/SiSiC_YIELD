"""Fill styled workbook templates with current registered values, without formulas."""
import io,zipfile,copy
from xml.etree import ElementTree as ET
from pathlib import Path
import core
NS='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
def tag(x):return '{'+NS+'}'+x

def workbook(template,sheets,extra_header=None):
    output=io.BytesIO()
    with zipfile.ZipFile(template) as src,zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            raw=src.read(item.filename)
            for i,rows in enumerate(sheets,1):
                if item.filename!=f'xl/worksheets/sheet{i}.xml':continue
                root=ET.fromstring(raw);data=root.find(tag('sheetData'));header=copy.deepcopy(data.find(tag('row')))
                if extra_header:
                    c=ET.SubElement(header,tag('c'),r='E1',t='inlineStr');c.set('s',header[0].get('s','0'));ET.SubElement(ET.SubElement(c,tag('is')),tag('t')).text=extra_header
                data.clear();data.append(header)
                for n,row in enumerate(rows,2):
                    r=ET.SubElement(data,tag('row'),r=str(n))
                    for j,value in enumerate(row):
                        if value is None:continue
                        c=ET.SubElement(r,tag('c'),r=chr(65+j)+str(n))
                        if isinstance(value,(int,float)):ET.SubElement(c,tag('v')).text=str(value)
                        else:
                            c.set('t','inlineStr');ET.SubElement(ET.SubElement(c,tag('is')),tag('t')).text=str(value)
                dim=root.find(tag('dimension'))
                if dim is not None:dim.set('ref',f'A1:{chr(64+len(header))}{len(rows)+1}')
                raw=ET.tostring(root,encoding='utf-8',xml_declaration=True)
            dst.writestr(item,raw)
    return output.getvalue()

def export(db,templates,kind,year):
    m=core.metadata(db)
    if kind=='master':
        sheets=[[[r[k] for k in ('code','name','product_group','detail','difficulty')] for r in m['products']],[[r[k] for k in ('name','defect_group','category')] for r in m['defects']]]
        import openpyxl
        wb=openpyxl.Workbook();wb.remove(wb.active)
        specs=[('제품기준정보',['제품코드','제품명','제품군','상세형상','Class','자료일 기준 구분','분류 적용일','고객사 코드','고객사 (코드 자동분류)'],[row+[p['current_segment'],p['segment_effective_date'],p['customer_prefix'],p['customer']] for row,p in zip(sheets[0],m['products'])]),
               ('부적합기준정보',['부적합명','부적합유형','분류'],sheets[1]),
               ('분류전환이력',['제품코드','적용일','구분'],[[r[k] for k in ['code','effective_date','segment']] for r in m['segment_history']])]
        for title,headers,rows in specs:
            ws=wb.create_sheet(title);ws.append(headers)
            for row in rows:
                ws.append(row)
                for cell in ws[ws.max_row]:
                    if isinstance(cell.value,str):cell.data_type='s'
            ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
            for cell in ws[1]:cell.font=openpyxl.styles.Font(bold=True,color='FFFFFF');cell.fill=openpyxl.styles.PatternFill('solid',fgColor='1D4266')
            for col in range(1,len(headers)+1):ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width=24
        output=io.BytesIO();wb.save(output);return output.getvalue()
    elif kind=='targets':
        year=int(year)
        if not 2000<=year<=2099:raise ValueError('연도 범위: 2000~2099')
        values={(r['period'],r['scope'],r['product_group'],r.get('difficulty','전체')):r['value'] for r in m['targets']}
        for p in [str(year)]+[f'{year}-Q{i}' for i in range(1,5)]+[f'{year}-{i:02}' for i in range(1,13)]:
            for scope in ['전체','양산','개발','NP','EP']:
                for group in ['전체']+core.GROUPS:values.setdefault((p,scope,group,'전체'),None)
        sheets=[[[p,{'NP':'개발(NP)','EP':'개발(EP)'}.get(s,s),g,v,d] for (p,s,g,d),v in sorted(values.items())]];filename='목표관리.xlsx'
    else:raise ValueError('다운로드 대상 오류')
    return workbook(Path(templates)/filename,sheets,'Class' if kind=='targets' else None)

def export_wide(db,reference,year):
    """Keep the supplied business layout and replace its targets with current values."""
    year=int(year)
    if not 2000<=year<=2099:raise ValueError('연도 범위 오류')
    m=core.metadata(db);values={(r['period'],r['scope'],r['product_group'],r['difficulty']):r['value'] for r in m['targets']}
    mapping={4:('양산','전체','전체'),5:('양산','CEL','전체'),6:('양산','FRTC','전체'),7:('양산','대구경','전체'),8:('양산','일반 RING','전체'),9:('양산','기타','전체'),11:('양산','CEL','전체'),16:('양산','FRTC','전체'),20:('양산','대구경','전체'),24:('양산','일반 RING','전체'),28:('양산','기타','Wafer'),30:('EP','전체','전체')}
    for start,group,n in [(12,'CEL',4),(17,'FRTC',3),(21,'대구경',3),(25,'일반 RING',3)]:
        for i in range(n):mapping[start+i]=('양산',group,'T'+str(i+1))
    periods=[str(year)]+[f'{year}-Q{i}' for i in range(1,5)]+[f'{year}-{i:02}' for i in range(1,13)]
    output=io.BytesIO()
    with zipfile.ZipFile(reference) as src,zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            raw=src.read(item.filename)
            if item.filename=='xl/worksheets/sheet1.xml':
                root=ET.fromstring(raw)
                for row in root.find(tag('sheetData')):
                    rn=int(row.get('r'))
                    if rn not in mapping and rn not in (3,10,29):continue
                    byref={c.get('r'):c for c in row}
                    for i,period in enumerate(periods,4):
                        ref=chr(64+i)+str(rn);cell=byref.get(ref)
                        if cell is None:cell=ET.SubElement(row,tag('c'),r=ref)
                        for child in list(cell):cell.remove(child)
                        cell.attrib.pop('t',None)
                        if rn in (3,10,29):
                            label='Y'+str(year)[2:]+(' '+period.split('-')[1] if '-Q' in period else '') if i<=8 else 'M'+period[-2:]
                            cell.set('t','inlineStr');ET.SubElement(ET.SubElement(cell,tag('is')),tag('t')).text=label
                        else:
                            value=values.get((period,*mapping[rn]))
                            if value is not None:ET.SubElement(cell,tag('v')).text=str(value/100)
                raw=ET.tostring(root,encoding='utf-8',xml_declaration=True)
            dst.writestr(item,raw)
    return output.getvalue()
