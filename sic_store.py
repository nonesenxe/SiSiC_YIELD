"""SiC sources are private immutable Git blobs; only their SHA enters account state."""
import base64,io,json,zipfile,copy
from pathlib import Path
from account_store import Conflict,audit
from sic_core import FILES,read_excel,validate_master

def source_bundle(files):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for kind,name in FILES.items():z.writestr(name,files[kind])
    return b.getvalue()
def unpack(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if set(z.namelist())!=set(FILES.values()):raise ValueError('SiC 원본 묶음은 실적 파일 4개여야 합니다.')
        if sum(x.file_size for x in z.infolist())>150_000_000:raise ValueError('파일 묶음 용량 초과')
        return {k:z.read(n) for k,n in FILES.items()}
def save_sources(accounts,session,files,expected_sha):
    # Validation precedes all remote writes. Failed CAS leaves old source pointer intact.
    for k,b in files.items():read_excel(b,k)
    blob=source_bundle(files)
    if len(blob)>40_000_000:raise ValueError('원본 묶음은 40MB 이내로 업로드하세요.')
    with accounts.lock:
        state,sha=accounts.read();accounts.require(state,session,'master')
        if sha!=expected_sha:raise Conflict('다른 사용자가 저장했습니다. 새로고침 후 원본을 다시 적용하세요.')
        obj=accounts.store.call('POST',accounts.store.url+'/git/blobs',{'content':base64.b64encode(blob).decode(),'encoding':'base64'})
        previous=state.get('sic_source',{});state['sic_source']={'sha':obj['sha'],'files':list(FILES.values())}
        audit(state,session['username'],'SiC 원본 4종 갱신',previous,state['sic_source'])
        accounts.store.write(state,sha,'Update SiC source snapshot')
def save_master(accounts,session,table,rows,master,expected_sha):
    candidate=copy.deepcopy(master);candidate[table]=rows;validate_master(candidate)
    with accounts.lock:
        state,sha=accounts.read();accounts.require(state,session,'targets' if table=='targets' else 'master')
        if sha!=expected_sha:raise Conflict('다른 변경과 충돌했습니다. 새로고침 후 다시 저장하세요.')
        state.setdefault('sic_overrides',{})[table]=rows
        audit(state,session['username'],'SiC 기준정보 '+table,None,{'rows':len(rows)})
        accounts.store.write(state,sha,'Update SiC master '+table)
