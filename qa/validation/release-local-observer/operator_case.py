"""Isolated provisioning for the real release API and deployer CLI. No shared/remote target."""
from contextlib import contextmanager,closing
from hashlib import sha256
from pathlib import Path
from threading import Thread
import json,os,secrets,subprocess as sp,sys,socket,sqlite3,shutil
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'))
from ledger import Ledger,Principal,key
from control import Control,local_api
H=lambda data:sha256(data).hexdigest()

def exercise(root,target,room,m,pins,items,reg):
    import local_trial_host as h
    org,emp=target['tenant'],target['employee'];base_target={k:target[k] for k in ('tenant','employee','host','instance')}|dict(im=room);binding='docker-local:'+H(('isolated-fixture-'+m['decision']).encode());db=root/'published.sqlite';lane=root/'selector';counts={'slots':[],'readbacks':0};commands=[];P=Principal(org,'trial-publisher','publisher');D=Principal(org,'trial-deployer','deployer');V=Principal(org,'trial-viewer','viewer');X=Principal('other-tenant','trial-other','deployer');tokens={name:secrets.token_hex(32) for name in ['P','D','V','X']};res={tokens[k]:v for k,v in [('P',P),('D',D),('V',V),('X',X)]}
    # Existing install is a bounded prerequisite, not another dispatch exercise. Local fixture
    # supplies the enrolled binding; derive the old ELF hash from actual mounted program bytes.
    exe=root/'previous'/'deepseek-harness-sdk-runtime-linux-x64';old_sha=H(exe.read_bytes());assert old_sha==pins['previous']['sha256'];base=dict(format='de-release/1',binding=binding,target=base_target,cli_version=pins['previous']['version'],config_approval=m['profile'],runtime_sha256=H(b'fixture-old-package'),employee_sha256=H(b'fixture-employee-package'),runtime_manifest=H(b'fixture-runtime-manifest'),employee_manifest=H(b'fixture-employee-manifest'),runtime_files={exe.name:old_sha},employee_files={'employee.py':H((ROOT/'de-client/employee/employee.py').read_bytes())},route=emp+'/chat');bp=key(base);store=Ledger(db);store.enroll(base_target,binding);store.stage(base);store.approve(P,emp,bp);store.reserve(D,emp,bp);facts={k:base[k] for k in ('binding','target','cli_version','config_approval','runtime_sha256','employee_sha256','runtime_manifest','employee_manifest','runtime_files','employee_files','route')};store.record(D,emp,bp,facts|dict(release=bp,im_online=None));
    class BaseIdentity:
        def identity(self):return binding  # trusted synthetic enrollment only, not an observation callback
    target_adapter=BaseIdentity();deps={'candidate':{'deepseek-harness-sdk-runtime-linux-x64':pins['candidate']['sha256'],h.NATIVE:'23048ee9bb5ee3bc20bce334b2fc7d3b5ad9c6b17028d0d40c2c54e199f0b826',h.SYSTEM:'dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487'},'previous':{'deepseek-harness-sdk-runtime-linux-x64':pins['previous']['sha256']}};r=dict(format='de-local-observer/1',binding=binding,base=bp,**m,baseline=items[0],room=room,executable_files=deps,uid=61124,generation=1,slot_public=reg['public'],revision=reg['revision']);pin=key(r)
    for name,v in [('registration.json',r),('retained.json',dict(decision=m['decision'],target=target,items=items))]:p=root/name;p.write_text(json.dumps(v));p.chmod(0o444)
    (root/'previous/probe-profile.json').write_text(json.dumps(h.profile_template()));(root/'previous/probe-profile.json').chmod(0o444)
    # Real child process, installed root-owned fixed code. Only roots/decision are chosen
    # by private test provisioning; there is NO QA probe or readback implementation.
    tree=root/'installed';prod=[f'de-server/release/{n}.py' for n in ('local_trial_host','local_trial_readback','target_scope_guard','ledger')]+['de-server/lifecycle/lifecycle.py','de-server/lifecycle/program_trial.py',*h.SUPPORT.values()];
    for name in prod:
        p=tree/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,p);p.chmod(0o444)
    cmdpath=tree/'de-server/release/local_trial_host.py';
    @contextmanager
    def observer():
        client,host=socket.socketpair();proc=sp.Popen(['/usr/bin/python3','-IB',str(cmdpath),str(host.fileno()),str(root),pin,str(os.geteuid())],pass_fds=[host.fileno()],stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'});host.close()
        try:yield client
        finally:
            client.close()
            try:rc=proc.wait(timeout=8)
            except sp.TimeoutExpired:proc.kill();proc.wait();raise
            assert rc==0,'OBSERVER_EXIT'
    def compose(sock):
        c=Control(Ledger(db),lambda:base,target_adapter);c.configure_local_offline_trial(lane,sock,pin,m['decision']);return c
    @contextmanager
    def server(ctrl):
        with local_api(ctrl,res.get) as srv:
            thread=Thread(target=srv.serve_forever,daemon=True);thread.start()
            try:yield srv.server_port
            finally:srv.shutdown();thread.join(4);assert not thread.is_alive()
    def cli(port,actor,flag=None,tag=None):
        forbidden=root/'must-not-create.sqlite';cmd=['/usr/bin/python3','-IB',str(ROOT/'de-server/tenant/manage.py'),'--db',str(forbidden),'offline-trial',emp,'--port',str(port)]+([] if flag is None else [flag,tag]);r=sp.run(cmd,input=tokens[actor].encode()+b'\n',capture_output=True,timeout=150);assert not forbidden.exists() and not r.stderr;v=json.loads(r.stdout);commands.append(dict(actor=actor,operation=flag or 'GET',exit=r.returncode,status=v.get('phase',v.get('error')),activation_allowed=v.get('activation_allowed')));return v
    def target_rows():
        with closing(sqlite3.connect((root/'observations.sqlite').as_uri()+'?mode=ro',uri=True)) as c:return [(k,json.loads(v)) for k,v in c.execute('SELECT role,proof FROM claims ORDER BY rowid')]
    with observer() as sock:
        # Identity mismatches cannot bind this client or allocate a program claim.
        h.send(sock,dict(format='de-local-observe/1',registration='f'*64,decision=m['decision'],action='describe'));assert h.frame(sock)=={'ok':False};assert not (root/'observations.sqlite').exists()
        c=compose(sock)
        with server(c) as port:
            view=cli(port,'V');tag=view['digest'];assert view['phase']=='preview' and not view['activation_allowed'];assert cli(port,'P','--approve',tag)['phase']=='approved';assert not (root/'observations.sqlite').exists();out=cli(port,'D','--run',tag);print('@observation '+json.dumps(dict(dispatch_result=out)),flush=True);
            if out.get('phase')!='verified_offline_rollback':
                with closing(sqlite3.connect((root/'observations.sqlite').as_uri()+'?mode=ro',uri=True)) as db2:print('@observation '+json.dumps(dict(claim_state=db2.execute('SELECT role,proof IS NOT NULL FROM claims ORDER BY rowid').fetchall())),flush=True)
                raise ValueError('TARGET_NOT_VERIFIED')
            observed=target_rows();assert [k for k,v in observed]==['candidate','previous'] and observed[1][1]['observed_items']==items
    # Fresh host process and release controller against original registrations. No seed/slot replay.
    with observer() as sock,server(compose(sock)) as port:
        final=cli(port,'D','--run',tag);assert final==out and target_rows()==observed and cli(port,'V')==out
        moved=root/'previous'/'held-elf';exe.rename(moved)
        try:assert cli(port,'D','--run',tag).get('error')=='LOCAL_OBSERVER_UNCONFIRMED' and target_rows()==observed
        finally:moved.rename(exe)
        anchor=root/'business/business.sqlite';withhold=root/'business/unavailable';anchor.rename(withhold)
        try:drift=cli(port,'D','--run',tag);assert drift.get('error')=='TRIAL_UNCONFIRMED' or drift.get('error')=='LOCAL_OBSERVER_UNCONFIRMED';assert target_rows()==observed
        finally:withhold.rename(anchor)
    with store.tx(False) as c:journal=[tuple(row) for row in c.execute('SELECT actor,event FROM journal WHERE digest=? ORDER BY id',(tag,))];assert c.execute('SELECT phase FROM heads').fetchone()[0]=='installed_verified'
    assert journal==[('catalog','offline_staged'),(P.actor,'offline_approved'),(D.actor,'offline_trial_reserved'),(D.actor,'offline_verified_offline_rollback')];return dict(receipt=final,claims=dict(observed),pin=pin,base=bp,journal=journal,commands=commands,cold_same_claims=True,drift_refused=True,fixture_iam_and_install=True)
