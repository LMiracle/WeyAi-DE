"""One transaction of the private upgrade supervisor: two data epochs, failed candidate, offline old reader."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import base64,importlib.util,json,os,re,shutil,sqlite3,subprocess as sp,sys,time,traceback,uuid,zipfile
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE),str(QA/'tenant-runtime'),str(ROOT/'de-server/lifecycle')];import scenario as rt,lifecycle as life,program_trial as trial,rollback_acceptance as check
spec=importlib.util.spec_from_file_location('controlled_peer',QA/'tenant-dsh-upgrade/peer.py');peer=importlib.util.module_from_spec(spec);spec.loader.exec_module(peer);w=rt.w;need=rt.need;enc=rt.encode;H=rt.sha;L=lambda p:json.loads(p.read_bytes());emit=lambda k,v:rt.emit('observation',{k:v})

def sql(p,q):
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:return db.execute(q).fetchall()

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('signed_seat_and_slots');decision='rollback-'+nonce;requests=[]
    try:
        with TemporaryDirectory(dir='/tmp',prefix='rollback-same-seat-') as tmp:
            root=Path(tmp);profile=rt.Profile(nonce);slot,reg=rt.install_profile(root,profile);target=reg['target'];room='dm-'+nonce;scope={k:target[k] for k in ('tenant','workspace','employee','instance')}|dict(room=room);t={k:target[k] for k in ('tenant','employee','host','instance')}|dict(im=room);locator=H(enc([decision,target,room]));svc=root/'svc';business=root/'business';ops=root/'operator';selector=root/'selector';frozen=root/'frozen';keydir=root/'keys';auth=root/'authority';seat=root/'seat';slots={k:root/k for k in ('previous','candidate')};
            for p in (svc,business,ops,selector,frozen,keydir,*slots.values()):p.mkdir(mode=0o700)
            for p in (svc,ops,frozen,*slots.values()):p.chmod(0o755)
            os.chown(business,w.UID,rt.GID);pc=L(QA/'tenant-dsh-upgrade/candidate.json');pins={k:{n:pc[k][n] for n in ('version','sha256')} for k in slots};meta=L(QA/'tenant-program-rollback/upstream.json');wheel=HERE/'transport/previous.whl';need(wheel.stat().st_size==meta['size'] and w.file_sha(wheel)==pc['previous']['wheel_sha256']==meta['sha256'] and rt.ARCHIVE_SHA==pc['candidate']['archive_sha256'],'WHEEL');exe=slots['previous']/rt.seats.EXE;
            with zipfile.ZipFile(wheel) as z:
                key=pc['previous']['member'];need(z.namelist().count(key)==1 and z.getinfo(key).file_size==pc['previous']['bytes'],'MEMBER');
                with z.open(key) as f,exe.open('xb') as out:shutil.copyfileobj(f,out)
            exe.chmod(0o555);rt.materialize_runtime(slots['candidate']);need(all(w.file_sha(p/rt.seats.EXE)==pins[k]['sha256'] for k,p in slots.items()),'BINARY');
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
            pf=profile_facts(slot);need(pf['memory']==H(profile.fields['memory'].encode()) and pf['profile']==reg['digest'],'PROFILE_BASELINE');manifest=dict(decision=decision,target=target,programs=pins,profile=pf['profile'],memory=pf['memory']);(ops/'manifest.json').write_bytes(enc(manifest));(ops/'manifest.json').chmod(0o444);state=trial.Slots(selector,pins);emit('manifest',manifest);emit('profile_before',pf);pub={}
            for k in ('lease','release'):
                key=keydir/(k+'.pem');sp.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(key)],check=True);pub[k]=sp.check_output(['/usr/bin/openssl','pkey','-in',str(key),'-pubout','-outform','DER'])[-32:].hex()
            life.init(auth);life.init(seat,dict(target=t,keys=pub));lease=life.control('issue',auth,keydir,240000,t);cfg=dict(employee=t['employee'],group='sales',host=t['host'],owner=profile.fields['owner'],rules=profile.fields['rules'],soul=profile.fields['soul']);cfg=dict(sorted(cfg.items()));body=dict(type='de-profile-release/1',target=t,generation=1,sequence=1,config_revision=1,config_approval=H(life.json_bytes([1,t['tenant'],t['employee'],1,cfg],False)),config=cfg,profile=dict(version='1.0.0',data_schema=1));life.host('activate',seat,dict(lease=lease,release=life.ed25519(body,private=keydir/'release.pem')));need(life.host('check',seat,None)['generation']==1,'BASE_AUTH');records=[];items=[];entries=[];sessions=[];originals=[];blobs=[];db=business/'business.sqlite';snap={};fallback={}
            def sdk(mode,label,k,sid,port,mounts):
                home=root/('home-'+label);home.mkdir(mode=0o700);os.chown(home,w.UID,rt.GID);flag=root/('mode-'+label);flag.write_text(mode);flag.chmod(0o444)
                if mode!='seed':(home/'dsh').mkdir();(home/'dsh/sessions').mkdir(parents=True);os.chown(home/'dsh',w.UID,rt.GID)
                r=child(prefix+['--ro-bind',str(slots[k]),'/image','--bind',str(home),'/work','--ro-bind',str(flag),'/qa-mode',*mounts,'--',*py,'/svc/runtime.py'],dict(session=sid,pin=pins[k],port=port),80);need(r['cli']==pins[k]['version'] and r['sha256']==pins[k]['sha256'] and r['sdk_exit']==0 and r['ino']==(slots[k]/rt.seats.EXE).stat().st_ino,'LIVE_PROGRAM');return home,r
            def seed(label,k):
                sid='de-'+H(enc([decision,scope,label]))[:24];raw=('Data '+label+' '+nonce+'\r\n').encode();h=H(raw);inp=root/('input-'+label);inp.write_bytes(raw);inp.chmod(0o444);calls=[];requests.append(calls)
                with peer.peer(calls,'inspection.txt',raw) as port:home,witness=sdk('seed',label,k,sid,port,['--ro-bind',str(inp),'/synthetic-input'])
                need(calls==['accepted'],'MODEL_COUNT');mid=witness['message'];ref=witness['report']['ref'];need(ref==dict(name='inspection.txt',attachmentId='sha256:'+h,bytes=len(raw)),'REAL_FILE');log=Path('dsh/sessions/--work--')/sid/'session.v4.jsonl';alias=Path('dsh/attachments/v1/files')/h[:2]/h/ref['name'];obj=Path('dsh/attachments/v1/file-objects')/h[:2]/h;data=(home/log).read_bytes();need(profile.fields['memory'].encode() not in data and (home/alias).samefile(home/obj) and (home/obj).read_bytes()==raw,'SEED_DATA');
                for rel in (log,obj,alias):
                    dest=frozen/rel;dest.parent.mkdir(parents=True,exist_ok=True);need(not dest.exists(),'NO_OVERWRITE');
                    if rel==alias:os.link(frozen/obj,dest)
                    else:shutil.copyfile(home/rel,dest)
                    dest.chmod(0o444)
                for p in frozen.rglob('*'):
                    if p.is_dir():p.chmod(0o755)
                need(not (frozen/log).samefile(home/log),'INDEPENDENT_SNAPSHOT');req=dict(action='sales.followup.register',ticket=str(uuid.uuid4()),attempt=str(uuid.uuid4()),binding=locator,messageId=mid,due='2027-01-10');row=child(prefix+node+['--bind',str(business),'/followup-work','--',*w.DROP,'/node','/svc/writer.mjs'],dict(op='register',request=req));records.append(row);turn=dict(session=sid,message=mid,generation=4,question_sha256=H(b'Confirm test file.'),answer_sha256=H(b'FILE_OK'),file=ref);item=dict(session=sid,message=mid,file=h,bytes=len(raw),log=H(data),row=row['recordId']);items.append(item);entries.append(dict(turn=turn,row=row['recordId']));originals.append((home,log,alias,obj));blobs.append(raw);sessions.append(witness);emit('seed_'+label,dict(decision=decision,scope=scope,selector='baseline' if label=='before' else state.inspect()['phase'],program=witness['cli'],binary=witness['sha256'],start=witness['start'],exit_at=witness['exited'],item=item,turn=turn,business_binding=row['binding'],business_message=row['messageId']))
            rt.mark('baseline');seed('before','previous');old_db=w.file_sha(db);cold_selector=trial.Slots(selector,pins);rt.mark('upgrade_trial')
            def probe(role,pin):
                need(cold_selector.inspect()['selected']==role,'ACTIVE_SLOT')
                if role=='candidate':
                    seed('during','candidate');life.host('retire',seat,life.control('revoke',auth,keydir,1,t));snap.update(business=w.file_sha(db),seat=sql(seat/'anchor.sqlite','SELECT generation,sequence,retired FROM seat'),authority=sql(auth/'anchor.sqlite','SELECT gen,retired FROM authority'));need(snap['business']!=old_db,'NEW_ROWS');emit('window',dict(decision=decision,before=old_db,after=snap['business'],seat=snap['seat'],authority=snap['authority']));temp=root/'failed-tmp';temp.mkdir();os.chown(temp,w.UID,rt.GID);visible=root/'programs';visible.mkdir();visible.chmod(0o755);(visible/'candidate').mkdir();r=child(prefix+['--bind',str(temp),'/tmp','--ro-bind',str(visible),'/programs','--ro-bind',str(slots[role]),'/programs/candidate','--',*py,'/svc/dsh_slot_probe.py','candidate',pin['sha256']],{},65);need(r['reason']=='missing_profile' and r['witness']['exit_code']>0 and r['inode']==(slots[role]/rt.seats.EXE).stat().st_ino,'FAILURE_WITNESS');emit('failed_candidate',r);return r['witness']
                rt.mark('read_on_fallback');before_calls=sum(map(len,requests));now=int(time.time());(ops/'set.json').write_bytes(enc(dict(decision=decision,scope=scope,entries=entries)));(ops/'set.json').chmod(0o444)
                for i,(it,en) in enumerate(zip(items,entries)):
                    gr=dict(format='de-dsh-file-read/1',scope=scope,session=it['session'],message=it['message'],file=en['turn']['file'],grant_id='offline-'+nonce+'-'+str(i),issued=now-1,expires=now+180,active=True,log_sha256=it['log']);p=ops/f'grant-{i}.json';p.write_bytes(enc(gr));p.chmod(0o444)
                # This peer remains listening through fallback, with zero requests expected.
                calls=[];requests.append(calls)
                with peer.peer(calls,'UNEXPECTED',b'not-sent') as port:_,r=sdk('fallback','recovered','previous',items[0]['session'],port,['--ro-bind',str(frozen),'/copy','--ro-bind',str(frozen/'dsh/sessions'),'/work/dsh/sessions','--ro-bind',str(ops),'/seat'])
                out=r.pop('report');need(out['decision']==decision and out['ok'] and len(out['records'])==2 and r['methods']==['initialize','shutdown'] and r['wire_events']==[] and not calls,'FALLBACK');rows=[]
                for i,reading in enumerate(out['records']):
                    need(base64.b64decode(reading.pop('content'),validate=True)==blobs[i] and reading.pop('events')>0,'RETURNED_BYTES');rows.append(reading)
                fallback.update(program=pin,items=rows,new_calls=sum(map(len,requests))-before_calls);emit('fallback',dict(decision=decision,process=r,read_items=rows));return dict(slot=role,version=r['cli'],sha256=r['sha256'],started=True,ready=True,exit_code=r['sdk_exit'])
            def readback(expected_decision):
                need(expected_decision==decision,'DECISION');rt.mark('authority_and_content');pf2=profile_facts(ps);need(pf2==pf and profile_facts(slot)==pf,'PROFILE_RECONCILE');matched=child(prefix+node+['--ro-bind',str(business),'/work','--',*w.DROP,'/node','/svc/read-current.mjs'],records)['matched'];rows=sql(db,'SELECT recordId,messageId,binding,status FROM followups ORDER BY rowid');need(rows==[(r['recordId'],r['messageId'],locator,'needs_review') for r in records] and w.file_sha(db)==snap['business'],'BUSINESS');s=sql(seat/'anchor.sqlite','SELECT generation,sequence,retired FROM seat');a=sql(auth/'anchor.sqlite','SELECT gen,retired FROM authority');need(s==snap['seat']==[(1,1,1)] and a==snap['authority']==[(1,1)],'AUTHORITY');
                try:life.host('check',seat,None)
                except life.Denied as e:reason=e.result['error']
                else:raise ValueError('REACTIVATED')
                need(reason=='REVOKED' and all(w.file_sha(home/log)==w.file_sha(frozen/log)==it['log'] and w.file_sha(home/obj)==w.file_sha(frozen/alias)==it['file'] for (home,log,alias,obj),it in zip(originals,items)),'SOURCES');listed={p.relative_to(frozen).as_posix() for p in frozen.rglob('*') if p.is_file()};need(listed=={str(rel) for _,log,alias,obj in originals for rel in (log,alias,obj)},'BACKUP_INVENTORY');witness=dict(decision=decision,target=target,profile=pf2['profile'],memory=pf2['memory'],items=fallback['items'],read_by=fallback['program'],business_ids=matched,check=reason,authority_retired=a[0][1],seat_retired=s[0][2],new_model_calls=fallback['new_calls']);emit('end',dict(witness=witness,signed_profile=pf2,business_final=w.file_sha(db),after_authority=a,after_seat=s,backup_files=sorted(listed),preserved_sources=True,restored_active_databases=0))
                return items,witness
            import operator_case
            api=operator_case.exercise(root,target,room,manifest,pins,items[0],probe,readback);emit('release_api',api);emit('selector',cold_selector.inspect())
        need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',verified_turns=2,scripted_seed_calls=2,fallback_model_calls=0,employee_reactivations=0,formal_release=False))
    finally:emit('model_requests',requests)
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(e.__traceback__)[-5:]]));sys.exit(2)