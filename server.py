"""Local Python dashboard server. Bind loopback by default; no cloud/CDN dependencies."""
import argparse
import csv
import getpass
import hashlib
import hmac
import io
import json
import os
import secrets
import shutil
import sqlite3
import threading
import time
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

APP_VERSION="2609V01"
from release_info import RELEASE_ID,RELEASE_DATE

import core
import reports
import chart_analysis
import excel_admin
import insights

ROOT=Path(__file__).resolve().parent
DB=ROOT/'data'/'dashboard.sqlite3'
SESSIONS={}
ATTEMPTS={}
LOCK=threading.RLock()

def password_hash(password,salt):
    return hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),300000).hex()

def create_user(db,username,password,role):
    if not username.strip() or len(password)<10: raise ValueError('계정명 필수, 비밀번호 10자 이상')
    salt=secrets.token_hex(16)
    with db:
        db.execute('INSERT INTO users VALUES(?,?,?,?)',(username.strip(),salt,password_hash(password,salt),role))
        core.audit(db,'local-admin','users',username,None,{'role':role},'서버 콘솔 계정 생성')

class Handler(BaseHTTPRequestHandler):
    server_version='SiDashboard/1.0'
    def log_message(self,fmt,*args):
        # Do not log request bodies, passwords, or cookies.
        print(time.strftime('%H:%M:%S'),fmt%args)

    def send(self,value,status=200,ctype='application/json; charset=utf-8',cookie=None,filename=None):
        data=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'")
        if filename:self.send_header('Content-Disposition','attachment; filename="'+filename+'"')
        if cookie:self.send_header('Set-Cookie',cookie)
        try:
            self.end_headers();self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # Browser navigated away while the response was being sent.

    def session(self):
        c=SimpleCookie();c.load(self.headers.get('Cookie',''));token=c.get('session')
        token=token.value if token else '';s=SESSIONS.get(token)
        if not s or s['expires']<time.time():return None
        return s

    def do_GET(self):
        path=urlparse(self.path).path
        if path in ('/','/index.html','/app.js','/style.css'):
            name='index.html' if path=='/' else path[1:]
            ctype={'index.html':'text/html; charset=utf-8','app.js':'text/javascript; charset=utf-8','style.css':'text/css; charset=utf-8'}[name]
            return self.send((ROOT/'static'/name).read_bytes(),ctype=ctype)
        if path=='/api/template':
            template=ROOT/'templates'/'Si_기준정보_목표_업로드양식.xlsx'
            if not template.is_file():return self.send({'error':'엑셀 양식 파일이 없습니다. 새 ZIP의 templates 폴더를 서버 폴더에 복사한 뒤 다시 시도하세요.'},503)
            return self.send(template.read_bytes(),ctype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',filename='Si_Master_Target_Template.xlsx')
        if path=='/api/health':return self.send({'status':'ok','app_version':APP_VERSION})
        s=self.session()
        with core.connect(DB) as db:
            if path=='/api/me':
                return self.send({k:s[k] for k in ('username','role','csrf')} if s else
                  {'username':'게스트','role':'guest','csrf':'','setup_available':not db.execute('SELECT COUNT(*) FROM users').fetchone()[0] and self.client_address[0]=='127.0.0.1'})
            if path=='/api/meta':return self.send(dict(core.metadata(db),app_version=APP_VERSION,release_id=RELEASE_ID,release_date=RELEASE_DATE))
            if path=='/api/audit':
                return self.send([dict(r) for r in db.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 2000')])
        self.send({'error':'경로 없음'},404)

    def do_POST(self):
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length>15_000_000: return self.send({'error':'요청이 너무 큽니다.'},413)
            # Same-origin JSON only, plus token for all authenticated requests.
            if not self.headers.get('Content-Type','').startswith('application/json'):return self.send({'error':'JSON만 지원'},415)
            origin=self.headers.get('Origin')
            if origin and urlparse(origin).netloc!=self.headers.get('Host'):return self.send({'error':'교차 출처 요청 거부'},403)
            q=json.loads(self.rfile.read(length));path=urlparse(self.path).path
            known={'/api/setup','/api/login','/api/logout','/api/save','/api/reload','/api/dashboard','/api/stratified','/api/analysis','/api/export','/api/explore','/api/layer','/api/impact','/api/mix','/api/excel-preview','/api/excel-commit','/api/scrap-download'}
            if path not in known:return self.send({'error':'지원하지 않는 요청입니다. 서버와 static 폴더 버전을 확인하고 서버를 재시작하세요.'},404)
            with core.connect(DB) as db:
                if path=='/api/setup':
                    if self.client_address[0]!='127.0.0.1':return self.send({'error':'최초 계정은 서버 PC에서 등록하세요.'},403)
                    with LOCK:
                        if db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:return self.send({'error':'이미 계정이 있습니다. 기존 계정으로 로그인하세요.'},409)
                        if q.get('password')!=q.get('confirm'):raise ValueError('비밀번호 확인이 일치하지 않습니다.')
                        create_user(db,q.get('username',''),q.get('password',''),'admin')
                    path='/api/login'
                if path=='/api/login':
                    ip=self.client_address[0];attempts=[t for t in ATTEMPTS.get(ip,[]) if t>time.time()-300]
                    if len(attempts)>=10:return self.send({'error':'로그인 시도가 많습니다. 5분 후 다시 시도하세요.'},429)
                    user=db.execute('SELECT * FROM users WHERE username=?',(q.get('username','').strip(),)).fetchone()
                    if not user or not hmac.compare_digest(password_hash(q.get('password',''),user['salt']),user['password_hash']):
                        ATTEMPTS[ip]=attempts+[time.time()];return self.send({'error':'계정 또는 비밀번호를 확인하세요.'},401)
                    ATTEMPTS.pop(ip,None);token=secrets.token_urlsafe(32)
                    SESSIONS[token]={'username':user['username'],'role':user['role'],'csrf':secrets.token_urlsafe(32),'expires':time.time()+28800}
                    return self.send({k:SESSIONS[token][k] for k in ('username','role','csrf')},cookie=f'session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800')
                s=self.session()
                readonly=path in ('/api/dashboard','/api/stratified','/api/analysis','/api/export','/api/explore','/api/layer','/api/impact','/api/mix','/api/excel-preview','/api/scrap-download')
                if not readonly:
                    if not s:return self.send({'error':'수정하려면 로그인하세요.'},401)
                    if not hmac.compare_digest(self.headers.get('X-CSRF-Token',''),s['csrf']):return self.send({'error':'요청 검증 실패'},403)
                if path=='/api/logout':
                    for t in list(SESSIONS):
                        if SESSIONS[t] is s:SESSIONS.pop(t)
                    return self.send({'ok':True},cookie='session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
                if path=='/api/scrap-download':return self.send(chart_analysis.scrap_csv(db,q,ROOT/'input'),ctype='text/csv; charset=utf-8',filename='Si_Scrap_Detail.csv')
                if path=='/api/excel-preview':return self.send(excel_admin.preview(db,q))
                if path=='/api/excel-commit':
                    if s['role']=='viewer':return self.send({'error':'수정 권한이 없습니다.'},403)
                    return self.send(excel_admin.commit(db,s['username'],q))
                if path=='/api/save':
                    if s['role']=='viewer':return self.send({'error':'수정 권한이 없습니다.'},403)
                    return self.send(core.save_edit(db,s['username'],q['entity'],q))
                if path=='/api/reload':
                    if s['role']!='admin':return self.send({'error':'관리자만 재수집할 수 있습니다.'},403)
                    with LOCK:
                        backup=ROOT/'backups';backup.mkdir(exist_ok=True)
                        with core.connect(backup/f'dashboard-{time.time_ns()}.sqlite3') as dst:db.backup(dst)
                        result=core.import_files(db,ROOT/'input',s['username'])
                        core.sync_details(db,ROOT/'input',force=True)
                        core.sync_categories(db,ROOT/'input')
                        return self.send(result)
                if path in ('/api/dashboard','/api/stratified','/api/analysis','/api/export','/api/explore','/api/layer','/api/impact','/api/mix'):
                    core.date.fromisoformat(q['start']);core.date.fromisoformat(q['end'])
                    if q['start']>q['end']:raise ValueError('시작일은 종료일 이전이어야 합니다.')
                    if path=='/api/export':
                        q=core.resolve_defect_filters(db,q)
                        rows=core.selected(db,q)
                        output=io.StringIO();fields=['date','code','product_name','segment','product_group','difficulty','production','scrap','defect','defect_group','source','source_row','lot']
                        writer=csv.DictWriter(output,fieldnames=fields,extrasaction='ignore');writer.writeheader()
                        for r in rows:
                            if q.get('defects') and r['scrap'] and r['defect_group' if q.get('defect_mode','group')=='group' else 'defect'] not in q['defects']:continue
                            safe={k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in r.items()};writer.writerow(safe)
                        return self.send(('\ufeff'+output.getvalue()).encode(),ctype='text/csv; charset=utf-8')
                    fn={'/api/dashboard':core.dashboard,'/api/stratified':reports.stratified_dashboard,'/api/analysis':core.analysis,'/api/explore':insights.explore,'/api/layer':reports.layer,'/api/impact':reports.impact,'/api/mix':reports.mix}[path]
                    return self.send(fn(db,q))
                return self.send({'error':'경로 없음'},404)
        except (ValueError,KeyError,TypeError,sqlite3.IntegrityError) as e:self.send({'error':str(e)},400)
        except Exception as e:
            import traceback;traceback.print_exc();self.send({'error':'처리 중 오류가 발생했습니다. 서버 로그를 확인하세요.'},500)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8501);parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--import-data',action='store_true');parser.add_argument('--create-user',action='store_true');parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args();DB.parent.mkdir(exist_ok=True)
    with core.connect(DB) as db:
        core.schema(db)
        if args.import_data or not db.execute('SELECT COUNT(*) FROM facts').fetchone()[0]:
            print('Excel 자료를 수집합니다. 최초 실행은 잠시 기다려 주세요.')
            print(core.import_files(db,ROOT/'input'))
        if args.create_user:
            print('로컬 콘솔에서 계정을 생성합니다. 비밀번호는 저장 시 해시 처리됩니다.')
            username=input('계정명: ').strip();pwd=getpass.getpass('비밀번호 (10자 이상): ')
            if pwd!=getpass.getpass('비밀번호 확인: '):raise ValueError('비밀번호 불일치')
            role=input('권한 (admin/editor/viewer, 기본 admin): ').strip() or 'admin'
            create_user(db,username,pwd,role)
            if args.create_user:return
        core.migrate_classes(db,ROOT/'input')
        core.sync_details(db,ROOT/'input')
        core.sync_categories(db,ROOT/'input')
        import diagnostics
        diagnostics.sync_context(db,ROOT/'input')
    if args.host!='127.0.0.1':
        print('주의: 외부 접속은 사내 방화벽과 HTTPS 역방향 프록시를 구성한 후 사용하세요. 기본 제공 서버는 로컬 검토용입니다.')
    url=f'http://127.0.0.1:{args.port}';print(f'실행 중: {url} / 종료 Ctrl+C')
    httpd=ThreadingHTTPServer((args.host,args.port),Handler)
    if not args.no_browser:threading.Timer(1,lambda:webbrowser.open(url)).start()
    try:httpd.serve_forever()
    except KeyboardInterrupt:pass
    finally:httpd.server_close()

if __name__=='__main__':main()
