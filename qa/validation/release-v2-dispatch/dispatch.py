from contextlib import contextmanager,closing
from pathlib import Path
from threading import Thread
import json,os,secrets,socket,sqlite3,subprocess as sp,sys
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'));from control import Control,local_api
from ledger import Ledger,Principal,key

def exercise(root,target_adapter,source,origin,room,registration,expected,emit):
    pin=key(registration);decision=registration['decision'];lane=root/'lane';emp=origin['employee'];org=origin['tenant'];tokens={k:secrets.token_hex(32) for k in ('V','P','D')};res={tokens[k]:Principal(org,actor,role) for k,actor,role in [('V','reviewer','viewer'),('P','scope-publisher','publisher'),('D','scope-deployer','deployer')]};commands=[];db=root/'install-ledger.sqlite'
    @contextmanager
    def observer():
        client,server=socket.socketpair();proc=sp.Popen(['/usr/bin/python3','-IB',str(ROOT/'de-server/release/local_trial_host.py'),str(server.fileno()),str(root),pin,str(os.geteuid())],pass_fds=[server.fileno()],stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'});server.close()
        try:yield client
        finally:
            client.close()
            try:rc=proc.wait(timeout=10)
            except sp.TimeoutExpired:proc.kill();proc.wait();raise
            assert rc==0,'OBSERVER_EXIT'
    def compose(sock):
        c=Control(Ledger(db),source,target_adapter);c.configure_verified_seat_trial(lane,sock,pin,decision);return c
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
        ctrl=compose(sock);seal=ctrl.offline_trial.adapter.read_scope_pin();assert seal==ctrl.offline_trial.body['retained_scope_sha256']
        with server(ctrl) as port:
            view=cli(port,'V');tag=view['digest'];assert view['phase']=='preview' and key(ctrl.offline_trial.body)==tag and tag!=registration['base'];ap=cli(port,'P','--approve',tag);assert ap.get('phase')=='approved' and not (root/'observations.sqlite').exists(),'APPROVAL';out=cli(port,'D','--run',tag);emit('dispatch',out)
            if out.get('phase')!='verified_offline_rollback':
                emit('fault',dict(claims=target_rows() if (root/'observations.sqlite').exists() else [],status=out));raise ValueError('DISPATCH_UNCONFIRMED')
            claims=target_rows();assert [x[0] for x in claims]==['candidate','previous'] and claims[1][1]['observed_items']==expected
    with observer() as sock:
        c=compose(sock);assert c.offline_trial.digest==tag and c.offline_trial.body['retained_scope_sha256']==seal
        with server(c) as port:again=cli(port,'D','--run',tag);assert again==out and target_rows()==claims
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
        rec=c.execute('SELECT digest,body,phase,approver,deployer,last_proof FROM offline_trials WHERE digest=?',(tag,)).fetchone();base=c.execute('SELECT digest,phase FROM heads WHERE org=? AND employee=?',(org,emp)).fetchone();journal=c.execute('SELECT actor,event FROM journal WHERE digest=? ORDER BY id',(tag,)).fetchall();body=json.loads(rec[1]);assert key(body)==tag and body['observer_pin']==pin and body['retained_scope_sha256']==seal and rec[2:5]==('verified_offline_rollback','scope-publisher','scope-deployer') and json.loads(rec[5])==out['last_receipt'] and base==(registration['base'],'installed_verified') and len(journal)==4 and journal[2]==('scope-deployer','offline_trial_reserved')
    return dict(pin=pin,scope_sha256=seal,trial_digest=tag,approved_body=body,claims=dict(claims),receipt=out,cli=commands,journal=journal,base_state=base,cold_same_claims=True)
