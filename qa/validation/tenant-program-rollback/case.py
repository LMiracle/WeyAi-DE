from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,re,shutil,sqlite3,subprocess as sp,sys,traceback,uuid,zipfile
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2]
sys.path[:0]=[str(QA/'tenant-runtime'),str(ROOT/'de-server/lifecycle'),str(ROOT/'de-client/employee')]
import scenario as rt,lifecycle as life,program_trial as trial,engine
w=rt.w;need=rt.need;enc=life.json_bytes;H=life.sha
OLD='1cc41d5a8745a5b9d47c8604e44f23eb8af2d8ca02b2afa0be101d5f71be6ea4'

def sql(p,query):
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:return db.execute(query).fetchall()

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('independent_programs')
    with TemporaryDirectory(dir='/tmp',prefix='program-trial-') as tmp:
        root=Path(tmp);slots={s:root/s for s in ('previous','candidate')};svc=root/'probe';business=root/'business';control=root/'control';selector=root/'selector';keys=root/'keys'
        for p in [*slots.values(),svc,business,control,selector,keys]:p.mkdir()
        svc.chmod(0o755);os.chown(business,61124,65534);rt.materialize_runtime(slots['candidate']);wh=HERE/'transport/rollback.whl';meta=json.loads((HERE/'upstream.json').read_bytes());need(wh.stat().st_size==meta['size'] and w.file_sha(wh)==meta['sha256'],'WHEEL');exe=slots['previous']/engine.EXE
        with zipfile.ZipFile(wh) as z:
            n='deepseek_harness_runtime/runtime/'+engine.EXE;need(z.namelist().count(n)==1 and z.getinfo(n).file_size==182717632,'WHEEL_MEMBER');
            with z.open(n) as f,exe.open('xb') as dst:shutil.copyfileobj(f,dst)
        need(w.file_sha(exe)==OLD,'ELF');exe.chmod(0o555);slots['previous'].chmod(0o755)
        provider={'api':'openai-completions','baseURL':'http://127.0.0.1:1/v1','displayName':'Offline','models':[{'id':'offline','input':['text'],'contextWindow':16384,'maxTokens':512}]};profile=slots['previous']/'probe-profile.json';profile.write_bytes(enc([{'id':x,'disabled':True} for x in engine.OFF]+[{'insert':[{'id':'trial','name':'@deepseek-ai/dsh-llm-pi-ai','config':{'providers':{'de-probe':provider}}}]}]));profile.chmod(0o444)
        for f in [ROOT/'de-server/lifecycle/dsh_slot_probe.py',ROOT/'de-client/employee/engine.py',QA/'tenant-followup-snapshot/writer.mjs',ROOT/'de-client/group/followup-work.mjs',HERE/'read-current.mjs']:
            shutil.copyfile(f,svc/f.name);(svc/f.name).chmod(0o444)
        pins=dict(previous=dict(version='0.2.2-rc.2',sha256=OLD),candidate=dict(version='0.2.3-alpha.3',sha256=rt.RUNTIME_PINS[engine.EXE]));state=trial.Slots(selector,pins);state.prepare();rt.mark('business_and_authority')
        t=dict(tenant='A',employee='A-sales',host='A-test-linux',instance='isolated-'+nonce,im='fixture-sales');binding=H(enc(t));authority=control/'authority';seat=control/'seat';pub={}
        for k in ('lease','release'):
            key=keys/(k+'.pem');sp.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(key)],check=True);pub[k]=sp.check_output(['/usr/bin/openssl','pkey','-in',str(key),'-pubout','-outform','DER'])[-32:].hex()
        life.init(authority);life.init(seat,dict(target=t,keys=pub));lease=life.control('issue',authority,keys,240000,t);cfg=dict(employee=t['employee'],group='sales',host=t['host'],owner='manager',rules='offline',soul='sales');cfg=dict(sorted(cfg.items()));body=dict(type='de-profile-release/1',target=t,generation=1,sequence=1,config_revision=1,config_approval=H(life.json_bytes([1,'A','A-sales',1,cfg],False)),config=cfg,profile=dict(version='1.0.0',data_schema=1));pair=dict(lease=lease,release=life.ed25519(body,private=keys/'release.pem'));life.host('activate',seat,pair);need(life.host('check',seat,None)['generation']==1,'BEFORE_ACTIVE');b=business/'business.sqlite';prefix=w.kernel_root()+['--ro-bind',str(svc),'/probe'];node=['--ro-bind',str(rt.seats.NODE),'/node'];records=[]
        def add(i):
            req=dict(action='sales.followup.register',ticket=str(uuid.uuid4()),attempt=str(uuid.uuid4()),binding=binding,messageId='m-business-'+str(i),due='2027-01-10');v=sp.run(prefix+node+['--bind',str(business),'/followup-work','--',*w.DROP,'/node','/probe/writer.mjs'],input=enc(dict(op='register',request=req)),capture_output=True,timeout=12,check=True);records.append(json.loads(v.stdout))
        add(1);old_data=w.file_sha(b);old_control=sql(seat/'anchor.sqlite','SELECT retired,generation,sequence,digest FROM seat');rt.mark('one_shot_trial');live={};snapshot={}
        def revoked():
            try:life.host('check',seat,None)
            except life.Denied as e:return e.result['error']
            return 'NOT_REVOKED'
        def probe(role,pin):
            need(trial.Slots(selector,pins).inspect()['selected']==role,'WRONG_SLOT')
            if role=='candidate':
                # After switching programs but before its health result: new business data + revocation.
                add(2);notice=life.control('revoke',authority,keys,1,t);life.host('retire',seat,notice);snapshot.update(business=w.file_sha(b),control=sql(seat/'anchor.sqlite','SELECT retired,generation,sequence,digest FROM seat'),authority=sql(authority/'anchor.sqlite','SELECT gen,retired FROM authority'),denied=revoked());need(old_data!=snapshot['business'] and snapshot['denied']=='REVOKED','CHANGES')
            temp=root/('probe-temp-'+role);temp.mkdir(mode=0o700);os.chown(temp,61124,65534);visible=root/('image-parent-'+role);visible.mkdir(mode=0o755);visible.chmod(0o755);(visible/role).mkdir()
            r=sp.run(prefix+['--bind',str(temp),'/tmp','--ro-bind',str(visible),'/programs','--ro-bind',str(slots[role]),'/programs/'+role,'--',*w.DROP,'/usr/bin/python3','-IB','/probe/dsh_slot_probe.py',role,pin['sha256']],input=b'',capture_output=True,timeout=65);obj=json.loads(r.stdout);rt.emit('observation',{role+'_probe':obj});need(r.returncode==0,'PROBE_'+role.upper());live[role]=obj;return obj['witness']
        result=state.exercise(probe);rt.emit('observation',dict(selector=result));need(result['phase']=='rolled_back' and result['selected']=='previous' and set(live)==set(slots),'ROLLBACK');need(live['candidate']['reason']=='missing_profile' and live['previous']['reason']=='ready' and live['previous']['sdk']['name']=='deepseek-harness-sdk-runtime','STARTUP_CAUSE');need(all((live[k]['device'],live[k]['inode'])==((slots[k]/engine.EXE).stat().st_dev,(slots[k]/engine.EXE).stat().st_ino) and live[k]['uid']==61124 for k in slots),'INODES');rt.mark('independent_readback')
        cols='recordId,ticket,attempt,binding,messageId,due,action,status';rows=sql(b,'SELECT '+cols+' FROM followups ORDER BY rowid');need(len(rows)==2 and all(r[-1]=='needs_review' for r in rows),'BUSINESS_STATUS');need([dict(zip(cols.split(',')[:-1],r[:-1])) for r in rows]==records,'BUSINESS_RECEIPTS');need(w.file_sha(b)==snapshot['business'],'BUSINESS_DIGEST');read=sp.run(prefix+node+['--ro-bind',str(business),'/work','--',*w.DROP,'/node','/probe/read-current.mjs'],input=enc(records),capture_output=True,timeout=12,check=True);matched=json.loads(read.stdout)['matched'];need(matched==[r['recordId'] for r in records],'COLD_READER');ctl=sql(seat/'anchor.sqlite','SELECT retired,generation,sequence,digest FROM seat');auth=sql(authority/'anchor.sqlite','SELECT gen,retired FROM authority');need(old_control[0][0]==0 and ctl==snapshot['control'] and ctl[0][:3]==(1,1,1) and auth==snapshot['authority']==[(1,1)] and revoked()=='REVOKED','CONTROL_DRIFT');need(trial.Slots(selector,pins).inspect()==result,'SELECTOR_READBACK');rt.emit('observation',dict(retention=dict(before_rows=1,current_rows=len(rows),record_ids=[r[0] for r in rows],consumer_ids=matched,states=[r[-1] for r in rows],before_data_sha=old_data,after_add_sha=snapshot['business'],after_recovery_sha=w.file_sha(b),old_retired=0,current_retired=ctl[0][0],authority_retired=auth[0][1],check='REVOKED',generation=1),packages=dict(previous=meta['sha256'],candidate=rt.ARCHIVE_SHA)))
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',program_starts=2,employee_reactivations=0,restores=0,model_calls=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(e.__traceback__)[-4:]]));sys.exit(2)
