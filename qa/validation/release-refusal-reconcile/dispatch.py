from contextlib import contextmanager,closing
from pathlib import Path
from hashlib import sha256
from threading import Thread
import json,os,secrets,socket,sqlite3,subprocess as sp,sys
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'));from control import Control,local_api
from ledger import Ledger,Principal,key

def exercise(root,target_adapter,source,origin,room,registration,expected,emit):
    pin=key(registration);decision=registration['decision'];lane=root/'lane';emp=origin['employee'];org=origin['tenant'];tokens={k:secrets.token_hex(32) for k in ('V','P','D')};res={tokens[k]:Principal(org,actor,role) for k,actor,role in [('V','reviewer','viewer'),('P','scope-publisher','publisher'),('D','scope-deployer','deployer')]};commands=[];db=root/'install-ledger.sqlite'
    from threading import Event
    import local_trial_host as protocol
    arrived,release=Event(),Event();seen=[];proxy_errors=[]
    @contextmanager
    def observer(label):
        client,incoming=socket.socketpair();forward,server=socket.socketpair();proc=sp.Popen(['/usr/bin/python3','-IB',str(ROOT/'de-server/release/local_trial_host.py'),str(server.fileno()),str(root),pin,str(os.geteuid())],pass_fds=[server.fileno()],stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'});server.close()
        def relay():
            try:
                with incoming,forward:
                    while True:
                        try:q=protocol.frame(incoming)
                        except EOFError:break
                        mark=dict(channel=label,pid=proc.pid,action=q['action'],format=q['format'],registration=q['registration'],decision=q['decision']);seen.append(mark)
                        if q['action']=='candidate':
                            mark['approved_scope']=q.get('scope_sha256');arrived.set();assert release.wait(65),'MUTATION_BARRIER_TIMEOUT'
                        protocol.send(forward,q);answer=protocol.frame(forward)
                        if q['action']=='lookup-refusal':mark.update(query=q.copy(),reply=answer)
                        if q['action']=='candidate':
                            assert label=='initial' and answer['ok'] is True and answer['value']['started'] is False;mark.update(dropped=True,reply=answer);break
                        protocol.send(incoming,answer)
            except Exception as ex:proxy_errors.append(type(ex).__name__)
        th=Thread(target=relay,daemon=True);th.start()
        try:yield client
        finally:
            if label=='initial':release.set()
            client.close();th.join(12)
            try:rc=proc.wait(timeout=12)
            except sp.TimeoutExpired:proc.kill();proc.wait();raise
            assert rc==0 and not th.is_alive() and not proxy_errors,'OBSERVER_EXIT'
    def compose(sock,recover=False):
        c=Control(Ledger(db),source,target_adapter);mount=c.configure_refusal_recovery if recover else c.configure_verified_seat_trial;mount(lane,sock,pin,decision);return c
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
    fixed=controls();before=snapshots();answers=[];errors=[]
    with observer('initial') as sock:
        c=compose(sock);original=c.offline_trial.body['retained_scope_sha256'];assert original==c.offline_trial.adapter.read_scope_pin()
        with server(c) as port:
            tag=cli(port,'V')['digest'];assert cli(port,'P','--approve',tag)['phase']=='approved';approved=state();assert not approved['slot_state'] and not approved['host_claims'];
            def deploy():
                try:answers.append(cli(port,'D','--run',tag))
                except BaseException as e:errors.append(type(e).__name__)
            thread=Thread(target=deploy,daemon=True);thread.start()
            try:
                assert arrived.wait(35),'CANDIDATE_FRAME_NOT_OBSERVED';barrier=state()
                with closing(sqlite3.connect((lane/'program-trial.sqlite').as_uri()+'?mode=ro',uri=True)) as sql:stage=sql.execute('SELECT phase,selected FROM trial').fetchone()
                assert seen[-1]['format']=='de-local-scoped-launch/1' and seen[-1]['approved_scope']==original and seen[-1]['decision']==decision and seen[-1]['registration']==pin;assert barrier['phase']=='pending_reconcile' and barrier['journal'][-1]==('scope-deployer','offline_trial_reserved') and barrier['slot_state'] and not barrier['host_claims'] and stage==('testing_candidate','candidate');emit('barrier',dict(state=barrier,selector=stage))
                with observer('missing') as peer:
                    other=compose(peer,True)
                    with server(other) as p:assert cli(p,'D','--reconcile',tag)=={'error':'REFUSAL_UNCONFIRMED'}
                assert state()==barrier and not (root/'observations.sqlite').exists();emit('missing',dict(state=state(),host_exists=False));old=before[1]['due'];new='2027-01-13';change(old,new);after=snapshots();assert after[0]==before[0] and after[1]==before[1]|dict(due=new) and controls()==fixed
            finally:release.set();thread.join(100)
            assert not thread.is_alive() and not errors;lost=state();emit('lost',dict(received=answers,state=lost,wire=seen));assert len(answers)==1 and answers[0].get('error') in ('LOCAL_OBSERVER_UNCONFIRMED','TRIAL_UNCONFIRMED') and lost['phase']=='pending_reconcile' and lost['last_receipt'] is None and lost['deployer']=='scope-deployer'
    def host_state():
        with closing(sqlite3.connect((root/'observations.sqlite').as_uri()+'?mode=ro',uri=True)) as sql:
            claims=sql.execute('SELECT role FROM claims').fetchall();rows=sql.execute('SELECT role,decision,pin,proof FROM scope_refusals').fetchall()
        assert len(rows)==1 and rows[0][:3]==('candidate',decision,pin) and not claims;return json.loads(rows[0][3])
    def slot():
        with closing(sqlite3.connect((lane/'program-trial.sqlite').as_uri()+'?mode=ro',uri=True)) as sql:return sql.execute('SELECT phase,selected,observations FROM trial').fetchone()
    proof=host_state();lost_slot=slot();assert lost_slot==('unknown','candidate','[]') and proof['approved_scope']==original and proof['observed_scope']!=original;before_host=sha256((root/'observations.sqlite').read_bytes()).hexdigest();emit('target_durable',dict(proof=proof,claims=0,slot=lost_slot,db_sha256=before_host))
    with observer('cold') as sock:
        c=compose(sock,True);assert c.offline_trial.digest==tag and c.offline_trial.body['retained_scope_sha256']==original
        with server(c) as port:
            assert cli(port,'V')['phase']=='pending_reconcile';assert cli(port,'D','--run',tag)=={'error':'RECOVERY_ONLY'};assert cli(port,'V','--reconcile',tag)=={'error':'FORBIDDEN'};answer=cli(port,'D','--reconcile',tag);assert answer['phase']=='target_scope_changed' and answer['last_receipt']==proof and not answer['activation_allowed'];assert cli(port,'D','--reconcile',tag)==answer
    final=state();end_host=sha256((root/'observations.sqlite').read_bytes()).hexdigest();assert end_host==before_host and host_state()==proof and slot()==lost_slot and snapshots()==after and controls()==fixed;assert final['journal']==lost['journal']+[('scope-deployer','offline_refusal_reconciled')] and final['baseline']==(registration['base'],'installed_verified');assert [x['channel'] for x in seen if x['action']=='lookup-refusal']==['missing','cold'] and all(x['action']!='previous' for x in seen) and len([x for x in seen if x['action']=='candidate'])==1 and all(x['action'] in ('describe','lookup-refusal') for x in seen if x['channel']!='initial')
    return dict(approved=original,proof=proof,missing=barrier['phase'],lost=lost,final=final,wire=seen,commands=commands,host_db_before=before_host,host_db_after=end_host,slot_after=lost_slot,due_still_changed=snapshots()[1]['due']==new,release_reservations=1,host_launch_claims=0)
