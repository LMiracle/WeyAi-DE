from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from hashlib import sha256
import json,os,re,shutil,sqlite3,subprocess as sp,sys,time,traceback,uuid
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path[:0]=[str(QA/'tenant-runtime'),str(ROOT/'de-server/lifecycle')];import scenario as rt,lifecycle as L
w=rt.w;need=rt.need;H=lambda b:sha256(b).hexdigest()

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','PRIVATE_SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('create_private_data');
    with TemporaryDirectory(prefix='rollback-copy-',dir='/tmp') as tmp:
        root=Path(tmp);keys=root/'keys';keys.mkdir();pub={};
        for kind in ('lease','release'):
            f=keys/(kind+'.pem');sp.run(['openssl','genpkey','-algorithm','Ed25519','-out',str(f)],stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True);pub[kind]=sp.check_output(['openssl','pkey','-in',str(f),'-pubout','-outform','DER'])[-32:].hex()
        auth=root/'authority';seat=root/'seat';target=dict(tenant='example',employee='sales',host='host',instance='slot-'+nonce,im='im-sales');L.init(auth);L.init(seat,dict(target=target,keys=pub));lease=L.control('issue',auth,keys,90000,target);t=target;cfg=dict(employee=t['employee'],group='weekly',host=t['host'],owner='owner',rules='fixture only',soul='fixture');approval=L.sha(L.json_bytes([1,t['tenant'],t['employee'],1,dict(sorted(cfg.items()))],False));
        def profile(ver,seq):return L.ed25519(dict(type='de-profile-release/1',target=t,generation=lease['body']['generation'],sequence=seq,config_revision=1,config_approval=approval,config=cfg,profile=dict(version=ver,data_schema=1)),private=keys/'release.pem')
        old=dict(lease=lease,release=profile('1.0.0',1));new=dict(lease=lease,release=profile('2.0.0',2));need(L.host('activate',seat,old)['profile']['version']=='1.0.0','OLD_PROFILE');env=w.ENV;bin=rt.seats.NODE;svc=root/'svc';svc.mkdir();svc.chmod(0o755)
        for f in [HERE/'business.mjs',*[ROOT/'de-client/group'/n for n in ('followup-work.mjs','history-inbox.mjs','history-position.mjs','history-effect.mjs')]]:shutil.copyfile(f,svc/f.name);(svc/f.name).chmod(0o444)
        state=root/'position';work=root/'business';copies=root/'copies';copies.mkdir();copies.chmod(0o755)
        for f in (state,work):f.mkdir(mode=0o700);os.chown(f,61124,65534)
        envelope=H(('route-'+nonce).encode());scope=dict(binding=dict(target=dict(tenant=t['tenant'],employee=t['employee'],host=t['host'],instance=t['instance'],workspace='A'),public=pub['lease'],digest=H(b'profile-binding'),revision=1,computer='device-test',assignment=str(uuid.uuid4())),approval=dict(group='weekly',route_digest=H(b'route-fixture'),route_revision=1,expires=int(time.time())+90));roster=str(uuid.uuid4());
        def node(frame,readonly=False):
            args=w.kernel_root()+['--ro-bind',str(bin),'/node','--ro-bind',str(svc),'/svc'];args+=['--ro-bind',str(copies),'/copies'] if readonly else ['--bind',str(state),'/state','--bind',str(work),'/work'];z=sp.run(args+['--',*w.DROP,'/node','/svc/business.mjs'],input=L.json_bytes(frame),capture_output=True,timeout=12,env=env);need(z.returncode==0,'BUSINESS_READER' if readonly else 'BUSINESS_WRITER');return json.loads(z.stdout)
        def cp(src,dst):shutil.copyfile(src,dst);dst.chmod(0o444)
        def facts():
            def table(f,sql):
                with closing(sqlite3.connect(f.as_uri()+'?mode=ro',uri=True)) as db:return [list(v) for v in db.execute(sql)]
            cf=state/'group.sqlite';sf=seat/'anchor.sqlite';af=auth/'anchor.sqlite';bf=work/'business.sqlite';return dict(files={label:H(f.read_bytes()) for label,f in [('authority',af),('seat',sf),('position',cf),('business',bf)]},seat=table(sf,'SELECT retired,generation,sequence FROM seat'),authority=table(af,'SELECT gen,retired FROM authority'),cursor=table(cf,'SELECT sequence FROM group_position'),effects=table(cf,'SELECT state,record_id FROM history_effect ORDER BY rowid'),rows=table(bf,'SELECT recordId,messageId FROM followups ORDER BY rowid'))
        first=node(dict(op='add',sequence=1,scope=scope,envelope=envelope,roster=roster));cp(work/'business.sqlite',copies/'before.sqlite');need(L.host('activate',seat,new)['profile']['version']=='2.0.0','NEW_PROFILE');rt.mark('newer_data');second=node(dict(op='add',sequence=2,scope=scope,envelope=envelope,roster=roster));need(first['binding']==second['binding'] and first['recordId']!=second['recordId'],'DISTINCT');cp(work/'business.sqlite',copies/'current.sqlite');cp(svc/'followup-work.mjs',copies/'followup-work.mjs');notice=L.control('revoke',auth,keys,1,t);need(L.host('retire',seat,notice)['retired_through']==1,'RETIRED');rt.mark('copy_preflight');before=facts();module=ROOT/'de-server/lifecycle/rollback_preflight.py';
        def run(folder,binding,expect):
            pins=dict(format='de-followup-preflight/1',binding=binding,before_sha256=H((folder/'before.sqlite').read_bytes()),current_sha256=H((folder/'current.sqlite').read_bytes()),reader_sha256=H((folder/'followup-work.mjs').read_bytes()));cmd=w.kernel_root()+['--ro-bind',str(folder),'/copies','--ro-bind',str(module),'/check.py','--',*w.DROP,'/usr/bin/python3','-IB','/check.py','/copies'];r=sp.run(cmd,input=L.json_bytes(pins),capture_output=True,env=env,timeout=12);result=json.loads(r.stdout);need(r.returncode==(0 if expect is None else 2) and result.get('error')==expect,'PROBE_'+(expect or 'ALLOW'));return result
        ok=run(copies,first['binding'],None);need(ok['current_only']==1 and not ok['restore_allowed'] and ok['snapshot_rows']==1 and ok['current_rows']==2,'PREFLIGHT');readback=node(dict(op='read_copies',expected=[first,second]),True);need(readback==dict(old_readable=1,new_readable=2,new_missing_from_before=1),'REAL_READER');rt.mark('denial_controls');bad=root/'unknown-schema';bad.mkdir();bad.chmod(0o755)
        for f in copies.iterdir():cp(f,bad/f.name)
        (bad/'current.sqlite').chmod(0o600)
        with closing(sqlite3.connect(bad/'current.sqlite')) as db:db.execute('ALTER TABLE followups ADD COLUMN future_revision INTEGER');db.commit()
        (bad/'current.sqlite').chmod(0o444);incompatible=run(bad,first['binding'],'DATA_SCHEMA');# independent control: legitimate execution DB disguised as a business image
        cp(state/'group.sqlite',bad/'current.sqlite');mixed=run(bad,first['binding'],'DATA_SCHEMA');(bad/'anchor.sqlite').touch();extra=run(bad,first['binding'],'INPUT_SET');rt.mark('compare_fences');after=facts();need(after==before and len(before['rows'])==len(before['effects'])==2 and before['cursor']==[[2]] and before['seat']==[[1,1,2]] and before['authority']==[[1,1]],'UNCHANGED');
        try:L.host('activate',seat,old)
        except L.Denied as err:reason=err.result['error']
        else:raise ValueError('RESTORED_AUTHORITY')
        need(reason=='REVOKED','RETIRED_FENCE');rows=before['rows'];need(rows==[[a['recordId'],a['request']['messageId']] for a in (first,second)] and before['effects']==[['completed',a['recordId']] for a in (first,second)],'CORRELATION');rt.emit('observation',dict(data=dict(before=before,after=after,preflight=ok,readback=readback,denials=[incompatible['error'],mixed['error'],extra['error']],post_check_policy=reason,tool_calls_before_preflight=first['calls']+second['calls'],readonly_uid=61124,isolated_mount='/copies')))
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',tool_calls_during_preflight=0,restores=0,employee_activations_during_preflight=0,external_model_calls=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(e.__traceback__)[-4:]]));sys.exit(2)
