"""Read-only dashboard rebuilt from Git-tracked Excel; no remote writes or tokens."""
import base64,hashlib,io,json,re,shutil,tempfile
from functools import lru_cache
from collections import OrderedDict
from email.message import Message
from pathlib import Path
import core,server,excel_admin

GET={'/api/me','/api/meta','/api/audit','/api/template','/api/health'}
POST={'/api/dashboard','/api/stratified','/api/analysis','/api/export','/api/explore','/api/layer','/api/impact','/api/mix','/api/scrap-download'}
MASTER='기준정보 및 그래프의 예시.xlsx'
OVERRIDE='기준정보_목표.xlsx'

@lru_cache(maxsize=128)
def file_digest(path,size,mtime,ctime):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def manifest(folder):
    files=sorted(Path(folder).glob('*.xlsx'))
    if not files:raise ValueError('GitHub의 input 폴더에 연도별 생산실적·폐기현황과 기준정보 원본을 올려주세요.')
    seen=set();items=[]
    for p in files:
        match=re.fullmatch(r'(\d{2}|\d{4})년 (생산실적|폐기현황)\.xlsx',p.name)
        if not match and p.name not in (MASTER,OVERRIDE,"기준정보.xlsx","목표관리.xlsx"):raise ValueError('지원하지 않는 파일명: '+p.name)
        if match:
            year=int(match[1]);year=year+2000 if year<100 else year
            key=(year,match[2])
            if key in seen:raise ValueError('같은 연도가 중복되었습니다: '+p.name)
            seen.add(key)
        items.append((p.name,file_digest(str(p.resolve()),p.stat().st_size,p.stat().st_mtime_ns,p.stat().st_ctime_ns)))
    if not (Path(folder)/MASTER).exists():raise ValueError(MASTER+' 파일이 필요합니다.')
    return tuple(items)

class RepositoryEngine:
    def __init__(self,base,revision):
        self.lock=server.LOCK;self.root=Path(tempfile.mkdtemp(prefix='si-excel-'));self.revision=revision
        (self.root/'data').mkdir();shutil.copytree(Path(base)/'input',self.root/'input');shutil.copytree(Path(base)/'templates',self.root/'templates')
        try:
            if manifest(self.root/'input')!=revision:raise ValueError('원본이 변경 중입니다. 다시 조회하세요.')
            with core.connect(self.root/'data/dashboard.sqlite3') as db:
                core.schema(db);core.import_files(db,self.root/'input','GitHub Excel')
                core.migrate_classes(db,self.root/'input');core.sync_details(db,self.root/'input');core.sync_categories(db,self.root/'input')
                import diagnostics
                diagnostics.sync_context(db,self.root/'input')
                import customers
                customers.sync(db,self.root/'input')
                for filename,kinds in [(OVERRIDE,['master','targets']),('기준정보.xlsx',['master']),('목표관리.xlsx',['targets'])]:
                    override=self.root/'input'/filename
                    if not override.exists():continue
                    for kind in kinds:
                        q={'kind':kind,'file':base64.b64encode(override.read_bytes()).decode(),'reason':'GitHub 관리 엑셀에서 재구성'}
                        plan=excel_admin.preview(db,q)
                        if plan['errors']:raise ValueError(' / '.join(plan['errors'][:5]))
                        excel_admin.commit(db,'GitHub Excel',{**q,'snapshot':plan['snapshot'],'file_hash':plan['file_hash']})
        except Exception:
            shutil.rmtree(self.root,ignore_errors=True);raise
    def request(self,req):
        path=req.get('path');method=req.get('method','GET')
        def response(data,status=200,ctype='application/json; charset=utf-8'):
            payload=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
            return dict(id=req.get('id'),status=status,content_type=ctype,data=base64.b64encode(payload).decode())
        if not ((method=='GET' and path in GET) or (method=='POST' and path in POST)):
            return response({'error':'GitHub의 input 엑셀을 수정하고 Commit changes로 저장하세요. 앱은 조회 전용입니다.'},403)
        with self.lock:
            server.ROOT=self.root;server.DB=self.root/'data/dashboard.sqlite3'
            h=server.Handler.__new__(server.Handler);h.path=path;h.headers=Message();h.client_address=('repository-viewer',0)
            body=json.dumps(req.get('body') or {},ensure_ascii=False).encode();h.headers['Content-Length']=str(len(body));h.headers['Content-Type']='application/json';h.rfile=io.BytesIO(body)
            result={}
            def send(value,status=200,ctype='application/json; charset=utf-8',**kwargs):result.update(response(value,status,ctype))
            h.send=send
            (h.do_GET if method=='GET' else h.do_POST)()
            return result

class AuthorizedEngine(RepositoryEngine):
    """Apply persistent overlays to immutable Excel base under the shared DB lock."""
    TABLES={'product_customers':('code',),'segment_history':('code','effective_date'),'products':('code',),'product_details':('code',),'defects':('name',),'targets':('period','scope','product_group'),'target_classes':('period','scope','product_group','difficulty')}
    def __init__(self,base,revision,accounts):
        super().__init__(base,revision);self.accounts=accounts;self.applied_sha=None;self.responses=OrderedDict()
        seed=Path(base)/'target_seed.json';self.seed=json.loads(seed.read_text()) if seed.exists() else None
        self.reference=Path(base)/'reference'/'목표반영용.xlsx'
        with core.connect(self.root/'data/dashboard.sqlite3') as db:
            self.baseline={t:[dict(r) for r in db.execute('SELECT * FROM '+t)] for t in self.TABLES}
    def apply_state(self,db,state):
        for t,keys in self.TABLES.items():
            db.execute('DELETE FROM '+t)
            for row in self.baseline[t]:self.insert(db,t,row)
        for t,rows in state['overrides'].items():
            if t not in self.TABLES:raise ValueError('저장된 수정 대상 오류')
            keys=self.TABLES[t]
            for key,row in rows.items():
                vals=json.loads(key);db.execute('DELETE FROM '+t+' WHERE '+' AND '.join(k+'=?' for k in keys),vals)
                if row is not None:self.insert(db,t,row)
        db.execute('DELETE FROM audit')
        for a in state['audit']:
            if 'entity' in a:
                db.execute('INSERT INTO audit(at,actor,entity,item,before_json,after_json,reason) VALUES(?,?,?,?,?,?,?)',(a['at'],a['actor'],a['entity'],a['item'],a['before_json'],a['after_json'],a['reason']))
        db.commit()
    @staticmethod
    def insert(db,t,row):
        cols=list(row);db.execute('INSERT INTO '+t+' ('+','.join(cols)+') VALUES('+','.join('?' for _ in cols)+')',[row[k] for k in cols])
    def rows(self,db):
        return {t:{json.dumps([r[k] for k in keys],ensure_ascii=False):dict(r) for r in db.execute('SELECT * FROM '+t)} for t,keys in self.TABLES.items()}
    def request(self,req,session=None,verified_state=None):
        from account_store import audit,StoreError
        def result(value,status=200,ctype='application/json; charset=utf-8'):
            raw=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False,allow_nan=False).encode()
            return dict(id=req.get('id'),status=status,content_type=ctype,data=base64.b64encode(raw).decode())
        path=req.get('path');method=req.get('method','GET');q=req.get('body') or {}
        writes={'/api/save','/api/excel-commit','/api/targets-save'};editing=writes|{'/api/excel-preview'}
        if not ((method=='GET' and path in GET) or (method=='POST' and path in POST|editing|{'/api/config-download'})):
            return result({'error':'지원하지 않는 요청입니다.'},403)
        with self.lock:
            try:
                state,sha=verified_state if verified_state is not None else self.accounts.read();user=self.accounts.require(state,session)
                if path in editing:
                    entity='targets' if path=='/api/targets-save' else q.get('entity') if path=='/api/save' else q.get('kind')
                    if entity not in ('targets','master','products','defects','segment_history'):raise ValueError('수정 대상 오류')
                    self.accounts.require(state,session,'targets' if entity=='targets' else 'master')
                if path in writes:
                    import hmac
                    if not hmac.compare_digest(req.get('csrf',''),session['csrf']):raise PermissionError('요청 검증 실패. 다시 로그인하세요.')
                if path=='/api/me':
                    return result({'username':session['username'],'role':'admin' if user['admin'] else 'editor' if user['master'] or user['targets'] else 'viewer','csrf':session['csrf'],'permissions':{'master':user['admin'] or user['master'],'targets':user['admin'] or user['targets']}})
                server.ROOT=self.root;server.DB=self.root/'data/dashboard.sqlite3'
                with core.connect(server.DB) as db:
                    if self.applied_sha!=sha:
                        self.apply_state(db,state);self.applied_sha=sha;self.responses.clear()
                    if self.seed and self.seed['id'] not in state.get('target_imports',[]) and user['admin']:
                        audit_first=db.execute('SELECT COALESCE(MAX(id),0) FROM audit').fetchone()[0]
                        for seedrow in self.seed['rows']:
                            table='targets' if seedrow['difficulty']=='전체' else 'target_classes';keys=self.TABLES[table]
                            vals=[seedrow[k] for k in keys];key=json.dumps(vals,ensure_ascii=False)
                            old=db.execute('SELECT version FROM '+table+' WHERE '+' AND '.join(k+'=?' for k in keys),vals).fetchone()
                            after=core.save_edit(db,session['username'],'targets',{**seedrow,'version':old[0] if old else 0,'reason':self.seed['file']+' / '+seedrow['source']+' / 배포시 1회 반영'})
                            state['overrides'].setdefault(table,{})[key]=after
                        for row in db.execute('SELECT * FROM audit WHERE id>?',(audit_first,)):
                            a=dict(row);a.pop('id');state['audit'].append(a)
                        state.setdefault('target_imports',[]).append(self.seed['id'])
                        sha=self.accounts.store.write(state,sha,'Import approved target workbook once')
                    cache_key=(sha,path,json.dumps(q,sort_keys=True,ensure_ascii=False))
                    cacheable=path in POST or path=='/api/meta'
                    if cacheable and cache_key in self.responses:
                        cached=dict(self.responses[cache_key]);cached['id']=req.get('id');return cached
                    before=self.rows(db) if path in writes else None
                    audit_start=db.execute('SELECT COALESCE(MAX(id),0) FROM audit').fetchone()[0]
                h=server.Handler.__new__(server.Handler);h.path=path;h.headers=Message();h.client_address=('authenticated-streamlit',0)
                raw=json.dumps(q,ensure_ascii=False).encode()
                if len(raw)>15_000_000:return result({'error':'요청 용량 초과'},413)
                h.headers['Content-Length']=str(len(raw));h.headers['Content-Type']='application/json';h.headers['X-CSRF-Token']=session['csrf'];h.rfile=io.BytesIO(raw)
                h.session=lambda:{'username':session['username'],'role':'editor','csrf':session['csrf']}
                response={}
                def send(value,status=200,ctype='application/json; charset=utf-8',**kwargs):response.update(result(value,status,ctype))
                h.send=send
                if path=='/api/config-download':
                    import excel_download
                    with core.connect(server.DB) as db:send(excel_download.export_wide(db,self.reference,q.get('year',2026)) if q.get('kind')=='targets' and q.get('format')=='wide' else excel_download.export(db,self.root/'templates',q.get('kind'),q.get('year',2026)),ctype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                elif path=='/api/targets-save':
                    rows=q.get('rows',[])
                    if not isinstance(rows,list) or not 1<=len(rows)<=510:raise ValueError('저장할 목표를 확인하세요.')
                    keys=[(r['period'],r['scope'],r['product_group'],r.get('difficulty','전체')) for r in rows]
                    if len(set(keys))!=len(keys):raise ValueError('중복 목표')
                    with core.connect(server.DB) as db:
                        for row in rows:core.save_edit(db,session['username'],'targets',{**row,'reason':q.get('reason')})
                    send({'updated':len(rows)})
                else:(h.do_GET if method=='GET' else h.do_POST)()
                if path in writes and response.get('status',500)<400:
                    with core.connect(server.DB) as db:
                        after=self.rows(db)
                        for t in self.TABLES:
                            for key in set(before[t])|set(after[t]):
                                if before[t].get(key)!=after[t].get(key):state['overrides'].setdefault(t,{})[key]=after[t].get(key)
                        for r in db.execute('SELECT * FROM audit WHERE id>? ORDER BY id',(audit_start,)):
                            item=dict(r);item.pop('id');state['audit'].append(item)
                    self.applied_sha=None;self.responses.clear()
                    self.accounts.store.write(state,sha,'Dashboard master/target update by '+session['username'])
                if cacheable and response.get('status',500)<400:
                    if len(self.responses)>=8:self.responses.popitem(last=False)
                    self.responses[cache_key]=dict(response)
                return response
            except PermissionError as e:return result({'error':str(e)},403)
            except (ValueError,KeyError) as e:
                self.applied_sha=None;self.responses.clear();return result({'error':str(e)},409)
            except Exception:
                self.applied_sha=None;self.responses.clear()
                return result({'error':'저장소 연결 또는 처리에 실패했습니다. 저장 완료로 처리하지 않았습니다. 다시 조회하세요.'},503)
