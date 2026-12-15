from contextlib import closing
from pathlib import Path
import importlib.util,json,os,shutil,sqlite3,subprocess as sp,sys,uuid
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=QA.parents[1];sys.path[:0]=[str(ROOT/'de-server/lifecycle'),str(QA/'tenant-runtime')];import scenario as rt,lifecycle as life
spec=importlib.util.spec_from_file_location('controlled_peer',QA/'tenant-dsh-upgrade/peer.py');peer=importlib.util.module_from_spec(spec);spec.loader.exec_module(peer)
w=rt.w;enc=rt.encode;need=rt.need;H=rt.sha;emit=lambda k,v:rt.emit('observation',{k:v})

def prepare(root,installed_target,decision,pins):
    # Receiver is enrolled explicitly for the target from the signed installed release,
    # not tenant_delivery's normal path-derived virtual instance. Keys/docs are new per scene.
    room=installed_target['im'];target={k:installed_target[k] for k in ('tenant','employee','host','instance')}|dict(workspace='qa-workspace');profile=rt.Profile(decision);scope={k:target[k] for k in ('tenant','workspace','employee','instance')}|dict(room=room);locator=H(enc([decision,target,room]));acct=root/'profile-account';acct.mkdir();os.chown(acct,w.UID,rt.GID);cfg=dict(format='de-onboarding-config/1',tenant=target['tenant'],workspace=target['workspace'],employee=target['employee'],revision=1,profile=profile.fields);digest=H(enc(cfg));pay=dict(format='de-signed-onboarding/1',target=target,config=cfg,config_sha256=digest);signer=ROOT/'de-server/release/tenant_signer.mjs';keypath=root/'profile-signing';
    def sign(op,data=b''):
        z=sp.run([str(rt.seats.NODE),str(signer),op,str(keypath)],input=data,capture_output=True,timeout=10,check=True);return json.loads(z.stdout)
    pubkey=sign('enroll')['public'];sig=sign('sign',enc(pay));need(sig['public']==pubkey,'SIGNER');reg=dict(target=target,revision=1,digest=digest,public=pubkey)
    def receiver(op,fields):return rt.execute_json(w.kernel_root()+['--bind',str(acct),'/profile-home','--ro-bind',str(ROOT/'de-client/distribution/tenant_profile_receiver.py'),'/receiver.py','--',*w.DROP,'/usr/bin/python3','-IB','/receiver.py','/profile-home/profiles'],enc(dict(op=op,target=target,revision=1,digest=digest,**fields)))
    receiver('authorize',dict(public=pubkey));installed=receiver('apply',dict(body=pay,signature=sig['signature']));need(receiver('inspect',{})==installed and installed['target']==target and installed['files']['MEMORY.md']==H(profile.fields['memory'].encode()),'SIGNED_PROFILE');slot=acct/'profiles'/H(enc([target['tenant'],target['employee']]));svc=root/'svc';business=root/'business';keydir=root/'lease-keys';auth=root/'authority';seat=root/'seat';frozen=root/'frozen';slots=dict(previous=root/'installed-release/current/active',candidate=root/'candidate');
    for p in (svc,business,keydir,frozen):p.mkdir(mode=0o700)
    for p in (svc,frozen):p.chmod(0o755)
    os.chown(business,w.UID,rt.GID);t=installed_target;requests=[]
    modules=[*rt.SVC_SOURCES.values(),ROOT/'de-client/conversation/dsh-file-cold.mjs',ROOT/'de-client/conversation/upgrade-turn-read.mjs',ROOT/'de-server/lifecycle/dsh_slot_probe.py',ROOT/'de-client/group/followup-work.mjs',QA/'tenant-followup-snapshot/writer.mjs',QA/'tenant-program-rollback/read-current.mjs',QA/'tenant-combined-rollback/runtime.py',QA/'tenant-combined-rollback/read-set.mjs',QA/'tenant-combined-rollback/profile_read.py'];
    for f in modules:shutil.copyfile(f,svc/f.name);(svc/f.name).chmod(0o444)
    # Freeze only the signed receiver registry and the one approved revision, not keys or live authority.
    ps=root/'signed-backup';ps.mkdir();ps.chmod(0o755);pp=ps/reg['digest'];pp.mkdir();pp.chmod(0o755)
    for orig in [slot/'registration.sqlite',*(slot/reg['digest']).iterdir()]:
        dest=ps/orig.relative_to(slot);need(orig.is_file() and not orig.is_symlink() and orig.stat().st_nlink==1,'PROFILE_SOURCE');shutil.copyfile(orig,dest);os.chown(dest,w.UID,rt.GID);dest.chmod(0o400)
    def child(cmd,body,timeout=18):
        z=sp.run(cmd,input=enc(body),capture_output=True,env=w.ENV,timeout=timeout,umask=0o022);out=json.loads(z.stdout);
        if z.returncode:emit('child_failure',dict(exit=z.returncode,error=out.get('error','UNKNOWN'),sites=out.get('sites',[])));raise ValueError('CHILD_UNAVAILABLE')
        return out
    prefix=w.kernel_root()+['--ro-bind',str(svc),'/svc'];node=['--ro-bind',str(rt.seats.NODE),'/node'];py=[*w.DROP,'/usr/bin/python3','-IB'];
    def profile_facts(p):return child(prefix+['--ro-bind',str(p),'/profile-slot','--',*py,'/svc/profile_read.py'],reg)
    pf=profile_facts(slot);need(pf==profile_facts(ps) and pf['profile']==digest and pf['memory']==installed['files']['MEMORY.md'],'PROFILE');pub={}
    for k in ('lease','release'):
        key=keydir/(k+'.pem');sp.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(key)],check=True);pub[k]=sp.check_output(['/usr/bin/openssl','pkey','-in',str(key),'-pubout','-outform','DER'])[-32:].hex()
    life.init(auth);life.init(seat,dict(target=t,keys=pub));lease=life.control('issue',auth,keydir,240000,t);cfg=dict(employee=t['employee'],group='sales',host=t['host'],owner=profile.fields['owner'],rules=profile.fields['rules'],soul=profile.fields['soul']);cfg=dict(sorted(cfg.items()));body=dict(type='de-profile-release/1',target=t,generation=1,sequence=1,config_revision=1,config_approval=H(life.json_bytes([1,t['tenant'],t['employee'],1,cfg],False)),config=cfg,profile=dict(version='1.0.0',data_schema=1));life.host('activate',seat,dict(lease=lease,release=life.ed25519(body,private=keydir/'release.pem')));need(life.host('check',seat,None)['generation']==1,'BASE_AUTH');records=[];items=[];entries=[];sessions=[];originals=[];blobs=[];db=business/'business.sqlite';snap={};fallback={}
    def sdk(mode,label,k,sid,port,mounts):
        home=root/('home-'+label);home.mkdir(mode=0o700);os.chown(home,w.UID,rt.GID);flag=root/('mode-'+label);flag.write_text(mode);flag.chmod(0o444)
        if mode!='seed':(home/'dsh').mkdir();(home/'dsh/sessions').mkdir(parents=True);os.chown(home/'dsh',w.UID,rt.GID)
        image=['--perms','0755','--dir','/image'];leaves=list(rt.RUNTIME_PINS) if k=='previous' else [rt.seats.EXE]
        for sub in sorted({str(p) for n in leaves for p in Path(n).parents if str(p)!='.'},key=lambda s:(len(Path(s).parts),s)):image+=['--perms','0755','--dir','/image/'+sub]
        for n in leaves:image+=['--ro-bind',str(slots[k]/n),'/image/'+n]
        r=child(prefix+image+['--bind',str(home),'/work','--ro-bind',str(flag),'/qa-mode',*mounts,'--',*py,'/svc/runtime.py'],dict(session=sid,pin=pins[k],port=port),80);need(r['cli']==pins[k]['version'] and r['sha256']==pins[k]['sha256'] and r['sdk_exit']==0 and r['ino']==(slots[k]/rt.seats.EXE).stat().st_ino,'LIVE_PROGRAM');return home,r
    def seed(label,k):
        sid='de-'+H(enc([decision,scope,label]))[:24];raw=('Data '+label+' '+decision+'\r\n').encode();h=H(raw);inp=root/('input-'+label);inp.write_bytes(raw);inp.chmod(0o444);calls=[];requests.append(calls)
        with peer.peer(calls,'inspection.txt',raw) as port:home,witness=sdk('seed',label,k,sid,port,['--ro-bind',str(inp),'/synthetic-input'])
        need(calls==['accepted'],'MODEL_COUNT');mid=witness['message'];ref=witness['report']['ref'];need(ref==dict(name='inspection.txt',attachmentId='sha256:'+h,bytes=len(raw)),'REAL_FILE');log=Path('dsh/sessions/--work--')/sid/'session.v4.jsonl';alias=Path('dsh/attachments/v1/files')/h[:2]/h/ref['name'];obj=Path('dsh/attachments/v1/file-objects')/h[:2]/h;data=(home/log).read_bytes();need(profile.fields['memory'].encode() not in data and (home/alias).samefile(home/obj) and (home/obj).read_bytes()==raw,'SEED_DATA');
        for rel in (log,obj,alias):
            dest=frozen/rel;dest.parent.mkdir(parents=True,exist_ok=True);need(not dest.exists(),'NO_OVERWRITE');
            if rel==alias:os.link(frozen/obj,dest)
            else:shutil.copyfile(home/rel,dest)
            dest.chmod(0o444)
        for p in frozen.rglob('*'):
            if p.is_dir():p.chmod(0o755)
        need(not (frozen/log).samefile(home/log),'INDEPENDENT_SNAPSHOT');req=dict(action='sales.followup.register',ticket=str(uuid.uuid4()),attempt=str(uuid.uuid4()),binding=locator,messageId=mid,due='2027-01-10');row=child(prefix+node+['--bind',str(business),'/followup-work','--',*w.DROP,'/node','/svc/writer.mjs'],dict(op='register',request=req));records.append(row);turn=dict(session=sid,message=mid,generation=4,question_sha256=H(b'Confirm test file.'),answer_sha256=H(b'FILE_OK'),file=ref);item=dict(session=sid,message=mid,file=h,bytes=len(raw),log=H(data),row=row['recordId']);items.append(item);entries.append(dict(turn=turn,row=row['recordId']));originals.append((home,log,alias,obj));blobs.append(raw);sessions.append(witness);emit('seed_'+label,dict(decision=decision,scope=scope,selector='preprovisioned_'+label,program=witness['cli'],binary=witness['sha256'],start=witness['start'],exit_at=witness['exited'],item=item,turn=turn,business_binding=row['binding'],business_message=row['messageId']))
    rt.mark('retained_scope_inputs');seed('before','previous');before=w.file_sha(db);seed('during','candidate');need(w.file_sha(db)!=before,'NO_NEW_RECORD');life.host('retire',seat,life.control('revoke',auth,keydir,1,t));
    try:life.host('check',seat,None)
    except life.Denied as e:need(e.result['error']=='REVOKED','NOT_REVOKED')
    else:raise ValueError('EXPECTED_REVOKED')
    business.chmod(0o755);os.chown(business,0,0);db.chmod(0o444);os.chown(db,0,0);(root/'retained.json').write_bytes(enc(dict(decision=decision,target=target,items=items)));(root/'retained.json').chmod(0o444);need(all(x==['accepted'] for x in requests) and len(requests)==2,'REQUESTS');emit('resources',dict(profile_receipt=installed,backup=pf,target=target,items=items,business_ids=[x['recordId'] for x in records],business_before=before,business_after=w.file_sha(db),lease_generation=lease['body']['generation'],lease_check='REVOKED',seed_calls=[len(x) for x in requests]));return reg,pf,items,db
