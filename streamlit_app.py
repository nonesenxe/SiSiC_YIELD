"""Individual accounts and permissions; raw Excel remains in the GitHub repository."""
from pathlib import Path
import hashlib,json,time
import streamlit as st
import streamlit.components.v1 as components
from repository_engine import AuthorizedEngine,manifest
from account_store import Accounts,GitHubStore,public_user
from release_info import RELEASE_ID,RELEASE_DATE,PATCH_NOTES
BASE=Path(__file__).resolve().parent
st.set_page_config(page_title='HANA Si / SiC Yield · '+RELEASE_ID,layout='wide',initial_sidebar_state='expanded')
st.markdown('<style>.block-container{max-width:none;padding-top:3.5rem}iframe{border:0}html,body,[data-testid="stApp"]{font-family:"Malgun Gothic",sans-serif} [data-testid="stMarkdownContainer"] p{font-size:17px}</style>',unsafe_allow_html=True)
release_header=st.empty()
release_header.markdown(f'<div style="text-align:right;color:#526780;font-size:14px">수정일 {RELEASE_DATE} · 버전 <strong>{RELEASE_ID}</strong></div>',unsafe_allow_html=True)
@st.cache_resource
def account_service(settings,bootstrap):return Accounts(GitHubStore(settings),bootstrap)
try:
    accounts=account_service(dict(st.secrets['github_state']),dict(st.secrets['bootstrap_admin']))
except Exception as e:
    st.title('HANA Si Yield · 계정 저장 설정')
    st.info('README.md의 새 Secrets 설정을 적용하세요. 공통 접속 비밀번호는 더 이상 사용하지 않습니다. 계정 보관용 비공개 GitHub 저장소와 Contents 쓰기 토큰이 필요합니다.')
    st.error('계정 저장소 초기화 실패. 저장소·토큰 권한·초기 관리자 설정을 확인하세요.');st.stop()
session=st.session_state.get('account')
if session:
    try:
        state,sha=accounts.read();user=accounts.require(state,session)
    except PermissionError as e:
        st.session_state.clear();st.warning(str(e));session=None
    except Exception:
        st.error('계정 저장소에 연결하지 못했습니다. 연결 복구 후 다시 시도하세요.');st.stop()
if not session:
    st.title('HANA Si Yield')
    login,signup=st.tabs(['로그인','회원가입'])
    with login:
        with st.form('login',clear_on_submit=True):
            uid=st.text_input('아이디');pwd=st.text_input('비밀번호',type='password');ok=st.form_submit_button('로그인',type='primary')
        if ok:
            try:st.session_state.account=accounts.login(uid,pwd);st.rerun()
            except (ValueError,PermissionError) as e:st.error(str(e))
            except Exception:st.error('로그인 저장소 연결 실패. 잠시 후 다시 시도하세요.')
    with signup:
        st.caption('가입 후 관리자 승인을 받으면 조회할 수 있습니다. 수정 권한은 관리자가 별도로 부여합니다.')
        with st.form('signup',clear_on_submit=True):
            uid=st.text_input('새 아이디 (영문 소문자·숫자·_.-, 3~40자)');name=st.text_input('이름');pwd=st.text_input('새 비밀번호 (10자 이상)',type='password');confirm=st.text_input('비밀번호 확인',type='password');ok=st.form_submit_button('가입 신청')
        if ok:
            try:
                if pwd!=confirm:raise ValueError('비밀번호 확인이 일치하지 않습니다.')
                if time.time()-st.session_state.get('registered_at',0)<60:raise ValueError('잠시 후 다시 시도하세요.')
                accounts.register(uid,name,pwd);st.session_state.registered_at=time.time();st.success('가입 신청을 저장했습니다. 관리자 승인 후 로그인하세요.')
            except (ValueError,PermissionError) as e:st.error(str(e))
            except Exception:st.error('가입 신청 저장 실패. 잠시 후 다시 시도하세요.')
    st.stop()
with st.sidebar:
    st.subheader(user['name']+' 님')
    st.caption(session['username']+' · '+('관리자' if user['admin'] else '사용자'))
    st.write('기준정보 수정: '+('가능' if user['admin'] or user['master'] else '불가'))
    st.write('목표 수정: '+('가능' if user['admin'] or user['targets'] else '불가'))
    page=st.radio('메뉴',['대시보드','내 계정']+(['계정·권한 관리'] if user['admin'] else []))
    if st.button('로그아웃'):st.session_state.clear();st.rerun()
    st.caption('Si 엑셀은 GitHub input에서, SiC는 전용 실적 업로드에서 갱신합니다. 앱의 기준정보·목표 저장은 계정 저장소에 별도로 보존됩니다.')
if page=='내 계정':
    st.title('비밀번호 변경')
    with st.form('password',clear_on_submit=True):
        old=st.text_input('현재 비밀번호',type='password');new=st.text_input('새 비밀번호 (10자 이상)',type='password');confirm=st.text_input('새 비밀번호 확인',type='password');ok=st.form_submit_button('변경')
    if ok:
        try:
            if new!=confirm:raise ValueError('비밀번호 확인이 일치하지 않습니다.')
            accounts.change_password(session,old,new);st.session_state.clear();st.rerun()
        except (ValueError,PermissionError) as e:st.error(str(e))
    st.stop()
if page=='계정·권한 관리':
    st.title('계정·권한 관리');st.caption('접속 허용을 체크하면 가입 승인이 완료됩니다. 기준정보와 목표 권한은 독립적으로 지정합니다. 권한 변경 시 해당 사용자는 다시 로그인해야 합니다.')
    if not user['admin']:st.error('관리자 권한이 필요합니다.');st.stop()
    permissions_tab,patch_tab=st.tabs(['계정·권한','업데이트 패치노트'])
    with permissions_tab:
        rows=[{'아이디':uid,'이름':u['name'],'접속 허용':u['active'],'관리자':u['admin'],'기준정보 수정':u['master'],'목표 수정':u['targets']} for uid,u in state['users'].items()]
        st.dataframe(rows,hide_index=True,use_container_width=True)
        target=st.selectbox('설정할 계정',list(state['users']));u=state['users'][target]
        with st.form('permissions-'+target+'-'+str(u['version'])):
            active=st.checkbox('접속 허용 (가입 승인)',u['active']);admin=st.checkbox('관리자 (계정 관리 및 모든 수정)',u['admin']);master=st.checkbox('기준정보 수정 허용',u['master']);targets=st.checkbox('목표 수정 허용',u['targets']);save=st.form_submit_button('권한 저장',type='primary')
        if save:
            try:accounts.permissions(session,target,dict(active=active,admin=admin,master=master,targets=targets));st.rerun()
            except (ValueError,PermissionError) as e:st.error(str(e))
        with st.expander('선택 계정 비밀번호 재설정'):
            with st.form('reset',clear_on_submit=True):
                pwd=st.text_input('임시 비밀번호 (10자 이상)',type='password');confirm=st.text_input('임시 비밀번호 확인',type='password');reset=st.form_submit_button('비밀번호 재설정')
            if reset:
                try:
                    if pwd!=confirm:raise ValueError('비밀번호 확인이 일치하지 않습니다.')
                    accounts.reset_password(session,target,pwd);st.success('재설정했습니다. 사용자에게 별도로 전달하고 본인 계정에서 변경하도록 안내하세요.')
                except (ValueError,PermissionError) as e:st.error(str(e))
        with st.expander('관리 이력'):
            st.dataframe([a for a in reversed(state['audit']) if 'action' in a],use_container_width=True)
    with patch_tab:
        st.subheader('업데이트 패치노트')
        st.caption('현재 적용 버전 '+RELEASE_ID+' · 수정일 '+RELEASE_DATE+' · 프로그램에 포함된 읽기 전용 변경 기록입니다.')
        for i,patch in enumerate(PATCH_NOTES):
            with st.expander(patch['version']+' · '+patch['date']+' · '+patch['title'],expanded=i==0):
                for change in patch['changes']:st.markdown('- '+change)
                st.info(patch['notes'])
    st.stop()
material=st.radio('지표 선택', ['Si','SiC'], horizontal=True, key='material')
if material=='SiC':
    from sic_ui import run
    run(accounts,session,state,sha,user)
    st.stop()

@st.cache_resource(max_entries=2)
def load(revision,_accounts,seed_revision,software_revision):return AuthorizedEngine(BASE,revision,_accounts)
@st.cache_data(max_entries=4,show_spinner=False)
def software_hash(stats):
    return hashlib.sha256(b''.join(Path(path).read_bytes() for path,*_ in stats)).hexdigest()
try:
    software_revision=software_hash(tuple((str(p),p.stat().st_size,p.stat().st_mtime_ns,p.stat().st_ctime_ns) for p in sorted(list(BASE.glob('*.py'))+list((BASE/'component').rglob('*'))) if p.is_file()))
    revision=manifest(BASE/'input')
    with st.spinner('엑셀 집계 중입니다. 최초 실행에는 시간이 걸릴 수 있습니다.'):engine=load(revision,accounts,hashlib.sha256((BASE/'target_seed.json').read_bytes()).hexdigest() if (BASE/'target_seed.json').exists() else '',software_revision)
    engine.accounts=accounts
except Exception as e:st.error('엑셀 집계 실패: '+str(e));st.stop()
with __import__('core').connect(engine.root/'data/dashboard.sqlite3') as cutoff_db:
    cutoff=cutoff_db.execute("SELECT MAX(end) FROM sources WHERE kind='생산'").fetchone()[0]
release_header.markdown(f'<div style="text-align:right;color:#526780;font-size:14px">CUT-OFF {cutoff.replace("-", "")} · 수정일 {RELEASE_DATE} · 버전 <strong>{RELEASE_ID}</strong></div>',unsafe_allow_html=True)
st.caption(RELEASE_ID+' · 최근 월·흐름 분석 · 개인 계정 / 권한 관리 · 그래프 아래까지 페이지를 스크롤해 조회하세요.')
ui=components.declare_component('repository_dashboard',path=str(BASE/'component'))
identity=hashlib.sha256(json.dumps([revision,software_revision,session['username'],session['version']],ensure_ascii=False).encode()).hexdigest()[:20]
if st.session_state.get('ui_id')!=identity:
    st.session_state.ui_id=identity;st.session_state.pop('response',None);st.session_state.pop('processed',None)
request=ui(response=st.session_state.get('response'),key='ui-'+identity,default=None)
if request and request.get('id')!=st.session_state.get('processed'):
    st.session_state.response=engine.request(request,session,verified_state=(state,sha));st.session_state.processed=request['id'];st.rerun()
