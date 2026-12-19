"""Only run with --network container:<disposable files20 IM>. No model bills."""
import sys,os,time,json,hashlib,hmac,base64,tempfile
from pathlib import Path
from types import SimpleNamespace as NS
sys.path.insert(0,'/app/de-client/enterprise16')
from worker16 import NativeDirect,NativePeer,Endpoint,encode
from model_bridge import ModelBridge
from resident_capability import Workspace
im=Endpoint('http://127.0.0.1:8080');api=Endpoint('http://127.0.0.1:8090')
t='a'*32;subject='b'*64;key=b'test-0123456789abcdef0123456789abcdef'
def admin(op,**data):return im.request('/'+op,encode(dict(data,tenant=t)),{'Authorization':'Bearer test-internal'})
def call(body=None,action='messages'):
    p=subject+'.v1.'+str(int(time.time()));proof=p+'.'+hmac.new(key,(p+'.api').encode(),hashlib.sha256).hexdigest()
    return api.request('/api/conversations/'+a['direct']+'/'+action,encode(body) if body else None,{'Authorization':'Bearer '+proof,'X-Company-Id':t})
admin('sync',name='QA',members=[dict(id='alice',name='Alice',active=True,weySubject=subject,weyRevision='v1')]);a=admin('enroll',employee='agent1',owner='alice',name='Agent',role='assistant',resident=True)
peer=NativePeer(NS(binding=a),im,a['token'])
with tempfile.TemporaryDirectory() as tmp:
    ws=Workspace(Path(tmp)/'files');host=NS(bridge=ModelBridge(tmp,'a'*64,'local'),workspace=ws,external=True,dsh_workspace=True,generation=1,_check=lambda _:None)
    direct=NativeDirect(host,peer,dict(a,tenant=t,employee='agent1',owner='alice'))
    for ext,marker in [('docx','Word-Proof-324'),('pptx','Slides-Proof-455'),('xlsx','Excel-Proof-602'),('pdf','PDF-Proof-114'),('bin','无法读取这种格式')]:
        raw=Path('dist/office20/sample.'+ext).read_bytes()
        def respond(job):
            assert ext!='bin' and marker in ws.read(job['files']).decode()
            return {'text':marker}
        host.respond=respond
        mid=call(dict(clientId='proof-'+ext,body='读取附件',file=dict(name='测试.'+ext,dataBase64=base64.b64encode(raw).decode())))['id']
        direct.next_poll=0;direct.poll()
        reply=[r for r in direct.rows() if r.get('quoted_message_id')==mid]
        assert len(reply)==1 and marker in reply[0]['body'],(ext,host.last_error)
        assert ws.read(mid+'.'+ext)==raw
        print('PASS original bytes, worker -> quoted reply',ext,len(raw))
    raw=os.urandom(27*1024*1024+37)
    name='大型数据.unusual'
    upload=call(dict(name=name,size=len(raw)),'uploads')['uploadId']
    for offset in range(0,len(raw),1048576):
        chunk=raw[offset:offset+1048576]
        assert call(dict(offset=offset,dataBase64=base64.b64encode(chunk).decode()),'uploads/'+upload)['offset']==offset+len(chunk)
    mid=call(dict(clientId='large-file',body='读取附件',file=dict(name=name,uploadId=upload)))['id']
    direct.next_poll=0;direct.poll()
    reply=[r for r in direct.rows() if r.get('quoted_message_id')==mid]
    assert len(reply)==1 and '完整保存' in reply[0]['body'],(host.last_error,len(reply))
    assert ws.read(mid+'.bin')==raw
    print('PASS >25 MiB arbitrary extension: IM, employee, byte equality, quoted feedback',len(raw))
