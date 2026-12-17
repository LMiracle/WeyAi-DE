"""Bind the v1.2 host to an isolated, signed Cumora/DSH seat. No web-selected commands."""
from contextlib import ExitStack
from pathlib import Path
import os
import json
import re
import secrets
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/p) for p in ('de-server/pilot','de-client/resident')]
import launch as pilot
from tenant_departure import DepartureControl
from turn_host import TurnHost
from employee_runtime import Runtime
from directory_store import require,revision_digest
from resident_web import FRAME_LIMIT, resident_entry


class ResidentPrivate(pilot.OnlinePrivate):
    output_limit=FRAME_LIMIT

    @staticmethod
    def configure_frames(stack):
        # Private.request reads its input bound from the transport module.
        stack.callback(setattr,pilot.t,'LIMIT',pilot.t.LIMIT)
        pilot.t.LIMIT=FRAME_LIMIT


class ResidentTrial(pilot.OnlineTrial):
    maintenance=pilot.Trial.maintenance
    def prepare(self,actor,org,emp,pin):
        detail=self.d.store.detail(actor,org,emp)
        require(detail['digest']==pin and detail['profile']==self.expected_profile,'CONFIG_DRIFT')
        return pilot.BaseTrial.prepare(self,actor,org,emp,pin)


class Installed:
    def __init__(self,folder,nonce,*,boot=None):
        require(boot in (None,'first','recover'),'BOOT_MODE')
        self.boot=boot
        require(re.fullmatch('[a-f0-9]{16}',nonce),'NONCE')
        self.nonce=nonce
        self.runtime=Runtime(nonce)
        self.org='windows-chat-'+nonce
        self.folder=Path(folder)
        self.stack=ExitStack()
        self.rec=dict(private={},private_phases=[])
        self.turn=None
        self.state='draft'
        self.digest=None
        self.receipt=None
        self.last_check=''

    def __enter__(self):
        try:
            self.open()
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self,*args):
        self.stack.close()

    def guest_script(self):
        script=pilot.script(self.nonce,True).decode()
        replace=pilot.t.exact_replace
        kit=self.runtime.path+'/kit'
        script=replace(script,'mount --bind /root/.nvm/versions/node/v24.14.1/bin /tmp/a02-original-node',f"""mount --bind {kit}/bin /tmp/a02-original-node
mount -t overlay overlay -o lowerdir={kit}/bin:/usr/bin /usr/bin
mount -t overlay overlay -o lowerdir={kit}/lib:/usr/lib /usr/lib
[[ /usr/bin/python3.12 -ef {kit}/bin/python3.12 ]] || cmp /usr/bin/python3.12 {kit}/bin/python3.12
/usr/bin/python3 -IB -c 'import sqlite3,cryptography'""")
        if not self.boot:
            return replace(script,' online-web <&8',' resident-web <&8').encode()
        # Bind before /var/lib is hidden, then move inside the new private /run.
        source='/var/lib/weyai-resident/'+self.nonce
        pre=f"""[[ $(realpath -e {source}) = {source} && $(stat -c '%u:%g:%a' {source}) = 0:0:700 ]]
install -d -m700 /tmp/de-persist
mount --bind {source} /tmp/de-persist
mount -o remount,bind,nosuid,nodev,noexec /tmp/de-persist
cd /tmp/a02-project"""
        script=replace(script,'cd /tmp/a02-project',pre)
        script=replace(script,'chmod 1777 /dev/shm',"""install -d -m700 /run/resident
mount --move /tmp/de-persist /run/resident
chmod 1777 /dev/shm""")
        return replace(script,' online-web <&8',' resident-'+self.boot+' <&8').encode()

    def open(self):
        pilot.payload.read_online()
        self.versions=self.runtime.ensure()
        if not self.boot:self.stack.callback(self.runtime.remove_if_present)
        t=pilot.t
        root=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04',
              '-u','root','--cd',str(ROOT),'--exec',*t.WSL_ENV]
        unit='weyai-tenant-runtime-'+self.nonce+'.scope'
        ResidentPrivate.configure_frames(self.stack)
        self.peer=ResidentPrivate(root,unit,self.guest_script(),self.rec,lifetime=1800)
        self.stack.callback(self.peer.close)
        self.setup=self.peer.receive(110)
        require(set(self.setup)=={'computer','room','other','port'},'SETUP')
        self.web=self.stack.enter_context(resident_entry(self.peer,self.setup['room']))
        if self.boot=='recover':require((self.folder/'seat.sqlite').is_file(),'RESTORE_REQUIRED')
        self.store=t.Employees(self.folder/'seat.sqlite')
        if self.boot!='recover':
            self.store.provision(self.org,'v1.2 · 本机员工',t.WORKSPACE,pilot.ACTOR)
            self.store.resource(self.org,'owner',t.OWNER,'负责人')
            self.store.resource(self.org,'host',t.HOST,'本机 WSL')
        self.seat=pilot.Transport(self.peer,self.org)
        self.delivery=t.Delivery(self.store,self.seat)
        self.trial=ResidentTrial(self.delivery,self.seat,self.peer,self.setup,self.org,self.web)
        self.gate=t.RuntimeGate(self.delivery)
        self.trial.runtime=self.gate
        self.args=(pilot.ACTOR,self.org,pilot.EMP)
        self.departure=DepartureControl(self.delivery)

    def installed_profile(self,r):
        # Read back the signed slot, not the editable console draft.
        from employee_identity import DOCS
        deployed=self.peer.request(dict(op='profile_read',pin=self.pin),timeout=12)
        p=dict(r['profile']);p.update(deployed)
        require(set(deployed)==set(DOCS)|{'name','owner'} and revision_digest(p)==self.digest,'INSTALL_PROFILE_DRIFT')
        return dict(profile=p,digest=self.digest)

    def install(self,r):
        require(self.state=='draft' and self.digest is None,'ALREADY_INSTALLED')
        require(revision_digest(r['profile'])==r['digest'],'CONFIG_DRIFT')
        p=r['profile']
        require(p['owner']==pilot.t.OWNER,'OWNER')
        self.digest=r['digest']
        profile=dict(name=p['name'],owner=p['owner'],host=pilot.t.HOST,groups=[],plugins=[],skills=[],
                     **{k:p[k] for k in ('soul','agent','rules','memory')})
        rev=self.store.save(*self.args,0,profile)['revision']
        self.pin=self.store.freeze(*self.args,rev)['digest']
        self.trial.expected_profile=profile
        self.trial.prepare(*self.args,self.pin)
        self.gate.onboard(*self.args,seen=self.pin)
        self.refresh(wait=45)
        work=self.folder/'employee'
        work.mkdir(mode=0o700)
        self.session=self.stack.enter_context(ExitStack())
        self.turn=self.session.enter_context(TurnHost(self.peer,work,self.installed_profile(r)))
        self.turn.workspace.runtime=self.runtime
        self.expiry=time.time()+1500
        self.turn.resume(self.expiry)
        self.state='running'

    def checkpoint(self):
        require(self.boot and self.state in ('running','paused'),'CHECKPOINT_STATE')
        saved=self.state
        if saved=='running':self.transition('pause')
        proof=self.peer.request({'op':'checkpoint'},timeout=20)
        from store import canon
        doc=dict(runtime=self.runtime.pin,saved=saved,sha=proof['sha'],pin=self.pin,device=self.setup['computer'],room=self.setup['room'],
                 digest=self.digest,expiry=self.expiry,used=self.turn.bridge.used())
        sig=self.delivery._sign(self.org,'sign',canon(doc).encode())
        with (self.folder/'handoff.json').open('x',encoding='utf8') as out:
            json.dump([doc,sig],out);out.flush();os.fsync(out.fileno())
        self.state='stopped'

    def restore(self,r):
        from store import canon
        require(self.boot=='recover' and self.state=='draft','RESTORE_REQUIRED')
        path=self.folder/'handoff.json'
        doc,sig=json.loads(path.read_bytes())
        active=r['status']=='running' and not r['pending'] and doc['saved']=='running'
        resume=r['status']=='unknown' and (r['pending'] or {}).get('op')=='resume' and doc['saved']=='paused'
        require(active or resume,'RESTORE_REQUIRED')
        require(doc['runtime']==self.runtime.pin and doc['device']==r['device']==self.setup['computer'] and doc['room']==self.setup['room']
                and doc['digest']==r['digest']==revision_digest(r['profile']),'RESTORE_BINDING')
        self.digest=r['digest'];self.pin=doc['pin'];self.expiry=doc['expiry']
        require(time.time()<self.expiry,'EXPIRED')
        with self.store.tx() as db:
            binding=self.gate._binding(db,*self.args)
            require(binding and binding[2:5]==(self.pin,r['device'],doc['room']),'RESTORE_BINDING')
            target,rev,pin,computer,room,url,user=binding
            cfg=self.delivery._candidate(db,*self.args,pin)
            require(all(cfg['profile'][k]==r['profile'][k] for k in ('name','soul','agent','rules','memory','owner')) and user==self.seat.user,'CONFIG_DRIFT')
            public=db.execute('SELECT public FROM profile_targets WHERE org=? AND employee=?',self.args[1:]).fetchone()[0]
            require(sig['public']==public and sig==self.delivery._sign(self.org,'sign',canon(doc).encode()),'SIGNER_CHANGED')
        work=self.folder/'employee'
        require((work/'requests.sqlite').is_file() and (work/'files').is_dir(),'WORKSPACE_MISSING')
        self.session=self.stack.enter_context(ExitStack())
        self.turn=self.session.enter_context(TurnHost(self.peer,work,dict(digest=self.digest)))
        self.turn.workspace.runtime=self.runtime
        require(self.turn.bridge.used()==doc['used'],'MODEL_BINDING')
        self.seat.binding=binding[:3];self.seat.pin=self.trial.pin=pin;self.trial.started=True
        self.gate.change_member_origin(*self.args,pin,computer,room,url,self.web.origin+'/')
        self.state='unknown'
        require(self.peer.request({'op':'restore'},timeout=20)=={'sha':doc['sha']},'RESTORE_DRIFT')
        require(self.seat.call('inspect',target,rev,pin)==self.delivery._install_facts(cfg,target),'INSTALL_BINDING')
        ticket=dict(format='de-activate/1',target=target,revision=rev,digest=pin,computer=computer,room=room,
                    request_id=secrets.token_hex(16),expires=min(int(self.expiry),int(time.time())+60))
        signed=self.delivery._sign(self.org,'sign',canon(ticket).encode())
        require(signed['public']==public,'SIGNER_CHANGED')
        ack=self.seat.call('activate',target,rev,pin,ticket=ticket,signature=signed['signature'])
        require(ack==dict(state='start_requested',digest=pin),'ACTIVATION_RECONCILE')
        self.refresh(wait=45)
        require(self.installed_profile(r)['profile']==self.turn.profile,'PROFILE_DRIFT')
        self.turn.resume(self.expiry)
        path.unlink()
        self.state='running'

    def refresh(self,wait=0):
        end=time.monotonic()+wait
        while True:
            result=self.gate.observe(*self.args,seen=self.pin)
            if result.get('im_online') and result.get('computer')==self.setup['computer']:
                self.last_check=result['last_heartbeat_check_at']
                return
            require(time.monotonic()<end,'HEARTBEAT_MISSING')
            time.sleep(.35)

    def transition(self,op):
        require(self.turn is not None and self.state==('paused' if op=='resume' else 'running'),'INVALID_TRANSITION')
        if op!='pause':require(time.time()<self.expiry,'EXPIRED')
        steps=('pause','resume') if op=='restart' else (op,)
        current=self.trial.maintenance(*self.args,self.pin,None,{})
        require(current['state']==self.state,'STATE_DRIFT')
        old=current['process']
        self.turn.pause()
        self.state='unknown'
        self.last_check=''
        for step in steps:
            body={k:current[k] for k in ('generation','anchor')}
            current=self.trial.maintenance(*self.args,self.pin,step,body)
            require(current['state']==('paused' if step=='pause' else 'running'),'STATE_DRIFT')
        if op!='pause':
            require(current['process'] and current['process']!=old,'PROCESS_DRIFT')
            self.refresh(wait=15)
            self.turn.resume(self.expiry)
        self.state=current['state']

    def execute(self,op,r):
        if op=='onboard':
            self.install(r)
        else:
            require(self.digest==r['digest'] and self.setup['computer']==r['device'],'DEVICE_DRIFT')
            if op=='state':
                if self.state=='running':self.refresh()
            elif op=='chat':
                return dict(imUrl=self.trial.member_entry(self.org,pilot.EMP,self.pin,self.web.origin+'/'))
            elif op in ('pause','resume','restart'):
                self.transition(op)
            elif op=='retire':
                self.turn.pause()
                prev=self.departure.preview(*self.args)
                require(prev['state']=='eligible' and prev['deployment']['digest']==self.pin,'DEPARTURE_DRIFT')
                result=self.departure.retire(*self.args,dict(confirm=True,deployment=prev['deployment']))
                require(result['state']=='departed' and len(result['checks'])==6 and all(result['checks'].values()),'RETIRE_UNKNOWN')
                self.session.close()
                self.final_used=self.turn.bridge.used()
                self.turn.remove_workspace()
                self.runtime.remove()
                self.state='retired'
                self.last_check=''
            else:
                raise ValueError('INVALID_TRANSITION')
        if op!='state':self.receipt=r['pending']
        return dict(status=self.state,device=self.setup['computer'],digest=self.digest,
                    version='1.2.1 · '+' / '.join(self.versions.splitlines()) if self.state!='retired' else '1.2',
                    activity={} if self.state=='retired' else self.turn.bridge.activity(),
                    used=self.final_used if self.state=='retired' else self.turn.bridge.used(),receipt=self.receipt,heartbeat=self.last_check,
                    workspace='.de-local/resident/employee/files' if self.state=='running' else '')
