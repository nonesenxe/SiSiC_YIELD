"""SiC navigation and editable masters; existing Si screens remain independent."""
import base64,copy,hashlib,io,json,zipfile
from pathlib import Path
from datetime import date
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from sic_core import FILES,STAGES,DIMENSIONS,KEYS,read_excel,build,filtered,total,aggregate,charts,persist_database,validate_master
from sic_store import unpack,save_master,save_sources
BASE=Path(__file__).resolve().parent
TABLE_NAMES={'products':'제품 기준정보','semi_defects':'반제품 부적합 분류','mach_defects':'가공 부적합 분류','split_process':'공정별 분할 전/후','rough_process':'Rough 구분','lam_products':'LAM 개발품 상세','tel_chambers':'TEL Chamber','batch_info':'증착 배치 정보','lot_info':'LOT 보완정보','layer_bands':'Layer 위험 구간','routes':'실적 인정 공정경로','customers':'고객사 접두어','targets':'목표'}
COLS={'code':'제품코드','group':'제품군','reference_segment':'참고 양산/개발 (LOT 실적 우선)','name':'제품명','process':'공정명','split':'분할 전/후','rough':'Rough 전/후','defect':'부적합명','category':'유형','detail':'상세','chamber':'Chamber','batch':'Ingot/배치','count':'증착 횟수','rate':'증착 Rate','note':'특이사항','lot':'LOT','type':'A/C Type','axis':'축','layer':'층','cycle':'차수','graphite':'Graphite','source':'근거','stage':'공정','min':'하한 이상','max':'상한 미만','risk':'Layer 위험','previous':'이전공정','next':'이동공정','prefix':'접두어','customer':'고객사','period':'기간 키','metric':'지표','percent':'목표(%)'}
@st.cache_data(show_spinner=False,max_entries=4)
def local_files(stats):return {k:Path(p).read_bytes() for k,p,_,_ in stats}
@st.cache_data(show_spinner=False,max_entries=4)
def remote_files(sha,repo,_store):
    obj=_store.call('GET',_store.url+'/git/blobs/'+sha)
    if not obj or obj.get('encoding')!='base64':raise ValueError('SiC 원본 스냅샷을 읽지 못했습니다.')
    return unpack(base64.b64decode(obj['content']))
@st.cache_data(show_spinner=False,max_entries=4)
def parsed(files):return {k:read_excel(b,k) for k,b in files.items()}
@st.cache_resource(show_spinner=False,max_entries=4)
def model(revision,master_json,_raw):
    result=build(_raw,json.loads(master_json));result['database']=persist_database(result,revision);return result
@st.cache_data(show_spinner=False,max_entries=20)
def rendered_charts(revision,master_json,query_json,page,_data):return charts(_data,json.loads(master_json),json.loads(query_json),page)
def csv_bytes(rows):
    df=pd.DataFrame(rows)
    for c in df.select_dtypes(include='object').columns:df[c]=df[c].map(lambda x:"'"+x if isinstance(x,str) and x.startswith(('=','+','-','@')) else x)
    return df.to_csv(index=False).encode('utf-8-sig')
def flatten(rows):
    return [{**{DIMENSIONS.get(k,COLS.get(k,k)):v for k,v in r.items() if k!='raw'},'원본':json.dumps(r.get('raw',{}),ensure_ascii=False)} for r in rows]
def source_stats():
    return tuple((k,str(BASE/'input_sic'/n),(BASE/'input_sic'/n).stat().st_mtime_ns,(BASE/'input_sic'/n).stat().st_size) for k,n in FILES.items())
def master_page(master,state,sha,accounts,session,user):
    st.subheader('SiC 기준정보')
    st.caption('Si 기준정보와 별도 저장됩니다. 저장 후 전 기간 집계와 조회 캐시를 갱신합니다. 원본 LOT의 양산/개발 구분을 우선합니다.')
    table=st.selectbox('분류체계',list(TABLE_NAMES),format_func=TABLE_NAMES.get,key='sic_master_table')
    if table=='products':st.info('소재 / 반제품 / Bulk / FRTC / Si-SiC(결합품) / Si-SiC(단품) / 개발품. 기준표에 없는 가공 제품은 개발품으로 보존하며 공식 가공 지표 포함 여부를 별도 표시합니다.')
    if table=='lot_info':st.info('외부 증착정보 참조의 캐시값과 직접 보완값입니다. Rate는 배치 평균으로 대체하지 않습니다. LOT를 추가하면 해당 LOT 실적·폐기에 함께 적용됩니다. Type/분할/축/층/차수/Graphite를 공란으로 두면 실적에서 확인 가능한 값을 사용합니다.')
    if table=='routes':st.info('기준표 공정코드: 증착 08000·08002→93000, 반제품 34000·39000→35100, 가공 89000→90000. 추가 경로는 기준정보 검토 후 등록하세요.')
    if table=='lot_info':
        reference=json.loads((BASE/'sic_lot_reference.json').read_text())
        find_lot=st.text_input('참조 LOT Rate 확인 (정확한 LOT 입력)',key='sic_reference_lot')
        if find_lot:st.write({'LOT':find_lot,'참조 Rate':reference.get(find_lot,'미확인')})
        st.download_button('실적의 참조 LOT Rate CSV',csv_bytes([{'LOT':k,'Rate':v} for k,v in reference.items()]),'SiC_참조_LOT_Rate.csv','text/csv')
        st.caption('실적의 외부 참조 캐시값은 기본값입니다. 아래 LOT 보완정보에서 같은 LOT의 Rate를 입력하면 우선 적용됩니다.')
    allowed=user['admin'] or user.get('targets' if table=='targets' else 'master',False)
    rows=master[table]
    # Master table is global; customer dropdown provides a scoped product view without deleting hidden rows.
    view_rows=rows
    keep=[]
    if table=='products':
        customer_map={x['prefix']:x['customer'] for x in master['customers']}
        options=sorted({('미지정' if x['code'].upper()=='CVD' else customer_map.get(x['code'][:1].upper(),'미지정')) for x in rows})
        a,b=st.columns([3,1]);search=a.text_input('제품코드 검색',key='sic_master_search')
        with b.popover('고객사',use_container_width=True):selected=st.multiselect('고객사 선택',options,default=options,key='sic_master_customers')
        view_rows=[x for x in rows if ('미지정' if x['code'].upper()=='CVD' else customer_map.get(x['code'][:1].upper(),'미지정')) in selected and search.upper() in x['code'].upper()]
        shown={x['code'] for x in view_rows};keep=[x for x in rows if x['code'] not in shown]
    df=pd.DataFrame(view_rows,columns=list(dict.fromkeys(k for r in rows for k in r)))
    with st.form('sic_master_'+table+'_'+sha):
        edited=st.data_editor(df,column_config={k:st.column_config.Column(v) for k,v in COLS.items() if k in df.columns},num_rows='dynamic' if allowed else 'fixed',disabled=not allowed,hide_index=True,use_container_width=True,height=450,key='sic_edit_'+table+'_'+sha)
        save=st.form_submit_button('SiC '+TABLE_NAMES[table]+' 저장',disabled=not allowed,type='primary')
    if save:
        try:
            new=json.loads(edited.to_json(orient='records',force_ascii=False));new=keep+new
            save_master(accounts,session,table,new,master,sha);st.session_state.sic_saved=TABLE_NAMES[table]+' 저장 완료';st.rerun()
        except (ValueError,PermissionError,TypeError,KeyError) as e:st.error('저장 실패: '+str(e))
    st.download_button('기준정보 JSON 백업',json.dumps(master,ensure_ascii=False,indent=2).encode(),'SiC_기준정보.json','application/json')
    with st.expander('기준정보 전체 복원'):
        restore=st.file_uploader('이 앱에서 내보낸 SiC 기준정보 JSON',type=['json'],key='sic_restore_json')
        if st.button('백업 기준정보 복원',disabled=not (user['admin'] and restore is not None)):
            try:
                candidate=json.loads(restore.getvalue());validate_master(candidate)
                with accounts.lock:
                    current,current_sha=accounts.read();accounts.require(current,session,'admin')
                    if current_sha!=sha:raise ValueError('다른 변경이 있습니다. 새로고침 후 복원하세요.')
                    current['sic_overrides']={k:candidate[k] for k in TABLE_NAMES}
                    from account_store import audit
                    audit(current,session['username'],'SiC 기준정보 복원',None,{'tables':len(TABLE_NAMES)})
                    accounts.store.write(current,current_sha,'Restore SiC master backup')
                st.session_state.sic_saved='SiC 기준정보 복원 완료';st.rerun()
            except (ValueError,KeyError,TypeError,PermissionError) as e:st.error('복원 실패: '+str(e))

def sources_page(data,raw,master,files,state,sha,accounts,session,user):
    st.subheader('SiC 실적 업로드 · 원본 검증')
    st.dataframe(data['sources'],hide_index=True,use_container_width=True)
    st.caption('파일 4개를 한 묶음으로 교체합니다. 원본은 계정용 비공개 저장소에 보존되어 재시작 후에도 유지됩니다. GitHub의 input_sic은 최초 배포용이며 업로드 묶음이 우선합니다.')
    uploads=st.file_uploader('증착실적 · 반제품실적 · 가공실적 · 폐기실적(또는 폐기이력)',type=['xlsx'],accept_multiple_files=True,key='sic_actual_upload',disabled=not(user['admin'] or user['master']))
    if uploads:
        selected={}
        for f in uploads:
            kind=next((k for k,n in FILES.items() if f.name==n or (k=='폐기' and f.name=='폐기실적.xlsx')),None)
            if kind:
                if kind in selected:st.error('같은 종류 파일이 중복되었습니다.');return
                selected[kind]=f.getvalue()
            else:st.error('파일명을 확인하세요: '+f.name);return
        if set(selected)!=set(FILES):st.info('4개 파일을 모두 선택하세요.');return
        try:
            with st.spinner('원본 형식과 LOT 집계를 검증합니다…'):preview_raw=parsed(selected);preview=build(preview_raw,master)
            st.write('적용 예정 원본');st.dataframe(preview['sources'],hide_index=True,use_container_width=True)
            if st.button('검증된 4개 실적 저장 · 적용',type='primary'):
                save_sources(accounts,session,selected,sha);st.session_state.sic_saved='SiC 실적 4종 저장 완료';st.rerun()
        except (ValueError,PermissionError,KeyError,zipfile.BadZipFile) as e:st.error('업로드 실패: '+str(e))
    st.subheader('집계 검증')
    st.write(' / '.join(data['warnings']) or '미분류 항목 없음')
    ex=data['excluded'];counts=pd.Series([r['reason'] for r in ex]).value_counts().rename_axis('제외 사유').reset_index(name='행수')
    st.dataframe(counts,hide_index=True,use_container_width=True)
    st.download_button('제외 행과 원본 CSV',csv_bytes(flatten(ex)),'SiC_제외행.csv','text/csv')
    st.download_button('SiC 전용 DATABASE 백업',Path(data['database']).read_bytes(),'SiC_database.sqlite3','application/vnd.sqlite3')
    from sic_store import source_bundle
    st.download_button('현재 원본 4종 ZIP',source_bundle(files),'SiC_원본.zip','application/zip')
    with st.expander('총 폐기율 및 데이터 해석'):
        st.markdown('''- 총 폐기율 = **1 − (1−증착율) × (1−반제품율) × (1−가공율)**. 한 단계라도 투입이 없으면 미산출입니다.
- 증착: (A/C Type 폐기 LOT × 2) ÷ ((완료 LOT + 폐기 LOT) × 2).
- 반제품: (분할 전 폐기 × 2 + 분할 후 폐기) ÷ (완료 LOT + 폐기 환산수). H코드 반제품도 포함합니다.
- 가공: 양산 Bulk/FRTC/Si-SiC(결합품) 실적 + 해당 폐기수. Si-SiC 단품의 폐기는 결합품과 합산합니다. Si 단품은 제외합니다.
- 공정별 LOT의 마지막 유효실적 1건을 사용합니다. 기간 선택 전에 중복을 해소하므로 월별 합계와 누적 수량이 일치합니다. 이는 반복 LOT도 행 수로 세는 엑셀 COUNTIFS와 차이가 날 수 있습니다.
- 실적은 공정 완료일, 폐기는 DRB 판정일 기준입니다. 공정별 실적과 폐기는 같은 기간의 흐름 지표이며 동일 LOT 집단의 생애 수율을 의미하지 않습니다.
- 목표 시트는 Si-SiC 단품 89100 실적을 언급하지만 실제 Graph Datasheet BM134는 결합품 실적만 집계합니다. 현재는 **실제 그래프 산식**을 따릅니다. 원본에도 89100이 없습니다.
- Type은 Ingot의 9번째 문자, 고객사는 제품코드 첫 문자입니다. CVD/H 반제품에 고객사를 임의 연결하지 않으므로 고객사 일부 조회에서는 총 폐기율이 미산출될 수 있습니다.
- Rate는 외부 증착정보가 필요한 항목입니다. 기준정보에 확인된 LOT 캐시값만 반영하며 미확인은 0으로 처리하지 않습니다. 외주 분할 실적은 네 파일에 없어 외주율을 만들지 않습니다.''')
        st.json(master['_provenance'])

def query_form(data,page):
    rows=data['records'];dates=[r['date'] for r in rows];start=min(dates);end=max(dates)
    with st.container(border=True):
        a,b,c,d=st.columns([1.1,1.1,1.4,1.5])
        begin=a.date_input('시작일',date.fromisoformat(start),key='sic_start_'+page);finish=b.date_input('종료일',date.fromisoformat(end),key='sic_end_'+page)
        grain=c.selectbox('표시 주기',['mixed','year','quarter','month','week'],format_func=lambda x:{'mixed':'연도 · 분기 · 월 · 주','year':'연도','quarter':'분기','month':'월','week':'주차 (일~토)'}[x],key='sic_grain_'+page)
        with d.popover('고객사 선택',use_container_width=True):
            opts=sorted({r['customer'] for r in rows});all_customers=st.checkbox('전체 고객사',True,key='sic_all_customers_'+page)
            chosen=[]
            for o in opts:
                if st.checkbox(o,True,key='sic_customer_'+page+o,disabled=all_customers):chosen.append(o)
            customers=opts if all_customers else chosen
        ns=st.columns(4);counts={}
        for col,key,label,n in zip(ns,['years','quarters','months','weeks'],['연도 수','분기 수','월 수','주 수'],[3,3,3,4]):counts[key]=int(col.number_input(label,0,60,n,key='sic_'+key+'_'+page))
        q={'start':begin.isoformat(),'end':finish.isoformat(),'grain':grain,'customers':customers,'customers_all':set(customers)==set(opts),'period_config':True,**counts}
        if page!='DASHBOARD':
            a,b=st.columns(2);q['stage']=a.selectbox('공정',STAGES,index=2,key='sic_stage_'+page)
            q['basis']=b.selectbox('집계 모집단',['공식 지표','선택 모집단 (개발 포함)'],key='sic_basis_'+page)
        # Independent multi-select branches, narrowed by selected stage in downstream widgets.
        with st.expander('층별 분류체계 조회 · 제품군 → 제품코드 / 유형 → 부적합',expanded=page in ('층별 분석','지표분석','LOT 이력')):
            a,b,c=st.columns(3)
            q['type']=a.multiselect('A/C Type',sorted({r['type'] for r in rows}),key='sic_type_'+page)
            q['segment']=b.multiselect('양산 / 개발',sorted({r['segment'] for r in rows}),key='sic_segment_'+page)
            q['group']=c.multiselect('제품군',sorted({r['group'] for r in rows}),key='sic_group_'+page)
            q['code']=st.multiselect('제품코드 (제품군과 함께 적용)',sorted({r['code'] for r in rows if (not q['group'] or r['group'] in q['group']) and r['customer'] in customers}),key='sic_code_'+page)
            a,b=st.columns(2);q['categories']=a.multiselect('부적합 유형',sorted({r['category'] for r in rows if r['category']}),key='sic_categories_'+page);q['defects']=b.multiselect('개별 부적합',sorted({r['defect'] for r in rows if r['defect'] and (not q['categories'] or r['category'] in q['categories'])}),key='sic_defects_'+page)
            more=st.columns(3)
            for i,k in enumerate(['axis','layer','cycle','tb','split','rough','risk','graphite','lam','chamber','batch_note']):q[k]=more[i%3].multiselect(DIMENSIONS[k],sorted({r[k] for r in rows}),key='sic_'+k+'_'+page)
            st.caption('미선택은 전체입니다. 제품군·코드 조건은 교집합입니다. 부적합 조건은 층별 그래프에서 선택항목 + 이 외로 표시하며 전체 분모를 유지합니다.')
        if page in ('층별 분석','지표분석'):
            q['dimension']=st.selectbox('층별 표현 기준',['category','defect','group','code','type','axis','layer','cycle','tb','risk','graphite','lam','chamber'],format_func=DIMENSIONS.get,key='sic_dim_'+page)
        applied=st.button('조회 적용',type='primary',key='sic_apply_'+page)
    key='sic_applied_'+page
    if key not in st.session_state or applied:
        if begin>finish:st.error('조회 시작일은 종료일 이전이어야 합니다.');st.stop()
        if sum(counts.values())==0:st.error('표시 기간 수를 하나 이상 지정하세요.');st.stop()
        st.session_state[key]=q
    return st.session_state[key]

def run(accounts,session,state,sha,user):
    st.title('HANA SiC Yield')
    st.caption('LOT Base · 폐기 지표 · Si와 독립된 기준정보 / 실적 / DATABASE · R09')
    if st.session_state.get('sic_saved'):st.success(st.session_state.pop('sic_saved'))
    page=st.sidebar.radio('SiC 메뉴',['DASHBOARD','층별 대시보드','층별 분석','지표분석','LOT 이력','기준정보','실적 업로드'],key='sic_page')
    master=json.loads((BASE/'sic_seed.json').read_text());master.update(state.get('sic_overrides',{}))
    if page=='기준정보':master_page(master,state,sha,accounts,session,user);return
    try:
        with st.spinner('SiC LOT 데이터 준비 중… 최초 1회만 엑셀을 읽습니다.'):
            files=remote_files(state['sic_source']['sha'],accounts.store.repo,accounts.store) if state.get('sic_source') else local_files(source_stats())
            raw=parsed(files);master_json=json.dumps(master,ensure_ascii=False,sort_keys=True)
            revision=hashlib.sha256(b''.join(files[k] for k in FILES)+master_json.encode()+(BASE/'sic_core.py').read_bytes()+(BASE/'sic_lot_reference.json').read_bytes()).hexdigest()
            data=model(revision,master_json,raw)
    except Exception as e:st.error('SiC 자료 준비 실패: '+str(e));return
    if page=='실적 업로드':sources_page(data,raw,master,files,state,sha,accounts,session,user);return
    q=query_form(data,page);rr=filtered(data['records'],q)
    st.caption('적용 기간 '+q['start']+' ~ '+q['end']+' · 고객사 '+('전체' if q['customers_all'] else ', '.join(q['customers']) or '선택 없음'))
    st.caption('최종 실적일: '+' / '.join(x['파일'].replace('.xlsx','')+' '+x['최종 일자'] for x in data['sources'])+' · 각 파일의 최종 발생일이며 조회 종료일의 완전성을 보증하지 않습니다.')
    if page=='LOT 이력':
        stage=q.get('stage');evidence=[r for r in rr if r['stage']==stage and (not q.get('categories') or r['category'] in q['categories']) and (not q.get('defects') or r['defect'] in q['defects'])]
        find=st.text_input('LOT / Ingot 검색',key='sic_lot_find')
        if find:evidence=[r for r in evidence if find.lower() in (r['lot']+' '+r['batch']).lower()]
        flat=flatten(evidence);st.dataframe(flat[:2000],hide_index=True,use_container_width=True);st.caption(f'{len(flat):,}건 중 최대 2,000건 표시. CSV는 전체입니다.')
        st.download_button('조회 LOT 전체 CSV',csv_bytes(flat),'SiC_LOT_조회.csv','text/csv');return
    if page=='DASHBOARD':
        a,rate,_=total(rr);cols=st.columns(4);cols[0].metric('총 폐기율','미산출' if rate is None else f'{rate:.2f}%')
        for col,s in zip(cols[1:],STAGES):col.metric(s+' 폐기율','미산출' if a[s]['rate'] is None else f"{a[s]['rate']:.2f}%",help=f"투입 환산수 {a[s]['input']:,} / 폐기 환산수 {a[s]['scrap']:,}")
        if rate is None:st.info('선택 조건에 분모가 없는 공정이 있어 총 폐기율을 계산하지 않습니다. CVD/H 반제품은 고객사 미지정일 수 있습니다.')
    if data['warnings']:
        with st.expander('분류·집계 확인사항'):st.write(' / '.join(data['warnings']));st.caption('공식 제외 사유는 LOT 이력에서 확인하고 기준정보에서 보완할 수 있습니다. 개발품 분석은 선택 모집단을 사용하세요.')
    chart_list=rendered_charts(revision,master_json,json.dumps(q,ensure_ascii=False,sort_keys=True),page,data)
    context='기간 '+q['start']+' ~ '+q['end']+' / 고객사 '+('전체' if q['customers_all'] else ', '.join(q['customers']) or '없음')+' / 모집단 '+q.get('basis','공식 지표')+' / '+(' · '.join(DIMENSIONS.get(k,k)+': '+', '.join(q[k]) for k in DIMENSIONS if isinstance(q.get(k),list) and q[k]) or '전체 분류')
    if page=='지표분석':
        stage=q['stage'];dim=q['dimension'];subset=[r for r in rr if r['stage']==stage];official=q['basis']=='공식 지표';whole=aggregate(subset,stage,official);summary=[]
        for value in sorted({r[dim] for r in subset}):
            aa=aggregate([r for r in subset if r[dim]==value],stage,official)
            # Defects are attached only to scrap: use common denominator for these dimensions.
            defect_dim=dim in ('category','defect');denom=whole['input'] if defect_dim else aa['input']
            summary.append({DIMENSIONS[dim]:value,'실적 환산수':None if defect_dim else aa['production'],'폐기 환산수':aa['scrap'],'분모':denom,'폐기율(%)':100*aa['scrap']/denom if denom else None,'전체율 기여(%p)':100*aa['scrap']/whole['input'] if whole['input'] else None})
        if dim in ('category','defect'):summary=[r for r in summary if r[DIMENSIONS[dim]]]
        st.dataframe(summary,hide_index=True,use_container_width=True)
        st.download_button('분석 CSV',csv_bytes(summary),'SiC_지표분석.csv','text/csv')
    viewer=components.declare_component('sic_charts',path=str(BASE/'component_sic'))
    viewer(payload={'charts':chart_list,'query':q,'page':page,'context':context},key='sic_chart_'+page,default=None)
