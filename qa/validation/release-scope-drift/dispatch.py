from contextlib import contextmanager,closing
from pathlib import Path
from hashlib import sha256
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
    business=root/'business/business.sqlite';columns='recordId,ticket,attempt,binding,messageId,due,action,status';names=columns.split(',');ids=[x['row'] for x in expected]
    def state():
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
            trial=c.execute('SELECT digest,body,phase,approver,deployer,last_proof FROM offline_trials WHERE decision=?',(decision,)).fetchone();journal=c.execute('SELECT actor,event FROM journal WHERE digest=? ORDER BY id',(trial[0],)).fetchall();head=c.execute('SELECT digest,phase FROM heads WHERE org=? AND employee=?',(org,emp)).fetchone()
        return dict(digest=trial[0],body_digest=key(json.loads(trial[1])),phase=trial[2],approver=trial[3],deployer=trial[4],last_receipt=trial[5],journal=journal,baseline=head,host_claims=(root/'observations.sqlite').exists(),slot_state=(lane/'program-trial.sqlite').exists())
    def controls():
        return {n:sha256((root/n).read_bytes()).hexdigest() for n in ('registration.json','retained.json','authority/anchor.sqlite','seat/anchor.sqlite')}
    def snapshots():
        with closing(sqlite3.connect(business.as_uri()+'?mode=ro',uri=True)) as c:
            rows=[dict(zip(names,row)) for row in c.execute('SELECT '+columns+' FROM followups ORDER BY rowid')]
        assert [r['recordId'] for r in rows]==ids and [r['messageId'] for r in rows]==[x['message'] for x in expected];return rows
    # Private, synthetic, stopped DB; change a single approved field without changing either row ID.
    def change(old,new):
        assert business.resolve()==business and business.stat().st_uid==0 and business.stat().st_nlink==1 and business.parent==root/'business';business.chmod(0o600)
        try:
            with closing(sqlite3.connect(business.as_uri()+'?mode=rw',uri=True)) as c,c:
                cur=c.execute('UPDATE followups SET due=? WHERE recordId=? AND due=?',(new,ids[1],old));assert cur.rowcount==1
        finally:business.chmod(0o444)
    fixed=controls();before=snapshots()
    with observer() as sock:
        ctrl=compose(sock);original=ctrl.offline_trial.body['retained_scope_sha256'];assert ctrl.offline_trial.adapter.read_scope_pin()==original
        with server(ctrl) as port:
            tag=cli(port,'V')['digest'];assert cli(port,'P','--approve',tag)['phase']=='approved';approved=state();assert not approved['host_claims'] and not approved['slot_state'];old=before[1]['due'];new='2027-01-11';assert old!=new;change(old,new);after=snapshots();assert after[0]==before[0] and after[1]==before[1]|dict(due=new) and controls()==fixed;changed=ctrl.offline_trial.adapter.read_scope_pin();assert changed!=original
            reason=cli(port,'D','--run',tag);assert reason=={'error':'RETAINED_SCOPE_CHANGED'},reason;stale=state();assert stale['phase']=='scope_changed' and stale['deployer'] is None and stale['last_receipt'] is None and not stale['host_claims'] and not stale['slot_state'] and cli(port,'V')['phase']=='scope_changed';emit('observed_drift',dict(original_scope=original,changed_scope=changed,changed_field='due',rows_before=before,rows_after=after,approved=approved,stale=stale,controls=fixed))
    with observer() as sock:
        from ledger import Refused
        try:compose(sock)
        except Refused as e:rebind=str(e)
        else:raise ValueError('STALE_DECISION_REBOUND')
        assert rebind=='TRIAL_REBIND';change(new,old);assert snapshots()==before and controls()==fixed;c=compose(sock);assert c.offline_trial.digest==tag and c.offline_trial.body['retained_scope_sha256']==original
        with server(c) as port:
            assert cli(port,'P','--approve',tag)=={'error':'NEW_DECISION_REQUIRED'};assert cli(port,'D','--run',tag)=={'error':'NEW_DECISION_REQUIRED'}
        final=state();assert stale==final and final['journal']==[('catalog','offline_staged'),('scope-publisher','offline_approved'),('scope-deployer','offline_scope_changed')] and final['baseline']==(registration['base'],'installed_verified');return dict(original_scope=original,changed_scope=changed,restored_scope=c.offline_trial.body['retained_scope_sha256'],registration=pin,rebind_after_change=rebind,commands=commands,final=final,complete_content_restored=True)
