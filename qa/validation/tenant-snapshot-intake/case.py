from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,re,shutil,sqlite3,subprocess as sp,sys,traceback,uuid
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path[:0]=[str(QA/'tenant-runtime'),str(ROOT/'de-server/lifecycle')];import scenario as rt,rollback_preflight as pre
w=rt.w;need=rt.need;H=lambda b:sha256(b).hexdigest();enc=lambda x:json.dumps(x,sort_keys=True,separators=(',',':')).encode()

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','PRIVATE_SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('independent_registration')
    with TemporaryDirectory(dir='/tmp',prefix='received-pair-') as tmp:
        root=Path(tmp);svc=root/'svc';src=root/'work';incoming=root/'incoming';out=root/'handoffs';trust=root/'trust';reader=root/'reader';damaged=root/'network-copy'
        for p in (svc,src,incoming,out,trust,reader,damaged):p.mkdir(mode=0o700)
        for p in (svc,trust,reader):p.chmod(0o755)
        for p in (src,incoming,out):os.chown(p,61124,65534)
        # Operator pins and trusted reader are never supplied from an archive.
        wk=ROOT/'de-client/group/followup-work.mjs';shutil.copyfile(wk,reader/wk.name);(reader/wk.name).chmod(0o444)
        for f in [*(ROOT/'de-server/lifecycle'/s for s in ('followup_snapshot.py','rollback_preflight.py','followup_snapshot_intake.py')),QA/'tenant-followup-snapshot/writer.mjs',wk]:shutil.copyfile(f,svc/f.name);(svc/f.name).chmod(0o444)
        prefix=w.kernel_root()+['--ro-bind',str(svc),'/svc'];node=['--ro-bind',str(rt.seats.NODE),'/node'];bind=H(('employee-'+nonce).encode());archives={};records=[]
        def invoke(args,frame,rc=0):
            z=sp.run(args,input=enc(frame),env=w.ENV,capture_output=True,timeout=15);need(z.returncode==rc,'SUBPROCESS_'+str(z.returncode));return json.loads(z.stdout)
        reg=dict(format='de-followup-intake/1',handoff_id=str(uuid.uuid4()),binding=bind,reader_sha256=pre.READER_SHA)
        for i,label in enumerate(('before','current'),1):
            req=dict(action='sales.followup.register',ticket=str(uuid.uuid4()),attempt=str(uuid.uuid4()),binding=bind,messageId='m-fixture-'+str(i),due='2027-01-05');r=invoke(prefix+node+['--bind',str(src),'/followup-work','--',*w.DROP,'/node','/svc/writer.mjs'],dict(op='register',request=req));records.append(r)
            st=(src/'business.sqlite').stat();reg.update(source_dev=st.st_dev,source_ino=st.st_ino);c=dict(format='de-followup-capture/1',binding=bind,capture_id=str(uuid.uuid4()),reader_sha256=pre.READER_SHA,source_dev=st.st_dev,source_ino=st.st_ino);result=invoke(prefix+['--ro-bind',str(src),'/followup-work','--bind',str(incoming),'/snapshot-output','--',*w.DROP,'/usr/bin/python3','-IB','/svc/followup_snapshot.py'],c);need(result['rows']==i and result['capture_id']==c['capture_id'],'CAPTURE');reg[label]={k:result[k] for k in ('capture_id','archive_sha256','manifest_sha256','image_sha256')};archives[label]=incoming/result['archive'];need(H(archives[label].read_bytes())==result['archive_sha256'],'INDEPENDENT_PIN')
        f=trust/'registration.json';f.write_bytes(enc(reg));f.chmod(0o400);# Dedicated non-root reader can read the file; only root can change it.
        f.chmod(0o444);src_hash=H((src/'business.sqlite').read_bytes());trust_hash=H(f.read_bytes());rt.emit('observation',dict(registered=dict(registration_sha256=trust_hash,role_pins={k:reg[k] for k in ('before','current')},binding=bind,source=[reg['source_dev'],reg['source_ino']],reader_sha256=reg['reader_sha256'],handoff_id=reg['handoff_id'])));rt.mark('negative_transport')
        def intake(folder,rc):return invoke(prefix+['--ro-bind',str(folder),'/incoming','--ro-bind',str(trust),'/intake-trust','--ro-bind',str(reader),'/intake-reader','--bind',str(out),'/handoff-output','--',*w.DROP,'/usr/bin/python3','-IB','/svc/followup_snapshot_intake.py'],{},rc)
        damaged.chmod(0o755);oldfile=damaged/archives['before'].name;nowfile=damaged/archives['current'].name;shutil.copyfile(archives['before'],oldfile);shutil.copyfile(archives['before'],nowfile);oldfile.chmod(0o444);nowfile.chmod(0o444);denials=[]
        for case in ('replacement','truncation'):
            if case=='truncation':nowfile.chmod(0o600);nowfile.write_bytes(archives['current'].read_bytes()[:-24]);nowfile.chmod(0o444)
            r=intake(damaged,2);need(r==dict(error='ARCHIVE_PIN',activation_allowed=False,restore_allowed=False) and list(out.iterdir())==[],'NO_PUBLICATION');denials.append(dict(case=case,code=r['error'],published=0))
        rt.mark('receive_and_publish');result=intake(incoming,0);dest=out/reg['handoff_id'];need(result['handoff_id']==reg['handoff_id'] and result['captures']=={k:reg[k] for k in ('before','current')} and result['preflight']['current_only']==1 and dest.is_dir() and set(x.name for x in dest.iterdir())==set(pre.NAMES),'DELIVERY');files={x.name:H(x.read_bytes()) for x in dest.iterdir()};need(files=={'before.sqlite':reg['before']['image_sha256'],'current.sqlite':reg['current']['image_sha256'],'followup-work.mjs':pre.READER_SHA},'DELIVERED_BYTES');same=intake(incoming,2);need(same['error']=='HANDOFF_EXISTS' and set(out.iterdir())=={dest} and files=={x.name:H(x.read_bytes()) for x in dest.iterdir()},'IMMUTABLE_DEST');denials.append(dict(case='already_published',code=same['error'],published=1));
        rt.mark('independent_consumers');mounted=prefix+['--ro-bind',str(dest),'/copies'];verdict=invoke(mounted+['--',*w.DROP,'/usr/bin/python3','-IB','/svc/rollback_preflight.py','/copies'],result['pins']);need(verdict==result['preflight'] and verdict['comparison']=='retain_current','REAL_PREFLIGHT');probe=invoke(mounted+node+['--',*w.DROP,'/node','/svc/writer.mjs'],dict(op='read',before=1,current=2,all=records));need(probe==dict(before=1,current=2,matched=True),'READER');
        with closing(sqlite3.connect((src/'business.sqlite').as_uri()+'?mode=ro',uri=True)) as db:original=db.execute('SELECT recordId,messageId FROM followups ORDER BY rowid').fetchall()
        need(original==[(x['recordId'],x['messageId']) for x in records] and H((src/'business.sqlite').read_bytes())==src_hash and trust_hash==H(f.read_bytes()) and all(H(archives[k].read_bytes())==reg[k]['archive_sha256'] for k in archives),'UNCHANGED');rt.emit('observation',dict(proof=dict(negative=denials,result=result,independent=verdict,consumer=probe,files=files,source_unchanged=True,trust_unchanged=True,incoming_unchanged=True,original_rows=len(original),uid=61124,registration_mode=f.stat().st_mode&0o777,registration_uid=f.stat().st_uid)))
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',published=1,consumer_reads=2,restores=0,activations=0,model_calls=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-4:]]));sys.exit(2)
