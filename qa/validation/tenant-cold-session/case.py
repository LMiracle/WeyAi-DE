from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,re,shutil,subprocess as sp,sys,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path[:0]=[str(QA/'tenant-runtime'),str(ROOT/'de-client/conversation')];import scenario as rt,cold_session as cs
w=rt.w;need=rt.need;H=lambda b:sha256(b).hexdigest();enc=rt.encode

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('private_registration')
    with TemporaryDirectory(dir='/tmp',prefix='cold-session-') as temp:
        root=Path(temp);profile=rt.Profile(nonce);slot,reg=rt.install_profile(root,profile);active=root/'image';rt.materialize_runtime(active);svc=root/'svc';svc.mkdir();svc.chmod(0o755)
        for p in [*rt.SVC_SOURCES.values(),ROOT/'de-client/conversation/cold_session.py',ROOT/'de-client/conversation/cold_inspect.py',HERE/'worker.py']:
            shutil.copyfile(p,svc/p.name);(svc/p.name).chmod(0o444)
        a=root/'writer';b=root/'reader';
        for p in (a,b):p.mkdir(mode=0o700);os.chown(p,w.UID,rt.GID)
        scope={k:reg['target'][k] for k in ('tenant','workspace','employee','instance')};scope['room']='dm-'+nonce;sid='de-'+H(enc(scope))[:24];rel=Path('dsh/sessions/--work--')/sid/'session.v4.jsonl';memory=(slot/reg['digest']/'MEMORY.md').read_bytes();need(memory==profile.fields['memory'].encode(),'SIGNED_SEED');question='确认历史标记 '+nonce;answer='历史标记已记录 '+nonce;rt.QUESTION=question;rt.ANSWER=answer
        def invoke(op,mounts,body):
            cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc',*mounts,'--',*w.DROP,'/usr/bin/python3','-IB','/svc/worker.py',op];r=sp.run(cmd,input=enc(body),env=w.ENV,timeout=80,capture_output=True,umask=0o022);obj=json.loads(r.stdout);need(isinstance(obj,dict),'CHILD');
            if r.returncode:rt.emit('observation',dict(child_error=obj));raise ValueError('CHILD_'+op.upper())
            return obj
        def signed_read():return invoke('profile',['--ro-bind',str(slot),'/profile-slot'],reg)
        def frozen_read(path,pins):
            cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(slot),'/profile-slot','--ro-bind',str(path),'/work','--',*w.DROP,'/usr/bin/python3','-IB','/svc/cold_inspect.py'];r=sp.run(cmd,input=enc(dict(pins=pins,registration=reg,room=scope['room'])),capture_output=True,env=w.ENV,umask=0o022,timeout=12);obj=json.loads(r.stdout);
            if r.returncode:rt.emit('observation',dict(frozen_error=obj));raise ValueError('FROZEN_INPUT')
            return obj
        def sdk(op,path,body):return invoke(op,['--bind',str(path),'/work','--ro-bind',str(active),'/image'],body)
        initial=signed_read();need(initial['memory_sha256']==H(memory) and profile.fields['memory'] not in initial['persona'],'MEMORY_LEAK');calls=[];rt.mark('seed_turn')
        with rt.model(profile,(),calls) as port:
            base=dict(session=sid,port=port,persona=initial['persona']);first=sdk('write',a,base|dict(question=question));rt.emit('observation',dict(writer=first));need(first['answer_hash']==H(answer.encode()) and len(calls)==1 and calls[0]['status']=='accepted','WRITER_RESULT');logs=list((a/'dsh/sessions').rglob('*.jsonl'));need(len(logs)==1 and logs[0]==a/rel,'GENERATION_PATH');data=(a/rel).read_bytes();rows=[json.loads(x) for x in data.splitlines()];rt.emit('observation',dict(layout=dict(relative=rel.as_posix(),version=rows[0].get('version'),events=dict(Counter(x.get('type') for x in rows[1:])))));pins=dict(format='de-cold-text-evidence/1',scope=scope,session=sid,message_id=first['message_id'],generation=4,log_sha256=H(data),profile_sha256=reg['digest'],memory_sha256=H(memory),user_sha256=H(question.encode()),assistant_sha256=H(answer.encode()));proof=cs.inspect(pins,scope,reg['digest'],data,memory);need(memory not in data,'MEMORY_IN_LOG');rt.emit('observation',dict(registered=pins));rt.mark('isolated_cold_copy');target=b/rel;target.parent.mkdir(parents=True);shutil.copyfile(a/rel,target)
            for path in [*target.parents[:4],target]:os.chown(path,w.UID,rt.GID);path.chmod(0o600 if path==target else 0o700)
            again=signed_read();cold_proof=frozen_read(b,pins);need(cold_proof==proof and again==initial and H(target.read_bytes())==pins['log_sha256'],'COLD_INPUT');rt.emit('observation',dict(frozen_readback=cold_proof));second=sdk('cold',b,base|dict(pins=pins));rt.emit('observation',dict(reader=second));need(first['booted']<first['reaped']<second['booted']<second['reaped'] and first['work_inode']==a.stat().st_ino and second['work_inode']==b.stat().st_ino and first['work_inode']!=second['work_inode'],'COLD_PROCESS_OR_COPY');need(len(calls)==1,'COLD_REQUEST')
        rt.mark('verify_no_reexecution');new=target.read_bytes();need(new.startswith(data) and (a/rel).read_bytes()==data and list((b/'dsh/sessions').rglob('*.jsonl'))==[target],'FOREIGN_LOG');tail=[json.loads(x)['type'] for x in new[len(data):].splitlines()];tailrows=[json.loads(x) for x in new[len(data):].splitlines()];seed_data=[r.get('data') for r in tailrows];rt.emit('observation',dict(cold_tail=tail,seed_data=seed_data,requests_after_cold=len(calls)));need(tail==['session/end-seed'] and seed_data==[{}],'COLD_EVENT');need(memory not in new and cs.inspect(pins,scope,reg['digest'],new[:len(data)],(slot/reg['digest']/'MEMORY.md').read_bytes())==proof,'COLD_CONTENT');rt.emit('observation',dict(proof=proof,source_unchanged=True,after_sha256=H(new),before_bytes=len(data),after_bytes=len(new),model=calls,archive_sha256=rt.ARCHIVE_SHA,runtime_pins=rt.RUNTIME_PINS,memory_cold_sha256=again['memory_sha256']))
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',seed_model_requests=1,cold_model_requests=0,cold_prompts=0,cold_tool_calls=0,cold_turns=0,employee_activations=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(i.filename).name}:{i.lineno}' for i in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
