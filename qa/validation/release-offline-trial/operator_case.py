"""Isolated provisioning for the real release API and deployer CLI. No shared/remote target."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Thread
import json,os,secrets,subprocess as sp,sys
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'))
from ledger import Ledger,Principal,key
from control import Control,local_api
H=lambda data:sha256(data).hexdigest()

def exercise(root,target,room,m,pins,baseline,probe,readback):
    org,emp=target['tenant'],target['employee'];base_target={k:target[k] for k in ('tenant','employee','host','instance')}|dict(im=room);binding='docker-local:'+H(('isolated-fixture-'+m['decision']).encode());db=root/'published.sqlite';lane=root/'selector';counts={'slots':[],'readbacks':0};commands=[];P=Principal(org,'trial-publisher','publisher');D=Principal(org,'trial-deployer','deployer');V=Principal(org,'trial-viewer','viewer');X=Principal('other-tenant','trial-other','deployer');tokens={name:secrets.token_hex(32) for name in ['P','D','V','X']};res={tokens[k]:v for k,v in [('P',P),('D',D),('V',V),('X',X)]}
    # Existing install is a bounded prerequisite, not another dispatch exercise. Local fixture
    # supplies the enrolled binding; derive the old ELF hash from actual mounted program bytes.
    exe=root/'previous'/'deepseek-harness-sdk-runtime-linux-x64';old_sha=H(exe.read_bytes());assert old_sha==pins['previous']['sha256'];base=dict(format='de-release/1',binding=binding,target=base_target,cli_version=pins['previous']['version'],config_approval=m['profile'],runtime_sha256=H(b'fixture-old-package'),employee_sha256=H(b'fixture-employee-package'),runtime_manifest=H(b'fixture-runtime-manifest'),employee_manifest=H(b'fixture-employee-manifest'),runtime_files={exe.name:old_sha},employee_files={'employee.py':H((ROOT/'de-client/employee/employee.py').read_bytes())},route=emp+'/chat');bp=key(base);store=Ledger(db);store.enroll(base_target,binding);store.stage(base);store.approve(P,emp,bp);store.reserve(D,emp,bp);facts={k:base[k] for k in ('binding','target','cli_version','config_approval','runtime_sha256','employee_sha256','runtime_manifest','employee_manifest','runtime_files','employee_files','route')};store.record(D,emp,bp,facts|dict(release=bp,im_online=None));
    class Target:
        def identity(self):return binding
        def install(self,*a):raise RuntimeError('INSTALL_OUT_OF_SCOPE')
        def presence(self,*a):raise RuntimeError('PRESENCE_OUT_OF_SCOPE')
        def probe(self,role,pin):counts['slots'].append(role);return probe(role,pin)
        def readback(self,decision):assert decision==m['decision'];counts['readbacks']+=1;return readback(decision)
    target_adapter=Target()
    def compose(enabled):
        c=Control(Ledger(db),lambda:base,target_adapter)
        if enabled:c.configure_offline_trial(lane,bp,m,baseline,target_adapter)
        return c
    @contextmanager
    def server(ctrl):
        with local_api(ctrl,res.get) as srv:
            thread=Thread(target=srv.serve_forever,daemon=True);thread.start()
            try:yield srv.server_port
            finally:srv.shutdown();thread.join(4);assert not thread.is_alive()
    def cli(port,actor,flag=None,tag=None):
        forbidden=root/'must-not-create.sqlite';cmd=['/usr/bin/python3','-IB',str(ROOT/'de-server/tenant/manage.py'),'--db',str(forbidden),'offline-trial',emp,'--port',str(port)]+([] if flag is None else [flag,tag]);r=sp.run(cmd,input=tokens[actor].encode()+b'\n',capture_output=True,timeout=150);assert not forbidden.exists() and not r.stderr;v=json.loads(r.stdout);commands.append(dict(actor=actor,operation=flag or 'GET',exit=r.returncode,status=v.get('phase',v.get('error')),activation_allowed=v.get('activation_allowed')));return v
    with server(compose(False)) as port:assert cli(port,'P')=={'error':'NOT_FOUND'}
    c=compose(True)
    with server(c) as port:
        before=cli(port,'V');tag=before['digest'];assert before['phase']=='preview' and tag!=bp and not before['activation_allowed'];assert cli(port,'X')=={'error':'NOT_FOUND'};assert cli(port,'V','--approve',tag)=={'error':'FORBIDDEN'};assert cli(port,'D','--run',tag)=={'error':'NOT_APPROVED'};assert cli(port,'P','--approve',bp)=={'error':'STALE'};assert cli(port,'P','--approve',tag)['phase']=='approved';assert counts=={'slots':[],'readbacks':0};out=cli(port,'D','--run',tag);assert out.get('phase')=='verified_offline_rollback',out
    with server(compose(True)) as port:
        final=cli(port,'D','--run',tag);assert final==out and cli(port,'V')==out
    with store.tx(False) as c:
        log=[tuple(r) for r in c.execute('SELECT actor,event FROM journal WHERE digest=? ORDER BY id',(tag,))];head=c.execute('SELECT digest,phase FROM heads').fetchone();row=c.execute('SELECT phase,deployer,approver,last_proof FROM offline_trials WHERE digest=?',(tag,)).fetchone();assert tuple(head)==(bp,'installed_verified') and row['phase']==out['phase'] and row['deployer']==D.actor and row['approver']==P.actor and json.loads(row['last_proof'])==out['last_receipt']
    assert log==[('catalog','offline_staged'),(P.actor,'offline_approved'),(D.actor,'offline_trial_reserved'),(D.actor,'offline_verified_offline_rollback')] and counts=={'slots':['candidate','previous'],'readbacks':2};return dict(commands=commands,wire='private CLI -> local_api -> Control -> Slots -> observed readbacks',counts=counts,receipt=final,base=bp,base_state='installed_verified',fixture_enrollment=True,journal=log)
