"""A disposable simulated v2 writer vs the unchanged sales v1 lookup contract."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,re,shutil,sqlite3,subprocess as sp,sys,traceback,uuid
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];QA=HERE.parent
sys.path[:0]=[str(QA/'tenant-runtime'),str(ROOT/'de-server/lifecycle')]
import scenario as rt,lifecycle as L,rollback_preflight as pre
w=rt.w;need=rt.need;H=w.file_sha
COLS='recordId,ticket,attempt,binding,messageId,due,action,status'

def query(p,statement):
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:return db.execute(statement).fetchall()

def authority(root,nonce):
    keys=root/'keys';keys.mkdir();pub={}
    for kind in ('lease','release'):
        key=keys/(kind+'.pem');sp.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(key)],check=True);pub[kind]=sp.check_output(['/usr/bin/openssl','pkey','-in',str(key),'-pubout','-outform','DER'])[-32:].hex()
    auth=root/'authority';seat=root/'seat';t=dict(tenant='A',employee='A-sales',host='A-test-linux',instance='migrate-'+nonce,im='fixture-sales');L.init(auth);L.init(seat,dict(target=t,keys=pub));lease=L.control('issue',auth,keys,180000,t);cfg=dict(employee=t['employee'],group='weekly',host=t['host'],owner='manager',rules='fixture only',soul='sales');approval=L.sha(L.json_bytes([1,'A','A-sales',1,dict(sorted(cfg.items()))],False));release=dict(type='de-profile-release/1',target=t,generation=1,sequence=1,config_revision=1,config_approval=approval,config=cfg,profile=dict(version='1.0.0',data_schema=1));pair=dict(lease=lease,release=L.ed25519(release,private=keys/'release.pem'));L.host('activate',seat,pair);need(L.host('check',seat,None)['generation']==1,'INITIAL_GRANT');return auth,seat,t,keys

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('fixture_v1')
    with TemporaryDirectory(dir='/tmp',prefix='reader-migration-') as tmp:
        root=Path(tmp);auth,seat,target,keys=authority(root,nonce);binding=L.sha(L.json_bytes(target));svc=root/'svc';work=root/'work';svc.mkdir();svc.chmod(0o755);work.mkdir();os.chown(work,61124,65534)
        for src in [ROOT/'de-server/lifecycle'/x for x in ('migration_readback.py','rollback_preflight.py','legacy_lookup_probe.mjs')]+[ROOT/'de-client/group/followup-work.mjs',QA/'tenant-followup-snapshot/writer.mjs',HERE/'raw-reader.mjs']:
            shutil.copyfile(src,svc/src.name);(svc/src.name).chmod(0o444)
        base=w.kernel_root()+['--ro-bind',str(rt.seats.NODE),'/node','--ro-bind',str(svc),'/svc'];fresh=lambda i:dict(action='sales.followup.register',ticket=str(uuid.uuid4()),attempt=str(uuid.uuid4()),binding=binding,messageId='m-'+str(i),due='2027-01-05');rows=[];b=work/'business.sqlite'
        def call(mounts,cmd,frame):
            r=sp.run(base+mounts+['--',*w.DROP]+cmd,input=L.json_bytes(frame),capture_output=True,timeout=35,env=w.ENV);return r.returncode,json.loads(r.stdout)
        def add(i):
            rc,row=call(['--bind',str(work),'/followup-work'],['/node','/svc/writer.mjs'],dict(op='register',request=fresh(i)));need(rc==0,'REGISTER');rows.append(row)
        add(1);before=root/'before.sqlite';shutil.copyfile(b,before);add(2)
        def copy(p,dest):shutil.copyfile(p,dest);dest.chmod(0o444)
        def pair(name):
            p=root/name;p.mkdir();p.chmod(0o755);copy(before,p/'before.sqlite');copy(b,p/'current.sqlite');copy(svc/'followup-work.mjs',p/'followup-work.mjs');return p
        plain,semantic,broken=[pair(k) for k in ('plain','semantic','broken')];rt.mark('simulate_migrations')
        third=dict(recordId=str(uuid.uuid4()),**fresh(3));expected=rows+[third];need(len({r['recordId'] for r in expected})==3,'DISTINCT');
        for folder in (semantic,broken):
            p=folder/'current.sqlite';p.chmod(0o600)
            with closing(sqlite3.connect(p)) as db:
                db.execute('BEGIN IMMEDIATE');db.execute('PRAGMA user_version=2');cols=COLS
                if folder==broken:db.execute('ALTER TABLE followups RENAME COLUMN due TO due_on');cols=cols.replace(',due,',',due_on,')
                db.execute('INSERT INTO followups ('+cols+') VALUES (?,?,?,?,?,?,?,?)',tuple((third|dict(status='needs_review'))[k] for k in COLS.split(',')));db.commit()
            p.chmod(0o444)
        notice=L.control('revoke',auth,keys,1,target);need(L.host('retire',seat,notice)['retired_through']==1,'RETIRE')
        def facts():
            images={k:H(p) for k,p in [('source',b),('history',before),('v1',plain/'current.sqlite'),('semantic',semantic/'current.sqlite'),('renamed',broken/'current.sqlite'),('authority',auth/'anchor.sqlite'),('seat',seat/'anchor.sqlite')]};versions={};ids={}
            for name,db,cols,records,version in [('source',b,COLS,rows,0),('history',before,COLS,rows[:1],0),('v1',plain/'current.sqlite',COLS,rows,0),('semantic',semantic/'current.sqlite',COLS,expected,2),('renamed',broken/'current.sqlite',COLS.replace(',due,',',due_on,'),expected,2)]:
                data=query(db,'SELECT '+cols+' FROM followups ORDER BY rowid');need([dict(zip(COLS.split(','),v)) for v in data]==[r|dict(status='needs_review') for r in records],'DATA_ROWS');versions[name]=query(db,'PRAGMA user_version')[0][0];need(versions[name]==version,'DATA_VERSION');ids[name]=[v[0] for v in data]
            need(images['source']==images['v1'] and len({images[k] for k in ('source','history','semantic','renamed')})==4,'DISTINCT_IMAGES');return dict(images=images,versions=versions,ids=ids,authority=query(auth/'anchor.sqlite','SELECT gen,retired FROM authority'),seat=query(seat/'anchor.sqlite','SELECT generation,sequence,retired FROM seat'))
        start=facts();rt.mark('actual_old_reader');observed={}
        def mounts(p):return ['--ro-bind',str(p),'/copies']
        for label,p,want in [('semantic',semantic,(0,dict(status='matched',matched=3))),('renamed',broken,(2,dict(status='old_column_unavailable',matched=0)))]:
            got=call(mounts(p),['/node','/svc/raw-reader.mjs'],expected);need(got==want,'RAW_'+label.upper());observed[label]=got
        rt.emit('observation',dict(raw=observed));rt.mark('guarded_readback');checks={}
        for label,p,code in [('v1',plain,0),('semantic',semantic,2),('renamed',broken,2)]:
            pins=dict(format='de-followup-preflight/1',binding=binding,before_sha256=start['images']['history'],current_sha256=start['images'][label],reader_sha256=pre.READER_SHA);got=call(mounts(p),['/usr/bin/python3','-IB','/svc/migration_readback.py'],pins);checks[label]=got;rt.emit('observation',{'guard_'+label:got});rc,answer=got;need(rc==code and not answer['restore_allowed'] and not answer['activation_allowed'],'GUARD_'+label.upper());
            if code:need(answer==dict(format='de-migration-readback/1',status='not_admitted',error='DATA_SCHEMA',compatible=False,restore_allowed=False,activation_allowed=False),'DENIAL')
            else:need(answer['compatible'] and (answer['before_matched'],answer['current_matched'],answer['before_absent'])==(1,2,1),'SUPPORTED')
        end=facts();need(start==end and end['authority']==[(1,1)] and end['seat']==[(1,1,1)],'UNCHANGED')
        try:L.host('check',seat,None)
        except L.Denied as exc:refusal=exc.result['error']
        else:raise ValueError('REVOKED_SEAT_ACCEPTED')
        need(refusal=='REVOKED','REVOKED_SEAT');rt.emit('observation',dict(start=start,end=end,refusal=refusal,reader_sha256=pre.READER_SHA));
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',restores=0,employee_reactivations=0,DSH_starts=0,external_model_calls=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(e.__traceback__)[-4:]]));sys.exit(2)
