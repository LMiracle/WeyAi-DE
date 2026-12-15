from contextlib import contextmanager,closing
from hashlib import sha256
from http.server import HTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import json,os,re,shutil,sqlite3,subprocess as sp,sys,traceback
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];QA=HERE.parent;sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
w=rt.w;need=rt.need;enc=rt.encode;H=lambda b:sha256(b).hexdigest()

@contextmanager
def company():
    g=rt.g_im;old=g._prepare;original=g.AGENTS;g.AGENTS=(rt.EMPLOYEE,)
    def patched(helper,folder):
        old(helper,folder);p=folder/'resident.sh';s=p.read_text();key='stage=postgres\n';need(s.count(key)==1,'FIXTURE_PATCH');p.write_text(s.replace(key,'(cd "$M/test"; git apply --check "$project/de-im/patches/member-retained-dm-read.patch"; git apply "$project/de-im/patches/member-retained-dm-read.patch")\n'+key));p=folder/'host.fixture';s=p.read_text();k="app.use('/api',api);";need(s.count(k)==1,'FIXTURE_WIRE');p.write_text(s.replace(k,"app.use((req,res,next)=>{if(req.path.startsWith('/api/de-retained-dm/'))res.once('finish',()=>appendFileSync('../home/read-wire',JSON.stringify([req.method,req.originalUrl.split('?')[0],res.statusCode])+String.fromCharCode(10)));next()});"+k).replace('import {readFileSync,writeSync}', 'import {appendFileSync,readFileSync,writeSync}'))
    g._prepare=patched
    try:
        with g.company() as im:yield im
    finally:g._prepare=old;g.AGENTS=original

@contextmanager
def model(profile,question,answers,credentials,calls):
    class Peer(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            i=len(calls);calls.append('attempt');
            try:
                need(i<len(answers) and self.path=='/v1/chat/completions' and not any(k in self.headers for k in ('Authorization','Cookie','X-Api-Key','Transfer-Encoding')),'MODEL_CALL');size=int(self.headers['Content-Length']);need(0<size<=131072,'MODEL_SIZE');rt.check_packet(self.rfile.read(size),profile,credentials);body=b''.join(b'data: '+enc(dict(id='prior-turn',model='deployment-chat',object='chat.completion.chunk',choices=[dict(index=0,delta=delta,finish_reason=stop)]))+b'\n\n' for delta,stop in ((dict(role='assistant',content=answers[i]),None),({},'stop')))+b'data: [DONE]\n\n';self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);calls[i]='accepted'
            except Exception:self.send_error(400)
    with HTTPServer(('127.0.0.1',0),Peer) as server:
        th=Thread(target=server.serve_forever,daemon=True);th.start()
        try:yield server.server_port
        finally:server.shutdown();th.join(5);need(not th.is_alive(),'PEER_CLEANUP')

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('signed_profile');calls=[];profile=rt.Profile(nonce);question='复核测试条目 '+nonce;answers=['第一笔已记录 '+nonce,'第二笔已记录 '+nonce];rt.QUESTION=question
    try:
        with TemporaryDirectory(prefix='prior-turn-',dir='/tmp') as tmp:
            root=Path(tmp);slot,reg=rt.install_profile(root,profile);active=root/'image';rt.materialize_runtime(active);worker=root/'worker';worker.mkdir();state=worker/'state';svc=root/'reader';svc.mkdir();svc.chmod(0o755)
            for p in [*rt.SVC_SOURCES.values(),ROOT/'de-client/service/prior_turn.py']:
                shutil.copyfile(p,svc/p.name);(svc/p.name).chmod(0o444)
            with company() as im:
                computer,token=w.enrolled(im,dict(tenant=rt.WORKSPACE,employee=rt.EMPLOYEE,host=rt.HOST));room=im.dm;register=reg|dict(room=room,computer=computer,im_base=f'http://127.0.0.1:{im.port}');cfg=root/'reader-registration.json';cfg.write_bytes(enc(register));cfg.chmod(0o444);ids=[];replies=[];wire=im._directory/'home/read-wire';rt.mark('two_confirmed_turns')
                with model(profile,question,answers,(token,*im._tokens.values()),calls) as mp:
                    boot=register|dict(device_token=token,model_base=f'http://127.0.0.1:{mp}/v1');
                    with rt.worker(worker,active,slot,boot) as events:
                        need(events.read(35)['event']=='ready','READY')
                        for i in range(2):
                            ids.append(im.post(rt.OWNER,room,question));e=events.read(85);need(e.get('event')=='posted' and e.get('origin')==ids[i],'RETENTION');replies.append(e['reply'])
                    need(len(set(ids+replies))==4 and calls==['accepted','accepted'],'SEED_COUNT');pending=im.post(rt.OWNER,room,'此条演练消息不应被执行');rows=im.sql(room);need(rows==im.view(rt.OWNER,room) and [r['id'] for r in rows]==[ids[0],replies[0],ids[1],replies[1],pending] and [r['body'] for r in rows[:4]]==[question,answers[0],question,answers[1]] and [r['quote'] for r in rows[:4]]==[None,ids[0],None,ids[1]],'NATIVE_BASELINE');dbfile=state/'progress.sqlite';before=H(dbfile.read_bytes());obs={};
                    with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro',uri=True)) as db:
                        archives=db.execute('SELECT origin,reply,seq,digest FROM kept_turns ORDER BY seq').fetchall();need([x[:2] for x in archives]==list(zip(ids,replies)) and db.execute('SELECT count(*) FROM claims').fetchone()==(2,),'CONFIRMED_LOCAL')
                    rt.emit('observation',dict(seed=dict(room=room,origins=ids,replies=replies,pending=pending,archive=archives,question_hash=H(question.encode()),answer_hashes=[H(a.encode()) for a in answers],db_sha256=before)));rt.mark('targeted_reads')
                    def wire_rows():return [json.loads(x) for x in wire.read_bytes().splitlines()] if wire.exists() else []
                    def read(label,actor,origin,native_status,answer=None):
                        offset=len(wire_rows());args=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(slot),'/profile-slot','--ro-bind',str(state),'/state','--ro-bind',str(cfg),'/registration.json','--',*w.DROP,'/usr/bin/python3','-IB','/svc/prior_turn.py'];proc=sp.run(args,input=enc(dict(origin=origin,member_session=im._tokens[actor])),capture_output=True,timeout=20,env=w.ENV,umask=0o022);obj=json.loads(proc.stdout);observed=wire_rows()[offset:];obs[label]=dict(exit=proc.returncode,wire=observed,fields=sorted(obj),body_sha256=H(enc(obj)));rt.emit('observation',dict(reads=obs));need(observed==[['GET','/api/de-retained-dm/'+room+'/'+origin,status] for status in native_status],'WIRE_'+label.upper());
                        if answer is None:need(proc.returncode==2 and obj=={'error':'unavailable'},'DENY_'+label.upper())
                        else:need(proc.returncode==0 and obj==dict(origin=origin,reply=replies[ids.index(origin)],question=question,answer=answer),'READ_'+label.upper())
                    read('older',rt.OWNER,ids[0],[200,200],answers[0]);read('newer',rt.OWNER,ids[1],[200,200],answers[1]);read('pending',rt.OWNER,pending,[404]);read('reply_as_origin',rt.OWNER,replies[0],[404]);read('neighbor','A-peer',ids[0],[404]);read('company_admin',rt.g_im.ADMIN,ids[0],[404]);rt.mark('current_permission');status=rt.g_im._people._Company.remove_owner(im);need(status==200,'REMOVE');read('revoked',rt.OWNER,ids[0],[403]);after=H(dbfile.read_bytes());need(before==after and rows==im.sql(room) and len(calls)==2,'SIDE_EFFECT');rt.emit('observation',dict(after_sha256=after,room_rows=len(rows),revocation_http=status,reader_gets=len(wire_rows()),sdk_requests_after_reads=len(calls)))
        need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',confirmed=2,pending=1,read_model_calls=0,read_messages_posted=0,formal_A08=False))
    finally:rt.emit('observation',dict(scripted_requests=calls))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(i.filename).name}:{i.lineno}' for i in traceback.extract_tb(e.__traceback__)[-5:]]));sys.exit(2)
