from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import importlib.util,json,os,re,shutil,subprocess as sp,sys,time,traceback,zipfile
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];QA=HERE.parent;sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
spec=importlib.util.spec_from_file_location('loopback_peer',QA/'tenant-dsh-upgrade/peer.py');peer=importlib.util.module_from_spec(spec);spec.loader.exec_module(peer)
w=rt.w;need=rt.need;H=lambda b:sha256(b).hexdigest();enc=rt.encode;L=lambda p:json.loads(p.read_bytes());emit=lambda k,v:rt.emit('observation',{k:v})

def unpack(path,wh,pin,meta):
    need(wh.stat().st_size==meta['size'] and w.file_sha(wh)==meta['wheel_sha256'],'TRANSPORT');exe=path/rt.seats.EXE
    with zipfile.ZipFile(wh) as z:
        need(z.namelist().count(pin['member'])==1 and z.getinfo(pin['member']).file_size==pin['bytes'],'MEMBER');
        with z.open(pin['member']) as f,exe.open('xb') as dst:shutil.copyfileobj(f,dst)
    need(w.file_sha(exe)==pin['sha256'],'WRITER_ELF');exe.chmod(0o555)

def records(path,version,sid,mid):
    b=path.read_bytes();need(0<len(b)<=1048576 and b.endswith(b'\n'),'BOUNDED_LOG');rows=list(map(json.loads,b.splitlines()));head,*es=rows;need(head['type']=='session' and head['id']==sid and head['cwd']=='/work' and head['version']==version,'PHYSICAL_HEADER');user,=[e['data'] for e in es if e['type']=='user/message' and e['data']['source']['kind']=='user'];a,=[e['data']['message'] for e in es if e['type']=='assistant/message'];need(user['id']==mid and user['content']==[dict(type='text',text='Confirm test file.')] and len(a['content'])==1 and a['content'][0]['type']=='text' and a['content'][0]['text']=='FILE_OK','PHYSICAL_PAYLOAD');need([e['data']['reason']['kind'] for e in es if e['type']=='turn/end']==['completed'] and all(not e['type'].startswith(('tool/','tool-call/','job/','subagent/')) for e in es),'SIDE_EFFECT');return dict(sha256=H(b),bytes=len(b),events=len(es),version=version,types=[e['type'] for e in es],inode=path.stat().st_ino,message=mid)

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('pinned_generations');pins=L(HERE/'candidate.json');meta=L(HERE/'transport-pin.json');sid='de-'+H(('v3-source-'+nonce).encode())[:24];calls=[]
    try:
        with TemporaryDirectory(dir='/tmp',prefix='v3-migration-') as tmp:
            root=Path(tmp);a,b,svc,writer,corpus=[root/n for n in ('old','new','svc','writer','corpus')]
            for p in (a,b,svc):p.mkdir();p.chmod(0o755)
            for p in (writer,corpus):p.mkdir(mode=0o700);os.chown(p,w.UID,rt.GID)
            unpack(a,HERE/'transport/previous.whl',pins['previous'],meta);rt.materialize_runtime(b);need(rt.ARCHIVE_SHA==pins['candidate']['archive_sha256'],'CANDIDATE_ARCHIVE');
            for f in (HERE/'runtime.py',HERE/'native-probe.mjs',ROOT/'de-client/conversation/legacy-text-read.mjs',ROOT/'de-client/employee/engine.py'):
                shutil.copyfile(f,svc/f.name);(svc/f.name).chmod(0o444)
            def start(role,home,img,pin,port,additional):
                rp=root/('role-'+role);rp.write_text(role);rp.chmod(0o444);cmd=w.kernel_root()+['--ro-bind',str(img),'/image','--ro-bind',str(svc),'/svc','--bind',str(home),'/work','--ro-bind',str(rp),'/role',*additional,'--',*w.DROP,'/usr/bin/python3','-IB','/svc/runtime.py'];child=sp.run(cmd,input=enc(dict(binary=pin,session=sid,port=port)),capture_output=True,env=w.ENV,umask=0o022,timeout=75);r=json.loads(child.stdout);emit(role+'_process',r);need(child.returncode==0 and r['sdk_exit']==0 and r['uid']==w.UID and r['cli']==pin['version'] and r['sha256']==pin['sha256'],'FAILED_'+role.upper());return r
            with peer.peer(calls,'not-a-file',b'NO_FILE_WAS_SENT') as port:
                rt.mark('historical_writer');first=start('seed',writer,a,pins['previous'],port,[]);mid=first['message'];logs=list((writer/'dsh/sessions').rglob('*.jsonl'));need(len(logs)==1,'SOURCE_COUNT');src=logs[0];rel=src.relative_to(writer/'dsh');need(rel==Path('sessions/--work--')/sid/'session.v3.jsonl','SOURCE_PATH');original=records(src,3,sid,mid);emit('original',original);need(calls==['accepted'],'SEED_CALL');copy=corpus/rel;copy.parent.mkdir(parents=True);shutil.copyfile(src,copy)
                for p in corpus.rglob('*'):os.chown(p,w.UID,rt.GID);p.chmod(0o700 if p.is_dir() else 0o400)
                need(not src.samefile(copy) and copy.read_bytes()==src.read_bytes(),'INDEPENDENT_COPY');turn=dict(session=sid,message=mid,question_sha256=H(b'Confirm test file.'),answer_sha256=H(b'FILE_OK'),source_sha256=original['sha256']);pinfile=root/'pin';pinfile.write_bytes(enc(turn));pinfile.chmod(0o444);successor=copy.with_name('session.v4.jsonl');emit('inputs',dict(turn=turn,source_path=rel.as_posix(),transport=meta['wheel_sha256'],candidate_archive=rt.ARCHIVE_SHA,previous_copy_inode=copy.stat().st_ino));
                def reader(role,read_only):
                    home=root/('home-'+role);home.mkdir(mode=0o700);os.chown(home,w.UID,rt.GID);(home/'dsh').mkdir();os.chown(home/'dsh',w.UID,rt.GID)
                    if read_only:
                        # Keep SDK startup scratch private and writable. Only the session
                        # corpus must be read-only for the cold validation, not all DSH_HOME.
                        (home/'dsh/sessions').mkdir();mounts=['--ro-bind',str(corpus/'sessions'),'/work/dsh/sessions']
                    else:mounts=['--bind',str(corpus),'/work/dsh']
                    return start(role,home,b,pins['candidate'],port,['--ro-bind',str(pinfile),'/pin',*mounts])
                rt.mark('native_read_then_write');pub=reader('publish',False);r=pub['observation'];need(r.get('ok') is True,'PUBLICATION_'+str(r.get('phase','unknown')).upper());need(r['before']==r['afterRead']==['session.v3.jsonl'] and r['after']==['session.v3.jsonl','session.v4.jsonl'] and r['prepared']['source_file_generation']==3 and r['prepared']['logical_generation']==4 and r['current']['source_file_generation']==4 and r['source_sha256']==original['sha256'],'DISTINCT_GENERATIONS');created=records(successor,4,sid,mid);need(not successor.samefile(copy),'PUBLISHED_OVER_SOURCE');emit('published',created);rt.mark('new_process_readonly');fresh=reader('cold',True);r2=fresh['observation'];need(r2.get('ok') is True and r2['current']==r['current'] and r2['before']==r2['after']==r['after'],'COLD_SUCC');need(first['exited']<pub['start']<pub['exited']<fresh['start'] and first['ino']!=pub['ino']==fresh['ino'] and pub['wire_events']==fresh['wire_events']==[] and pub['methods']==fresh['methods']==['initialize','shutdown'],'PROCESS_CHAIN');need(records(src,3,sid,mid)==original and copy.read_bytes()==src.read_bytes() and records(successor,4,sid,mid)==created and list((writer/'dsh/sessions').rglob('*.jsonl'))==[src] and calls==['accepted'],'SOURCE_CHANGED');emit('readback',dict(source_sha256=w.file_sha(src),working_v3_sha256=w.file_sha(copy),working_v4_sha256=w.file_sha(successor),source_files=1,working_generations=[3,4],current_cold_logical_events=r2['current']['events'],mount_readonly=True))
        need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',source_generation=3,published_generation=4,old_seed_calls=1,new_model_calls=0,new_prompts=0,new_turns=0,formal_release=False))
    finally:emit('scripted_model',calls)
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)[-5:]]));sys.exit(2)
