from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from hashlib import sha256
import json,os,re,select,shutil,sqlite3,subprocess as sp,sys,traceback,uuid,zipfile
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path[:0]=[str(QA/'tenant-runtime'),str(ROOT/'de-server/lifecycle')];import scenario as rt,rollback_preflight as pre
w=rt.w;need=rt.need;H=lambda b:sha256(b).hexdigest();enc=lambda v:json.dumps(v,sort_keys=True,separators=(',',':')).encode()

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('dedicated_source');
    with TemporaryDirectory(prefix='wal-cut-',dir='/tmp') as tmp:
        root=Path(tmp);svc=root/'svc';out=root/'out';work=root/'work';copies=root/'copies';dbfile=work/'business.sqlite';outside=root/'control';outside.mkdir();canary=outside/'anchor.sqlite';canary.write_bytes(os.urandom(80));control_hash=H(canary.read_bytes());svc.mkdir();svc.chmod(0o755);copies.mkdir();copies.chmod(0o755)
        for p in (work,out):p.mkdir(mode=0o700);os.chown(p,61124,65534)
        for f in (HERE/'barrier.py',HERE/'writer.mjs',ROOT/'de-client/group/followup-work.mjs',ROOT/'de-server/lifecycle/followup_snapshot.py',ROOT/'de-server/lifecycle/rollback_preflight.py'):
            shutil.copyfile(f,svc/f.name);(svc/f.name).chmod(0o444)
        binding=H(('registered-'+nonce).encode());node=rt.seats.NODE;prefix=w.kernel_root()+['--ro-bind',str(svc),'/svc'];
        def invoke(cmd,v,rc=0):
            z=sp.run(cmd,input=enc(v),env=w.ENV,stdout=sp.PIPE,stderr=sp.PIPE,timeout=15);need(z.returncode==rc,'CHILD_EXIT_'+str(z.returncode));return json.loads(z.stdout)
        def writer(i):
            request=dict(action='sales.followup.register',ticket=str(uuid.uuid4()),attempt=str(uuid.uuid4()),binding=binding,messageId='m-wal-'+str(i),due='2027-01-05');return invoke(prefix+['--ro-bind',str(node),'/node','--bind',str(work),'/followup-work','--',*w.DROP,'/node','/svc/writer.mjs'],dict(op='register',request=request))
        def committed(conn):return [x[0] for x in conn.execute('SELECT recordId FROM followups ORDER BY rowid')]
        def rawonly():
            with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:return committed(db)
        def request():
            st=dbfile.stat();return dict(format='de-followup-capture/1',capture_id=str(uuid.uuid4()),binding=binding,source_dev=st.st_dev,source_ino=st.st_ino,reader_sha256=pre.READER_SHA)
        def unpack(receipt,req,label,want):
            art=out/(req['capture_id']+'.zip');need(art.name==receipt['archive'] and H(art.read_bytes())==receipt['archive_sha256'],'ARCHIVE_HASH');
            with zipfile.ZipFile(art) as z:
                need(sorted(z.namelist())==['business.sqlite','source.json'],'ONLY_DATA');img=z.read('business.sqlite');raw=z.read('source.json');mf=json.loads(raw);need(H(img)==receipt['image_sha256']==mf['image_sha256'] and H(raw)==receipt['manifest_sha256'] and mf['binding']==binding and mf['capture_id']==req['capture_id'] and mf['source']==dict(kind='employee-followups-v1',file='business.sqlite',device=req['source_dev'],inode=req['source_ino'],journal_mode='wal') and not mf['restore_allowed'] and not mf['activation_allowed'],'MANIFEST');need(pre.records(img,binding)=={r['recordId']:(r['recordId'],r['ticket'],r['attempt'],r['binding'],r['messageId'],r['due'],r['action'],'needs_review') for r in want},'EXACT_ROWS');f=copies/(label+'.sqlite');f.write_bytes(img);f.chmod(0o444);return dict(entry_names=sorted(z.namelist()),receipt=receipt,manifest=mf,record_ids=sorted(pre.records(img,binding)))
        a=writer(1);allrows=[a];need(rawonly()==[a['recordId']],'BASELINE');
        with closing(sqlite3.connect(dbfile,isolation_level=None)) as wconn:
            need(wconn.execute('PRAGMA journal_mode=WAL').fetchone()==('wal',),'WAL');wconn.execute('PRAGMA wal_autocheckpoint=0');wconn.execute('SELECT count(*) FROM followups').fetchone();
            for side in ('-wal','-shm'):
                q=work/('business.sqlite'+side);os.chown(q,61124,65534);q.chmod(0o600)
            b=writer(2);allrows.append(b);need(rawonly()==[a['recordId']] and committed(wconn)==[a['recordId'],b['recordId']] and (work/'business.sqlite-wal').stat().st_size>0,'COMMIT_ONLY_IN_WAL');# SQLite sidecars are established by root fixture connection; give writer membership without writable mount for the reader.
            rt.mark('wal_before_cut');req1=request();reader=prefix+['--ro-bind',str(work),'/followup-work','--bind',str(out),'/snapshot-output','--',*w.DROP,'/usr/bin/python3','-IB'];child=sp.Popen(reader+['/svc/barrier.py'],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV,bufsize=0)
            try:
                child.stdin.write(enc(req1)+b'\n');child.stdin.flush();need(select.select([child.stdout],[],[],12)[0],'BARRIER_TIMEOUT');line=child.stdout.readline(4097);need(line and json.loads(line)==dict(barrier='snapshot_pinned',visible=2),'BARRIER');rt.mark('commit_while_reader_pinned');c=writer(3);allrows.append(c);need(committed(wconn)==[r['recordId'] for r in allrows] and rawonly()==[a['recordId']],'AFTER_CUT_COMMIT');child.stdin.write(b'release\n');child.stdin.close();r1=json.loads(child.stdout.readline(4097));need(child.wait(10)==0,'READER_EXIT')
            finally:
                if child.poll() is None:child.terminate();child.wait(6)
            before=unpack(r1,req1,'before',[a,b]);rt.emit('observation',dict(first=before));rt.mark('uncommitted_excluded');wconn.execute('BEGIN IMMEDIATE');ghost=str(uuid.uuid4());wconn.execute('INSERT INTO followups VALUES(?,?,?,?,?,?,?,?)',(ghost,str(uuid.uuid4()),str(uuid.uuid4()),binding,'m-never-committed','2027-01-05','sales.followup.register','needs_review'));need(len(committed(wconn))==4,'UNCOMMITTED_VISIBLE_TO_WRITER');req2=request();r2=invoke(reader+['/svc/followup_snapshot.py'],req2);after=unpack(r2,req2,'current',allrows);need(ghost not in after['record_ids'] and len(committed(wconn))==4,'UNCOMMITTED_LEAK');wconn.rollback();need(committed(wconn)==[r['recordId'] for r in allrows],'ROLLBACK');rt.emit('observation',dict(second=after));
            nodes=prefix+['--ro-bind',str(node),'/node','--ro-bind',str(copies),'/copies','--',*w.DROP,'/node','/svc/writer.mjs'];native=invoke(nodes,dict(op='read',before=2,current=3,all=allrows));need(native==dict(before=2,current=3,matched=True),'BUSINESS_READ');shutil.copyfile(svc/'followup-work.mjs',copies/'followup-work.mjs');(copies/'followup-work.mjs').chmod(0o444);comparison=invoke(prefix+['--ro-bind',str(copies),'/copies','--',*w.DROP,'/usr/bin/python3','-IB','/svc/rollback_preflight.py','/copies'],dict(format='de-followup-preflight/1',binding=binding,reader_sha256=pre.READER_SHA,before_sha256=r1['image_sha256'],current_sha256=r2['image_sha256']));need(comparison['comparison']=='retain_current' and comparison['current_only']==1,'PREFLIGHT');rt.mark('source_admission');
            again=invoke(reader+['/svc/followup_snapshot.py'],req2,2);need(again==dict(error='CAPTURE_EXISTS'),'OVERWRITE');other=work/'group.sqlite';other.write_bytes(b'scope marker');denied=invoke(reader+['/svc/followup_snapshot.py'],request(),2);need(denied==dict(error='SOURCE_SET'),'MIXED_DIR');other.unlink();need(sorted(p.name for p in out.iterdir())==sorted([r1['archive'],r2['archive']]) and H((out/r2['archive']).read_bytes())==r2['archive_sha256'] and H(canary.read_bytes())==control_hash,'PUBLISH_OR_CONTROL_CHANGE');rt.emit('observation',dict(proof=dict(main_only=rawonly(),before_cut=[a['recordId'],b['recordId']],after_cut=committed(wconn),uncommitted=ghost,reader_uid=61124,old_reader=native,preflight=comparison,denials=[again['error'],denied['error']],control_canary_unchanged=True)))
    need(not root.exists(),'CLEAN');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',snapshots=2,setup_writes=3,restores=0,model_calls=0,employee_starts=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(e.__traceback__)[-5:]]));sys.exit(2)
