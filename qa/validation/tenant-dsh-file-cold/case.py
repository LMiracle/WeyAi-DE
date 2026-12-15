from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import base64,json,os,re,shutil,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];QA=HERE.parent;sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
w=rt.w;need=rt.need;enc=rt.encode;H=lambda b:sha256(b).hexdigest();emit=lambda k,v:rt.emit('observation',{k:v})

@contextmanager
def peer(calls,name,raw):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            calls.append('attempt')
            try:
                n=int(self.headers['Content-Length']);need(self.path=='/v1/chat/completions' and len(calls)==1 and 0<n<=131072,'UNEXPECTED_MODEL');data=self.rfile.read(n);v=json.loads(data);need(v['model']=='file-read-pilot' and not v.get('tools') and not v.get('functions') and v['stream'] is True and name.encode() in data and b'Confirm test file.' in data and raw not in data,'PACKET');body=b''.join(b'data: '+enc(dict(id='file-a08',model='file-read-pilot',object='chat.completion.chunk',choices=[dict(index=0,delta=delta,finish_reason=reason)]))+b'\n\n' for delta,reason in ((dict(role='assistant',content='FILE_OK'),None),({},'stop')))+b'data: [DONE]\n\n';self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);calls[0]='accepted'
            except Exception:self.send_error(400)
    with HTTPServer(('127.0.0.1',0),Handler) as s:
        th=Thread(target=s.serve_forever,daemon=True);th.start()
        try:yield s.server_port
        finally:s.shutdown();th.join(4);need(not th.is_alive(),'MODEL_STOP')

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('admitted_private_source');scope=dict(tenant='de-demo-org',workspace='A',employee='A-sales',instance='seat-'+nonce,room='dm-'+nonce);sid='de-'+H(enc(scope))[:24];raw=('A08 offline inspection\r\n'+nonce+'\r\n原始附件内容\r\n').encode();size=len(raw);sha=H(raw);ref=dict(attachmentId='sha256:'+sha,name='inspection.txt',bytes=size);alias=Path('dsh/attachments/v1/files')/sha[:2]/sha/ref['name'];canonical=Path('dsh/attachments/v1/file-objects')/sha[:2]/sha;log=Path('dsh/sessions/--work--')/sid/'session.v4.jsonl';calls=[]
    try:
        with TemporaryDirectory(dir='/tmp',prefix='file-a08-') as t:
            root=Path(t);svc=root/'svc';svc.mkdir();svc.chmod(0o755);active=root/'image';rt.materialize_runtime(active);inp=root/'source.txt';inp.write_bytes(raw);inp.chmod(0o444);trust=root/'seat';trust.mkdir();trust.chmod(0o755);binding=trust/'binding.json';binding.write_bytes(enc(scope));binding.chmod(0o444);grant_file=trust/'grant.json';modes={}
            for op in ('seed','read'):
                f=root/('mode-'+op);f.write_text(op);f.chmod(0o444);modes[op]=f
            for p in [ROOT/'de-client/employee/engine.py',ROOT/'de-client/conversation/dsh-file-reader.mjs',ROOT/'de-client/conversation/dsh-file-cold.mjs',HERE/'runtime.py',HERE/'fixture-plugin.mjs']:
                shutil.copyfile(p,svc/p.name);(svc/p.name).chmod(0o444)
            def start(op,label,port,add):
                work=root/label;work.mkdir(mode=0o700);os.chown(work,w.UID,rt.GID);cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--bind',str(work),'/work','--ro-bind',str(active),'/image','--ro-bind',str(modes[op]),'/qa-mode',*add,'--',*w.DROP,'/usr/bin/python3','-IB','/svc/runtime.py'];p=sp.run(cmd,input=enc(dict(session=sid,port=port)),capture_output=True,env=w.ENV,timeout=70,umask=0o022);r=json.loads(p.stdout);need(isinstance(r,dict),'CHILD_OUTPUT');
                if p.returncode:emit('child_error',r);raise ValueError('RUNTIME_'+op.upper())
                return work,r
            with peer(calls,ref['name'],raw) as port:
                rt.mark('native_file_save_and_prompt');work,r=start('seed','seed-work',port,['--ro-bind',str(inp),'/synthetic-input']);need(r['out']==dict(ok=True,ref=ref,path='/work/'+alias.as_posix()) and r['sdk_exit']==0 and calls==['accepted'],'SAVE_RESULT');mid=r['message'];emit('seed',dict(session=sid,message=mid,scope=scope,ref=ref,archive_sha256=rt.ARCHIVE_SHA,alias=alias.as_posix(),object=canonical.as_posix(),seed=r));logpath=work/log;data=logpath.read_bytes();lines=[json.loads(x) for x in data.splitlines()];user,=[x['data'] for x in lines if x['type']=='user/message' and x['data'].get('id')==mid];need(lines[0]['version']==4 and lines[0]['id']==sid and user['source']['kind']=='user' and [b for b in user['content'] if b['type']=='file']==[dict(type='file',attachment=ref)],'USER_REF');need((work/alias).samefile(work/canonical) and (work/alias).read_bytes()==inp.read_bytes()==raw,'SOURCE_OBJECT');grant=dict(format='de-dsh-file-read/1',scope=scope,session=sid,message=mid,grant_id='fixture-'+nonce,issued=int(time.time())-1,expires=int(time.time())+220,active=True,log_sha256=H(data),file=ref);grant_file.write_bytes(enc(grant));grant_file.chmod(0o444);emit('registration',dict(scope=scope,grant_sha256=H(enc(grant)),log_sha256=H(data),message=mid,source_sha256=sha,bytes=size,hard_link=True));rt.mark('cold_copy_only');copy=root/'frozen';copy.mkdir();
                for rel in (canonical,alias,log):
                    to=copy/rel;to.parent.mkdir(parents=True,exist_ok=True)
                    if rel==alias:os.link(copy/canonical,to)
                    else:shutil.copyfile(work/rel,to)
                    to.chmod(0o444)
                for p in [copy,*[x for x in copy.rglob('*') if x.is_dir()]]:p.chmod(0o755)
                need({p.relative_to(copy) for p in copy.rglob('*') if p.is_file()}=={alias,canonical,log} and not (work/alias).samefile(copy/alias),'COPY_SET');results={}
                def read(label,ok):
                    _,v=start('read',label,port,['--ro-bind',str(trust),'/seat','--ro-bind',str(copy),'/copy']);out=v.pop('out');need(v['methods']==['initialize','shutdown'] and v['sdk_exit']==0 and v['start']>r['exit_at'] and v['uid']==61124,'COLD_RPC');
                    if ok:need(set(out)=={'ok','bytes'} and out['ok'] is True and base64.b64decode(out['bytes'],validate=True)==raw,'VERIFIED_CONTENT')
                    else:need(out==dict(ok=False,error='ATTACHMENT_UNAVAILABLE'),'DENIAL')
                    results[label]=dict(**v,allowed=ok,released_bytes=size if ok else 0,released_sha256=sha if ok else None,model_requests=len(calls));emit('reads',results)
                read('correct',True);rt.mark('negative_copies');(copy/alias).unlink();read('missing_alias',False);need((copy/canonical).is_file(),'CANONICAL_IS_NOT_A_FALLBACK');(copy/alias).write_bytes(bytes([raw[0]^1])+raw[1:]);(copy/alias).chmod(0o444);read('same_length_wrong_bytes',False);(copy/alias).unlink();os.link(copy/canonical,copy/alias);grant_file.chmod(0o600);grant_file.write_bytes(enc(grant|dict(active=False)));grant_file.chmod(0o444);read('revoked_copy_grant',False);need((work/alias).read_bytes()==raw and H(logpath.read_bytes())==grant['log_sha256'] and len(calls)==1,'UNCHANGED');emit('preservation',dict(source_sha256=H((work/alias).read_bytes()),copy_sha256=H((copy/alias).read_bytes()),source_log_sha256=H(logpath.read_bytes()),copy_log_sha256=H((copy/log).read_bytes()),files_copied=3))
        need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',successful_cold_reads=1,refusals=3,cold_prompt_calls=0,cold_model_calls=0,formal_release=False))
    finally:emit('scripted_model',calls)
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(i.filename).name}:{i.lineno}' for i in traceback.extract_tb(e.__traceback__)[-5:]]));sys.exit(2)
