"""Private GitHub persistence. No plaintext passwords or browser-side tokens."""
import base64,copy,hashlib,hmac,json,re,secrets,threading,time
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
from urllib.parse import quote

class StoreError(ValueError):pass
class Conflict(StoreError):pass

class GitHubStore:
    def __init__(self,cfg):
        self.repo=cfg['repository'];self.branch=cfg.get('branch','main');self.path=cfg.get('path','dashboard-state.json');self.token=cfg['token']
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',self.repo) or not self.token or self.token.startswith('CHANGE_'):raise StoreError('GitHub 저장소와 토큰 설정을 확인하세요.')
        self.url='https://api.github.com/repos/'+self.repo
        # Account hashes must never be written to a public repository.
        if not self.call('GET',self.url).get('private'):raise StoreError('계정 저장소는 반드시 Private이어야 합니다.')
    def call(self,method,url,data=None):
        req=Request(url,data=None if data is None else json.dumps(data).encode(),method=method,headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'SiDashboard','Content-Type':'application/json'})
        try:
            with urlopen(req,timeout=20) as r:return json.load(r)
        except HTTPError as e:
            if e.code==404 and method=='GET' and '/contents/' in url:return None
            if e.code in (409,422):raise Conflict('다른 변경과 충돌했습니다. 화면을 새로고침하고 다시 시도하세요.') from None
            raise StoreError(f'GitHub 연결 실패 ({e.code}). 토큰·저장소·브랜치·권한을 확인하세요.') from None
        except (URLError,TimeoutError):raise StoreError('GitHub에 연결하지 못했습니다. 잠시 후 다시 시도하세요.') from None
    def read(self):
        obj=self.call('GET',self.url+'/contents/'+quote(self.path,safe='/')+'?ref='+quote(self.branch,safe=''))
        if obj is None:return None,None
        if obj.get('encoding')!='base64':raise StoreError('저장 파일 형식 또는 용량을 확인하세요.')
        state=json.loads(base64.b64decode(obj['content']))
        if state.get('schema')!=1 or not isinstance(state.get('users'),dict):raise StoreError('계정 저장 파일 형식 오류')
        return state,obj['sha']
    def write(self,state,sha,message):
        raw=json.dumps(state,ensure_ascii=False,separators=(',',':')).encode()
        if len(raw)>900000:raise StoreError('계정·이력 저장 파일이 900KB를 넘었습니다. 저장소 확장이 필요합니다. 변경을 저장하지 않았습니다.')
        data={'message':message,'content':base64.b64encode(raw).decode(),'branch':self.branch}
        if sha:data['sha']=sha
        return self.call('PUT',self.url+'/contents/'+quote(self.path,safe='/'),data)['content']['sha']

def password_record(password):
    if not isinstance(password,str) or not 10<=len(password)<=256:raise ValueError('비밀번호는 10~256자로 입력하세요.')
    salt=secrets.token_hex(16)
    return {'salt':salt,'hash':hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex()}
def matches(password,user):
    if not isinstance(password,str) or len(password)>256:return False
    return hmac.compare_digest(hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(user['salt']),600000).hex(),user['hash'])
def username(value):
    value=value.strip().lower()
    if not re.fullmatch(r'[a-z0-9_.-]{3,40}',value):raise ValueError('아이디는 영문 소문자·숫자·_.- 3~40자입니다.')
    return value

def audit(state,actor,action,before,after):
    state['audit'].append({'at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'actor':actor,'action':action,'before':before,'after':after})

def public_user(u):return {k:u[k] for k in ('name','active','admin','master','targets','version')}

class Accounts:
    def __init__(self,store,bootstrap):
        self.store=store;self.lock=threading.RLock()
        state,sha=store.read()
        if state is None:
            uid=username(bootstrap['username']);pwd=bootstrap['password']
            if pwd.startswith('CHANGE_'):raise ValueError('초기 관리자 비밀번호를 설정하세요.')
            state={'schema':1,'users':{uid:{**password_record(pwd),'name':bootstrap.get('name','관리자'),'active':True,'admin':True,'master':True,'targets':True,'version':1}},'overrides':{},'audit':[],'attempts':{}}
            audit(state,uid,'최초 관리자 생성',None,{'username':uid})
            store.write(state,None,'Initialize dashboard accounts')
    def read(self):
        state,sha=self.store.read()
        if state is None:raise StoreError('계정 저장 파일이 없습니다. 저장소를 확인하세요. 자동 초기화하지 않습니다.')
        return state,sha
    def require(self,state,session,permission=None):
        if not session or session.get('expires',0)<=time.time():raise PermissionError('다시 로그인하세요.')
        u=state['users'].get(session.get('username'))
        if not u or not u['active'] or u['version']!=session.get('version'):raise PermissionError('접속 권한이 변경되었습니다. 다시 로그인하세요.')
        if permission and not (u['admin'] or u.get(permission,False)):raise PermissionError('해당 수정 권한이 없습니다.')
        return u
    def register(self,uid,name,pwd):
        uid=username(uid);name=name.strip()
        if not 1<=len(name)<=60:raise ValueError('이름은 1~60자로 입력하세요.')
        record=password_record(pwd)
        with self.lock:
            state,sha=self.read()
            if uid in state['users']:raise ValueError('이미 사용 중인 아이디입니다.')
            if len(state['users'])>=1000:raise ValueError('등록 가능한 계정 수를 초과했습니다.')
            state['users'][uid]={**record,'name':name,'active':False,'admin':False,'master':False,'targets':False,'version':1}
            audit(state,uid,'가입 신청',None,{'name':name})
            self.store.write(state,sha,'Dashboard registration')
    def login(self,uid,pwd):
        uid=username(uid)
        with self.lock:
            state,sha=self.read();now=time.time()
            attempts={k:[t for t in v if t>now-300] for k,v in state['attempts'].items()};attempts={k:v for k,v in attempts.items() if v}
            if len(attempts.get(uid,[]))>=5:raise ValueError('로그인 시도가 많습니다. 5분 후 다시 시도하세요.')
            u=state['users'].get(uid)
            if not u or not matches(pwd,u):
                attempts.setdefault(uid,[]).append(now);state['attempts']=attempts
                self.store.write(state,sha,'Dashboard login throttle')
                raise ValueError('아이디 또는 비밀번호를 확인하세요.')
            if not u['active']:raise PermissionError('관리자 승인 대기 중이거나 접속이 중지된 계정입니다.')
            if uid in attempts:
                attempts.pop(uid);state['attempts']=attempts;self.store.write(state,sha,'Clear login throttle')
            return {'username':uid,'version':u['version'],'expires':now+28800,'csrf':secrets.token_urlsafe(32)}
    def permissions(self,session,uid,values):
        with self.lock:
            state,sha=self.read();self.require(state,session,'admin')
            before=public_user(state['users'][uid]);u=state['users'][uid]
            for k in ['active','admin','master','targets']:u[k]=bool(values[k])
            if not any(x['active'] and x['admin'] for x in state['users'].values()):raise ValueError('활성 관리자 한 명 이상을 유지해야 합니다.')
            u['version']+=1
            audit(state,session['username'],'권한 변경: '+uid,before,public_user(u));self.store.write(state,sha,'Dashboard permissions updated')
    def reset_password(self,session,uid,pwd):
        with self.lock:
            state,sha=self.read();self.require(state,session,'admin')
            state['users'][uid].update(password_record(pwd));state['users'][uid]['version']+=1
            audit(state,session['username'],'비밀번호 재설정: '+uid,None,None);self.store.write(state,sha,'Dashboard password reset')
    def change_password(self,session,current,new):
        with self.lock:
            state,sha=self.read();u=self.require(state,session)
            if not matches(current,u):raise ValueError('현재 비밀번호를 확인하세요.')
            u.update(password_record(new));u['version']+=1
            audit(state,session['username'],'본인 비밀번호 변경',None,None);self.store.write(state,sha,'Dashboard password changed')
