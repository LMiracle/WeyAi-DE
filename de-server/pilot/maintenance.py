"""In-place operations on the single, pre-enrolled pilot seat. No user paths or commands."""
import hashlib, json, os, re, sqlite3, subprocess, sys, time
from contextlib import closing
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import pilot_bundle as bundle
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'de-server/release'),str(ROOT/'de-client/pilot'),str(ROOT/'de-client/sales')]
from employee_upgrade import Upgrade
from ledger import Ledger,Principal,canon,key,need
from pilot_policy import accept_control

# Client socket is reached as the actual seat account, not as broker root.
WIRE=r"""import json,os,socket,struct,sys
with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
    s.settimeout(10);s.connect(sys.argv[1])
    if struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=0:sys.exit(2)
    s.sendall(sys.stdin.buffer.read(4096)+b'\n');s.shutdown(socket.SHUT_WR)
    with s.makefile('rb') as f:sys.stdout.buffer.write(f.readline(1024))
"""

class Maintenance:
    def __init__(self,seat,worker,im,f,rt,box):
        self.s,self.worker,self.im,self.f,self.rt,self.box=seat,worker,im,f,rt,box
        self.control=seat.registry/'program';self.generation=0;self.state='running';self.last=None
        self.version='1.0.0';self.paused=False;self.attempt=None;self.stopped=None
        self.db=Ledger(seat.registry/'releases.sqlite');t=seat.cfg['target']
        self.target={k:t[k] for k in ('tenant','employee','instance','host')};self.target['im']=t['employee']
        self.binding='seat-local:'+key([t,seat.computer,seat.room,seat.digest])
        self.db.enroll(self.target,self.binding)
        self.storage=self.identities();self.audit=[]

    def identities(self):
        s=self.s;paths=(s.state,s.state/'progress.sqlite',s.slot/s.digest/'onboarding-config.json')
        need(all(x.resolve()==x for x in paths) and paths[1].is_file() and paths[1].stat().st_nlink==1,'STORAGE_CHANGED')
        return [self.f.identity(x) for x in paths]

    def retained(self):
        s=self.s;im=self.im
        need(self.identities()==self.storage and self.rt.w.file_sha(s.slot/s.digest/'onboarding-config.json')==s.digest,'STORAGE_CHANGED')
        with closing(sqlite3.connect((s.state/'progress.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
            db.execute('PRAGMA trusted_schema=OFF');db.execute('BEGIN')
            scope,=db.execute('SELECT binding FROM scope WHERE k=1').fetchone()
            need(json.loads(scope)==[s.cfg['target'],s.computer,s.room,s.owner],'WORKSPACE_CHANGED')
            settled={e['mid'] for (v,) in db.execute('SELECT entry FROM trace') if (e:=json.loads(v))['stage']=='settled'}
            rows=db.execute('SELECT mid,question,rid,answer FROM confirmed ORDER BY rowid').fetchall()
            pending=[] if self.box.online else db.execute('SELECT origin,ask,decision,reply FROM pending ORDER BY origin').fetchall()
            claims={r[0] for r in db.execute('SELECT id FROM claims')}
        chats=[];members=set()
        for actor,room in ((s.owner,im.dm),('A-peer',im.other)):
            api=self.rt.g_im._people._Company.view(im,actor,room);sql=self.rt.g_im._people._Company.sql(im,room)
            need(api==sql,'HISTORY_CHANGED');chats.append(sql)
            members.update(r['id'] for r in sql if r['author']==actor)
        need(settled==claims==members and self.box.job is None,'TURN_IN_PROGRESS')
        visible={r['id']:r for r in chats[0]}
        for mid,q,rid,a in rows:
            need(visible[mid]['body']==q and visible[mid]['author']==s.owner and visible[rid]['body']==a and
                 visible[rid]['author']==s.employee and visible[rid]['quote']==mid,'HISTORY_CHANGED')
        return key([scope,rows,pending,chats,sorted(claims)]),len(rows)

    def pin(self,version):
        if self.box.online:
            need(version==bundle.ONLINE_PIN['version'],'WRONG_PROGRAM')
            return bundle.ONLINE_PIN
        return bundle.PINS[version]

    def program(self):
        v=self.control.read_text();pin=self.pin(v)
        leaf=self.s.jail/'opt/weyai-de/pilot-programs'/v/'tenant_worker.py'
        need(v==self.version and leaf.resolve()==leaf and self.rt.w.file_sha(leaf)==pin['worker'],'PACKAGE_DRIFT')
        return pin

    def live(self):
        s=self.s
        w=self.f.worker_identity(s);code=Path('/proc')/str(w['pid'])/'root/svc/tenant_worker.py'
        need(self.rt.w.file_sha(code)==self.program()['worker'] and os.statvfs(code).f_flag&os.ST_RDONLY,'RUNTIME_DRIFT')
        ready=s.call('presence',s.cfg['target'],s.cfg['revision'],s.digest)
        need(ready.get('im_online') is True and ready.get('heartbeat') is True and ready.get('computer')==s.computer and
             ready.get('room')==s.room and ready.get('digest')==s.digest,'HEARTBEAT_UNKNOWN')
        return w

    def inspect(self):
        s=self.s;pin=self.program();anchor,count=self.retained();proc=None
        if self.paused:
            need(self.f.worker_gone(self.worker),'OLD_PROCESS_LIVE')
        else:
            w=self.live();need(w==self.worker,'PROCESS_CHANGED');proc=str(w['pid'])+':'+w['start']
        return dict(target=self.target,binding=self.binding,workspace=s.cfg['target']['workspace'],computer=s.computer,
                    profile=s.digest,storage=key(self.storage),anchor=anchor,package=pin,process=proc,online=not self.paused,readable=True)

    def status(self):
        v=self.inspect();return dict(state=self.state,version=self.version,generation=self.generation,anchor=v['anchor'],
                                    storage=v['storage'],process=v['process'],last=self.last)

    def broker(self,phase):
        s=self.s;t=self.ticket
        argv=[f'--reuid={s.uid}' if a.startswith('--reuid=') else a for a in self.rt.w.DROP]
        p=subprocess.run([*argv,'/usr/bin/python3','-IB','-c',WIRE,s.key+'.sock'],input=canon(dict(phase=phase,ticket=t,signature=self.signature)).encode(),
                         cwd=s.sock_dir,env=self.rt.w.ENV,capture_output=True,timeout=14)
        need(p.returncode==0,'BROKER_CONNECT')
        reply=json.loads(p.stdout);g=self.generation+int(phase=='start' or t['action']=='pause')
        need(reply==dict(phase=phase,request_id=t['request_id'],generation=g),'BROKER_UNCONFIRMED')

    def stop_old(self):
        need(self.retained()[0]==self.ticket['anchor'],'STALE_HISTORY')
        self.broker('stop');end=time.monotonic()+4
        while not self.f.worker_gone(self.worker) and time.monotonic()<end:
            try:os.waitpid(self.worker['pid'],os.WNOHANG)
            except ChildProcessError:pass
            time.sleep(.04)
        need(self.f.worker_gone(self.worker),'OLD_PROCESS_LIVE');self.paused=True
        self.stopped=self.worker['pid'];self.steps.append('stopped')

    def install_pinned(self):
        nxt=self.ticket['next'];s=self.s
        need(self.paused and self.retained()[0]==self.ticket['anchor'],'STALE_HISTORY')
        files=bundle.read(nxt);old=bundle.read(self.version)
        need(set(files)==set(old) and {k for k in files if files[k]!=old[k]}=={'tenant_worker.py'},'UNSUPPORTED_MIGRATION')
        bundle.stage(s.jail,nxt,files,self.f.private_file)
        tmp=s.registry/('program-'+self.ticket['request_id']);self.f.private_file(tmp,nxt.encode());os.replace(tmp,self.control)
        self.version=nxt;self.program();self.steps.append('installed')

    def start_candidate(self):
        need(self.paused and self.retained()[0]==self.ticket['anchor'] and self.program()['worker']==self.ticket['worker'],'PRESTART_DRIFT')
        self.broker('start');self.steps.append('started');self.paused=False
        end=time.monotonic()+22
        while True:
            try:w=self.live();break
            except Exception:
                if time.monotonic()>=end:raise
                time.sleep(.25)
        need(w['pid']!=self.worker['pid'] and w['state']==self.storage[0],'NEW_PROCESS_UNCONFIRMED')
        self.worker=w

    def apply(self,q):
        s=self.s;t=q['ticket'];sig=q['signature'];action=t['action']
        need(set(q)=={'op','ticket','signature'} and set(t)=={'target','revision','digest','computer','room','format','action','generation','request_id','expires','version','next','worker','anchor'},'INVALID_CONTROL')
        need(all(t[k]==s.cfg[k] for k in ('target','revision','digest','computer','room')) and t['format']=='de-pilot-maintain/1','TARGET_DRIFT')
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(s.cfg['public'])).verify(bytes.fromhex(sig),canon(t).encode())
        need(type(t['expires']) is int and time.time()<t['expires']<=time.time()+90 and re.fullmatch('[0-9a-f]{32}',t['request_id']),'STALE_CONTROL')
        need(not self.box.online or action in ('pause','resume'),'INVALID_CONTROL')
        cur=self.status();need(accept_control(action,cur,t['generation']) and cur['anchor']==t['anchor'],'STALE_CONTROL')
        nxt={'upgrade':'1.0.1','rollback':'1.0.0'}.get(action,self.version)
        need((t['version'],t['next'],t['worker'])==(self.version,nxt,self.pin(nxt)['worker']),'WRONG_PROGRAM')
        self.signature=sig;self.ticket=t;self.steps=[];self.state='unknown';self.attempt=t['request_id']
        before=self.inspect();role=self.target['tenant'];e=s.employee
        self.f.private_file(s.registry/('intent-'+self.attempt),canon(t).encode())
        if action in ('upgrade','rollback'):
            body={k:before[k] for k in ('target','binding','workspace','computer','profile','storage','anchor')}
            body.update(format='de-employee-package-upgrade/1',decision=self.attempt,old_process=before['process'],old=before['package'],candidate=bundle.PINS[nxt])
            u=Upgrade(self.db,body,self)
            # Only the signed publisher ticket authorizes this fixed pair. Runner has no signing key.
            u.action(Principal(role,'pilot-admin','publisher'),e,'approve',u.d)
            result=u.action(Principal(role,'pilot-runner','deployer'),e,'deploy',u.d)
            need(result['phase']=='verified','UNCONFIRMED_UPGRADE');self.steps.append('verified')
        elif action=='pause':self.stop_old()
        else:self.start_candidate()
        after=self.inspect();need(after['anchor']==before['anchor'] and after['storage']==before['storage'] and
            after['package']==self.pin(nxt) and after['online']==(action!='pause'),'MAINTENANCE_DRIFT')
        self.generation+=1;self.state='paused' if self.paused else 'running'
        self.last=dict(action=action,request_id=self.attempt,generation=self.generation,version=nxt)
        proof=dict(self.last,before=before,after=after,steps=self.steps,confirmed=self.retained()[1],inodes=self.storage)
        self.f.private_file(s.registry/('receipt-'+self.attempt),canon(proof).encode());self.audit.append(proof)
        self.rt.emit('observation',{'maintenance_'+str(self.generation):proof})
        return self.status()
