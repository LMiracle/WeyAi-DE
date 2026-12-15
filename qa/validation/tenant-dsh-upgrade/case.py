from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import base64,importlib.util,json,os,re,shutil,subprocess as sp,sys,time,traceback,zipfile
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];QA=HERE.parent;sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
spec=importlib.util.spec_from_file_location('file_peer',HERE/'peer.py');prev=importlib.util.module_from_spec(spec);spec.loader.exec_module(prev)
w=rt.w;need=rt.need;enc=rt.encode;H=lambda b:sha256(b).hexdigest();emit=lambda k,v:rt.emit('observation',{k:v});L=lambda p:json.loads(p.read_bytes())

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('independent_versions');pins=L(HERE/'candidate.json');wh=HERE/'transport/previous.whl';meta=L(QA/'tenant-program-rollback/upstream.json');old=pins['previous'];new=pins['candidate'];need(meta['sha256']==old['wheel_sha256']==w.file_sha(wh) and wh.stat().st_size==meta['size'] and rt.ARCHIVE_SHA==new['archive_sha256'],'TRANSPORT_PIN');scope=dict(tenant='de-demo-org',workspace='A',employee='A-sales',instance='upgrade-'+nonce,room='dm-'+nonce);sid='de-'+H(enc(scope))[:24];raw=('Upgrade proof '+nonce+'\r\n旧版普通文件\r\n').encode();h=H(raw);ref=dict(attachmentId='sha256:'+h,name='inspection.txt',bytes=len(raw));question='Confirm test file.';answer='FILE_OK';alias=Path('dsh/attachments/v1/files')/h[:2]/h/ref['name'];obj=Path('dsh/attachments/v1/file-objects')/h[:2]/h;calls=[]
    try:
        with TemporaryDirectory(dir='/tmp',prefix='upgrade-single-file-') as tmp:
            root=Path(tmp);a=root/'old-elf';b=root/'new-elf';svc=root/'svc';input_file=root/'seed-file';trust=root/'seat';frozen=root/'frozen';writer=root/'writer';reader=root/'reader';
            for p in (a,b,svc,trust,frozen):p.mkdir();p.chmod(0o755)
            for p in (writer,reader):p.mkdir(mode=0o700);os.chown(p,w.UID,rt.GID)
            source_exe=a/w.EXE if hasattr(w,'EXE') else a/rt.seats.EXE
            with zipfile.ZipFile(wh) as z:
                need(z.namelist().count(old['member'])==1 and z.getinfo(old['member']).file_size==old['bytes'],'WHEEL_MEMBER')
                with z.open(old['member']) as f,source_exe.open('xb') as out:shutil.copyfileobj(f,out)
            source_exe.chmod(0o555);need(w.file_sha(source_exe)==old['sha256'],'OLD_PIN');rt.materialize_runtime(b);need(w.file_sha(b/rt.seats.EXE)==new['sha256']!=old['sha256'],'NEW_PIN')
            for p in (ROOT/'de-client/employee/engine.py',ROOT/'de-client/conversation/dsh-file-cold.mjs',ROOT/'de-client/conversation/dsh-file-reader.mjs',ROOT/'de-client/conversation/upgrade-turn-read.mjs',HERE/'upgrade-probe.mjs',HERE/'runtime.py'):
                shutil.copyfile(p,svc/p.name);(svc/p.name).chmod(0o444)
            input_file.write_bytes(raw);input_file.chmod(0o444)
            def start(role,work,image,port,pin,mounts):
                control=root/('mode-'+role);control.write_text(role);control.chmod(0o444);cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--bind',str(work),'/work','--ro-bind',str(image),'/image','--ro-bind',str(control),'/qa-mode',*mounts,'--',*w.DROP,'/usr/bin/python3','-IB','/svc/runtime.py'];p=sp.run(cmd,input=enc(dict(session=sid,port=port,pin=pin)),env=w.ENV,capture_output=True,umask=0o022,timeout=80);r=json.loads(p.stdout);need(isinstance(r,dict),'PROBE_RESPONSE');
                if p.returncode:emit('child_error',r);raise ValueError('FAILED_'+role.upper())
                need(r['cli']==pin['version'] and r['sha256']==pin['sha256'] and r['uid']==61124 and r['sdk_exit']==0,'PROGRAM_WITNESS');return r
            with prev.peer(calls,ref['name'],raw) as port:
                rt.mark('old_writes');one=start('seed',writer,a,port,old,['--ro-bind',str(input_file),'/synthetic-input']);emit('writer',one);need(one['report']==dict(ok=True,ref=ref,path='/work/'+alias.as_posix()) and calls==['accepted'],'SEED_FILE');logs=list((writer/'dsh/sessions').rglob('*.jsonl'));need(len(logs)==1,'OLD_GENERATION_SET');log=logs[0].relative_to(writer);data=logs[0].read_bytes();lines=[json.loads(x) for x in data.splitlines()];hd=lines[0];generation=hd['version'];mid=one['message'];need(hd['id']==sid and log==Path('dsh/sessions/--work--')/sid/f'session.v{generation}.jsonl','GENERATION');need(generation==4,'UNSUPPORTED_SOURCE_GENERATION');need((writer/obj).samefile(writer/alias) and (writer/alias).read_bytes()==raw,'OLD_FILE');pin=dict(session=sid,message=mid,generation=generation,question_sha256=H(question.encode()),answer_sha256=H(answer.encode()),file=ref);grant=dict(format='de-dsh-file-read/1',scope=scope,session=sid,message=mid,grant_id='upgrade-'+nonce,issued=int(time.time())-1,expires=int(time.time())+200,active=True,log_sha256=H(data),file=ref)
                for name,value in [('turn.json',pin),('grant.json',grant),('binding.json',scope)]:p=trust/name;p.write_bytes(enc(value));p.chmod(0o444)
                emit('registration',dict(scope=scope,turn=pin,log=log.as_posix(),log_sha256=H(data),log_bytes=len(data),events=len(lines)-1,wheel_sha256=meta['sha256'],archive_sha256=rt.ARCHIVE_SHA,old_cli=old['version'],candidate_cli=new['version']));rt.mark('freeze_and_copy')
                for rel in (log,obj,alias):
                    p=frozen/rel;p.parent.mkdir(parents=True,exist_ok=True)
                    if rel==alias:os.link(frozen/obj,p)
                    else:shutil.copyfile(writer/rel,p)
                    p.chmod(0o444)
                for p in [frozen,*[x for x in frozen.rglob('*') if x.is_dir()]]:p.chmod(0o755)
                local=reader/log;local.parent.mkdir(parents=True);shutil.copyfile(frozen/log,local)
                for p in reader.rglob('*'):os.chown(p,w.UID,rt.GID);p.chmod(0o700 if p.is_dir() else 0o600)
                need(not logs[0].samefile(local) and not (writer/alias).samefile(frozen/alias) and {p.relative_to(frozen) for p in frozen.rglob('*') if p.is_file()}=={log,alias,obj},'ISOLATED_INPUTS');rt.mark('new_reads_and_resumes');two=start('upgrade',reader,b,port,new,['--ro-bind',str(trust),'/seat','--ro-bind',str(frozen),'/copy']);payload=two.pop('report');out=base64.b64decode(payload['file'],validate=True);del payload['file'];emit('reader',two|dict(observation=payload,returned_bytes=len(out),returned_sha256=H(out)));need(two['message']==mid and two['start']>one['exited'] and (two['device'],two['ino'])!=(one['device'],one['ino']) and out==raw and payload==dict(ok=True,projection=pin|dict(events=len(lines)-1)),'CROSS_RELEASE_READ');rt.mark('independent_end_state');after=local.read_bytes();need(after.startswith(data) and list((reader/'dsh/sessions').rglob('*.jsonl'))==[local],'READER_REWRITE');tail=[json.loads(x) for x in after[len(data):].splitlines()];need(len(tail)==1 and tail[0]['type']=='session/end-seed' and tail[0]['data']=={} and calls==['accepted'],'REPLAY_OR_FORMAT_CHANGED');need(logs[0].read_bytes()==(frozen/log).read_bytes()==data and (writer/obj).read_bytes()==(frozen/alias).read_bytes()==raw,'SOURCE_DRIFT');emit('after',dict(source=H(data),frozen=H((frozen/log).read_bytes()),candidate_log=H(after),candidate_bytes=len(after),appended=[dict(type=x['type'],data=x['data']) for x in tail],source_generation=generation,candidate_generation=json.loads(after.splitlines()[0])['version'],frozen_file=H((frozen/obj).read_bytes()),source_file=H((writer/obj).read_bytes()),copied_input_files=3))
        need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',old_seed_calls=1,new_model_calls=0,new_prompts=0,new_turns=0,schema_migration=False,formal_release=False))
    finally:emit('scripted_model',calls)
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(i.filename).name}:{i.lineno}' for i in traceback.extract_tb(e.__traceback__)[-5:]]));sys.exit(2)
