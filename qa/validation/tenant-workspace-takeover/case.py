from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import importlib.util,json,os,re,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];QA=HERE.parent;sys.path[:0]=[str(HERE),str(QA/'tenant-runtime')];import scenario as rt,runtime as w
spec=importlib.util.spec_from_file_location('native_read_fixture',QA/'tenant-prior-turn/case.py');fx=importlib.util.module_from_spec(spec);spec.loader.exec_module(fx);need=rt.need;emit=lambda k,v:rt.emit('observation',{k:v});enc=rt.encode

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);packages=json.loads((HERE/'packages.json').read_bytes());calls=[];profile=rt.Profile(nonce);question=rt.QUESTION;answer='已确认工作区接管标记 '+nonce
    with TemporaryDirectory(dir='/tmp',prefix='takeover-') as tmp,fx.company() as im:
        root=Path(tmp);base=root/'packages';base.mkdir();state=root/'state';state.mkdir(mode=0o700);os.chown(state,rt.w.UID,rt.GID);slot,reg=rt.install_profile(root,profile);active=root/'active';rt.materialize_runtime(active);rt.mark('prior_package');svc,old=w.install(base,packages['old']);emit('prior_install',old);computer,token=rt.w.enrolled(im,dict(tenant=rt.WORKSPACE,employee=rt.EMPLOYEE,host=rt.HOST));room=im.dm;register=reg|dict(room=room,computer=computer,im_base=f'http://127.0.0.1:{im.port}');cfg=root/'reader.json';cfg.write_bytes(enc(register));cfg.chmod(0o444);wire=im._directory/'home/read-wire'
        with fx.model(profile,question,[answer],(token,*im._tokens.values()),calls) as port:
            boot=register|dict(device_token=token,model_base=f'http://127.0.0.1:{port}/v1');rt.mark('original_confirmed_turn')
            with w.worker(state,active,svc,slot,boot,'old') as events:
                origin=im.post(rt.OWNER,room,question);posted=events.read(85);need(posted['event']=='posted' and posted['origin']==origin and posted['sdk_exit']==0,'POSTED');reply=posted['reply'];baseline=w.records(state);rows=im.sql(room);need(baseline['origin']==origin and baseline['reply']==reply and not baseline['boot'] and len(rows)==2 and rows==im.view(rt.OWNER,room) and rows[1]['quote']==origin and rows[1]['id']==reply and calls==['accepted'],'SEED');emit('baseline',dict(records=baseline,im=rows,actual_dsh=rt.w.file_sha(active/rt.seats.EXE)))
            rt.mark('upgrade_in_place');svc,new=w.install(base,packages['candidate']);need(new['worker']!=old['worker'] and new['retention']!=old['retention'] and w.records(state)==baseline,'INSTALL_MUTATED_STATE');emit('candidate_install',new)
            for label in ('candidate','restarted'):
                rt.mark(label+'_boot');before=rt.device_state(im,computer)
                with w.worker(state,active,svc,slot,boot,label) as events:
                    got=w.records(state);expected=baseline|dict(boot=[('readable',baseline['archive'])]);after=rt.device_state(im,computer);need(got==expected and after['last_seen']>before['last_seen'] and after['status']=='online' and im.sql(room)==rows and calls==['accepted'],'COLD_WORKSPACE');emit(label+'_state',dict(records=got,device=computer,seen_before=before['last_seen'],seen_after=after['last_seen']))
                    if label=='restarted':
                        rt.mark('member_read');need(not wire.exists(),'EARLY_LOOKUP');dbfile=state/'progress.sqlite';before_hash=w.H(dbfile.read_bytes());cmd=rt.w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(state),'/state','--ro-bind',str(slot),'/profile-slot','--ro-bind',str(cfg),'/registration.json','--',*rt.w.DROP,'/usr/bin/python3','-IB','/svc/prior_turn.py'];proc=sp.run(cmd,input=enc(dict(origin=origin,member_session=im._tokens[rt.OWNER])),capture_output=True,env=rt.w.ENV,timeout=20);body=json.loads(proc.stdout);wire_rows=[json.loads(x) for x in wire.read_bytes().splitlines()] if wire.exists() else [];need(proc.returncode==0 and body==dict(origin=origin,reply=reply,question=question,answer=answer) and wire_rows==[['GET','/api/de-retained-dm/'+room+'/'+origin,200]]*2,'EXACT_MEMBER_READ');need(w.H(dbfile.read_bytes())==before_hash and w.records(state)==expected and im.sql(room)==im.view(rt.OWNER,room)==rows and calls==['accepted'],'READ_SIDE_EFFECT');emit('history_lookup',dict(origin=origin,reply=reply,question_sha256=w.H(question.encode()),answer_sha256=w.H(answer.encode()),body_sha256=w.H(enc(body)),gets=wire_rows,db_before=before_hash,db_after=w.H(dbfile.read_bytes()),im_rows=len(rows),model_requests=len(calls)))
        need(calls==['accepted'],'REPLAY')
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',old_turns=1,candidate_starts=2,new_posts=0,new_model_calls=0,retained_reads=1,formal_A08=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)[-6:]]));sys.exit(2)
