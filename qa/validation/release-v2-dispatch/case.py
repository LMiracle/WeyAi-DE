from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,re,shutil,socket,sqlite3,subprocess as sp,sys,time,traceback,zipfile
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];QA=HERE.parent;E=ROOT/'qa/evidence';sys.path[:0]=[str(ROOT/'de-server/release'),str(QA/'tenant-runtime')]
import scenario as rt,installed_baseline as ib,local_trial_host as host,catalog
from control import Control
from ledger import Ledger,Principal,canon,key,Refused
w=rt.w;need=rt.need;emit=lambda k,v:rt.emit('observation',{k:v});H=lambda b:sha256(b).hexdigest();L=lambda p:json.loads(p.read_bytes())

def main(mode,nonce):
    need(mode=='accept' and os.getpid()==1 and re.fullmatch('[0-9a-f]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('independent_enrollment');base=E/'verify13-bundle-20261208T145408Z-2b6a14';app=E/'verify13-installed-211004c2b9c85815/layer';transport=L(QA/'tenant-program-rollback/upstream.json');pc=L(QA/'tenant-dsh-upgrade/candidate.json')['previous'];wheel=HERE/'transport/candidate.whl';need(w.file_sha(wheel)==pc['wheel_sha256']==transport['sha256'] and wheel.stat().st_size==transport['size'],'CANDIDATE_TRANSPORT');t=L(base/'registration/seat.json');org=t['tenant'];emp=t['employee'];need(t['host']==socket.gethostname(),'HOST');bind='docker-local:'+H(('private-seat-'+nonce).encode());decl=dict(target=t,binding=bind,runtime_root='4a93c6b5fd0a7a56ff25e16e18600c0aa1510835539f62e64e0cd985d1b30e7b',employee_root='c86f3831d1059d12fe1f2ac235b9bc11d442e6a22a46dee690fe97b8d659aa7a',runtime_sha256=rt.ARCHIVE_SHA,employee_sha256='7b9a9d39a907e8924ddca82deb090b2c297abd2bfa4804e27eb10496572071bf',route=emp+'/chat',cli_version='0.2.3-alpha.3');pub=Principal(org,'release-publisher','publisher');deployer=Principal(org,'release-deployer','deployer');viewer=Principal(org,'release-reviewer','viewer');decision='baseline-'+nonce
    with TemporaryDirectory(prefix='from-installed-',dir='/tmp') as tmp:
        root=Path(tmp);art=root/'artifacts';trust=root/'catalog-trust';seat=root/'installed-release';tools=root/'tools';lane=root/'lane';cand=root/'candidate';
        for p in (art,trust,seat,tools,lane,cand):p.mkdir(mode=0o700)
        tools.chmod(0o755);cand.chmod(0o755);os.chown(seat,w.UID,rt.GID);stage=lambda name,value:(root/name).write_bytes(canon(value).encode());
        for src,dst in [(base/'registration/local-test-root.der',trust/'runtime.der'),(app/'root.der',trust/'employee.der'),(E/'t05-web-20261208-004831/attempt1/web.sqlite',trust/'configuration.sqlite'),(base/'registration/seat.json',tools/'registration.json'),(ROOT/'de-client/distribution/install.py',tools/'install.py'),(ROOT/'de-client/distribution/employee_release.py',tools/'employee_release.py'),(ROOT/'de-server/release/receiver.py',tools/'receiver.py')]:shutil.copyfile(src,dst);dst.chmod(0o444)
        for n in ('runtime.der','employee.der'):shutil.copyfile(trust/n,tools/n);(tools/n).chmod(0o444)
        stage('catalog-trust/enrollment.json',decl);files=catalog.Inputs(base/'artifact/candidate.zip',app/'employee.zip',trust/'runtime.der',trust/'employee.der',trust/'configuration.sqlite');source=lambda:catalog.candidate(files,decl);body=source();bp=key(body);ledger=Ledger(root/'install-ledger.sqlite');ledger.enroll(t,bind);ledger.stage(body);log=[];work=root/'scratch';work.mkdir(mode=0o700);os.chown(work,w.UID,rt.GID)
        def receiver(verb,pin,feed=None):
            cmd=w.kernel_root()+['--bind',str(work),'/tmp',('--ro-bind' if verb=='inspect' else '--bind'),str(seat),'/seat','--ro-bind',str(tools),'/trusted','--',*w.DROP,'/usr/bin/python3','-IB','/trusted/receiver.py',verb,pin];kw=dict(stdin=feed) if hasattr(feed,'read') else dict(input=feed or b'');r=sp.run(cmd,**kw,capture_output=True,env=w.ENV,timeout=95,umask=0o077);o=json.loads(r.stdout);log.append(dict(action=verb,rc=r.returncode));
            if r.returncode:emit('receiver_error',o);raise ValueError('RECEIVER_FAILED')
            return o
        class Seat:
            def identity(self):return bind
            def install(self,b,pin):
                for k in ('runtime','employee'):
                    with getattr(files,k).open('rb') as f:ack=receiver('upload-'+k,b[k+'_sha256'],f);need(ack==dict(sha256=b[k+'_sha256'],bytes=getattr(files,k).stat().st_size),'UPLOAD')
                need(receiver('apply',pin,canon(b).encode())=={'applied':pin},'INSTALL')
            def inspect_release(self,pin):return receiver('inspect',pin)|dict(binding=bind)
        control=Control(ledger,source,Seat());rt.mark('install_signed_pair');control.action(pub,emp,'approve',bp);installed=control.action(deployer,emp,'deploy',bp);need(installed['deployment']=='installed_verified' and [x['action'] for x in log]==['upload-runtime','upload-employee','apply','inspect'],'INSTALL_CHAIN');
        with closing(sqlite3.connect(ledger.path.as_uri()+'?mode=ro',uri=True)) as db:
            row=db.execute('SELECT digest,approver,phase,facts FROM heads WHERE org=? AND employee=?',(org,emp)).fetchone();journal=db.execute('SELECT event FROM journal ORDER BY id').fetchall()
        need(row[:3]==(bp,pub.actor,'installed_verified') and json.loads(row[3])==installed['last_receipt'] and journal==[(s,) for s in ('staged','approved','dispatch_reserved','installed_verified')],'COLD_LEDGER');emit('install',dict(enrollment=t,binding=bind,digest=bp,approval_revision=body['config_revision'],config_approval=body['config_approval'],approver=row[1],journal=journal,facts=json.loads(row[3]),operations=log));
        # Receiver has exited. Take exclusive ownership of this test snapshot; no shared host or running worker.
        for p in [seat,*seat.rglob('*')]:
            need(not p.is_symlink(),'INSTALL_TREE');os.chown(p,0,0);p.chmod(0o700 if p.is_dir() else (0o555 if p.name==host.EXE else 0o444))
        with zipfile.ZipFile(wheel) as z:
            need(z.namelist().count(pc['member'])==1 and z.getinfo(pc['member']).file_size==pc['bytes'],'SLOT');
            with z.open(pc['member']) as fi,(cand/host.EXE).open('xb') as fo:shutil.copyfileobj(fi,fo)
        (cand/host.EXE).chmod(0o555);need(w.file_sha(cand/host.EXE)==pc['sha256'],'SLOT_HASH');oldpath=seat/'current/active'/host.EXE;prev_inode=oldpath.stat().st_ino;receipt_key=key(installed['last_receipt']);
        sys.path.insert(0,str(HERE));import resources,dispatch
        rt.mark('verified_profile_and_sources');pins={'previous':dict(version=installed['last_receipt']['cli_version'],sha256=installed['last_receipt']['runtime_files'][host.EXE]),'candidate':dict(version=pc['version'],sha256=pc['sha256'])};regfacts,pf,items,business=resources.prepare(root,t,decision,pins);origin=regfacts['target'];need(all(t[k]==origin[k] for k in ('tenant','employee','host','instance')) and pf['profile']==regfacts['digest'],'PROFILE_INSTALL_JOIN');ticket=dict(format='de-installed-baseline-intent/1',decision=decision,base=bp,binding=bind,target=origin,room=t['im'],profile=pf['profile'],memory=pf['memory'],slot_public=regfacts['public'],revision=regfacts['revision'],generation=1,uid=w.UID,candidate=pins['candidate'],candidate_files={host.EXE:pc['sha256']},baseline=items[0],issued=int(time.time())-1,expires=int(time.time())+290);stage('baseline-intent.json',ticket);rt.mark('generate_once');out=sp.run(['/usr/bin/python3','-IB',str(ROOT/'de-server/release/installed_baseline.py'),str(root),key(ticket)],capture_output=True,timeout=55);value=json.loads(out.stdout);need(out.returncode==0 and value['receipt_sha256']==receipt_key,'DERIVE');reg=L(root/'registration.json');need(key(reg)==value['registration_sha256'] and reg['format']=='de-local-observer/2' and reg['programs']==pins and reg['target']==origin and reg['baseline']==items[0] and reg['memory']==pf['memory'],'V2');emit('registration',dict(result=value,reg=reg,intent=key(ticket),members=len(items),installed_inode=prev_inode));rt.mark('one_positive_dispatch');before_data=w.file_sha(business);result=dispatch.exercise(root,Seat(),source,origin,t['im'],reg,items,emit);emit('complete',result);need(w.file_sha(business)==before_data and oldpath.stat().st_ino==prev_inode and w.file_sha(oldpath)==reg['programs']['previous']['sha256'] and result['claims']['previous']['inode']==prev_inode and not (root/'previous').exists(),'ACTIVE_OR_DATA_DRIFT')
    need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',installs=1,trial_dispatches=1,scope_items=2,employee_reactivations=0,fallback_model_calls=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)[-6:]]));sys.exit(2)
