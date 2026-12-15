"""Retire an installed deployment, not the current editable draft. No destructive retries."""
import json,secrets,time
from store import Problem,canon,need
from tenant_delivery import WslTarget

CHECKS=('agent_stopped','device_revoked','employee_departed','history_preserved','workspace_removed','install_removed')
EMPTY={k:False for k in CHECKS}

class DepartureControl:
    def __init__(self,delivery,*,docker_status_reader=None):
        self.d=delivery;self.s=delivery.store;self.docker_status_reader=docker_status_reader

    def _context(self,db,actor,org,emp,write=False):
        self.s.scope(db,actor,org,write);self.s.row(db,org,emp)
        old=db.execute('SELECT * FROM departures WHERE org=? AND employee=?',(org,emp)).fetchone()
        if old:return json.loads(old['deployment']),old
        # A newer unresolved installation may already have changed the target. Do not
        # fall back to an older known installation because its room still exists.
        row=db.execute('SELECT j.rev,j.sha,j.state,t.target,e.computer,e.room FROM profile_jobs j JOIN profile_targets t USING(org,employee) LEFT JOIN runtime_entries e ON (e.org,e.employee,e.digest)=(j.org,j.employee,j.sha) WHERE j.org=? AND j.employee=? ORDER BY j.rev DESC LIMIT 1',(org,emp)).fetchone()
        if not row or row['state']!='config_installed' or not row['computer']:return None,None
        t=json.loads(row['target']);need((t['tenant'],t['employee'])==(org,emp),409,'TARGET_MISMATCH');return dict(t,revision=row['rev'],digest=row['sha'],computer=row['computer'],room=row['room']),None

    @staticmethod
    def _public(p,old):
        return dict(deployment=p,state=old['state'] if old else ('eligible' if p else 'unavailable'),checks=json.loads(old['checks']) if old else dict(EMPTY))

    def preview(self,actor,org,emp):
        with self.s.tx() as db:
            p,old=self._context(db,actor,org,emp)
            result=self._public(p,old)
            # Classify the installed seat, not the editable draft or a now-fenced runtime.
            if db.execute('SELECT 1 FROM docker_seats WHERE org=? AND employee=?',(org,emp)).fetchone():
                result['mode']='docker'
                if old and old['state']=='pending_reconcile' and self.s.scope(db,actor,org)['role']=='admin':
                    ref=db.execute('SELECT request_id FROM docker_departure_requests WHERE org=? AND employee=?',(org,emp)).fetchone()
                    if ref and ref['request_id']==old['request_id']:result['request_id']=old['request_id']
            return result

    def docker_snapshot(self,actor,org,emp):
        """Operator-only preflight; does not create a departure intent or sign a ticket."""
        from docker_departure_snapshot import inspect
        return inspect(self.s.path,actor,org,emp)

    def reconcile_docker(self,actor,org,emp,snapshot):
        from docker_departure_command import call
        return call(self,actor,org,emp,snapshot,inspect=True)

    def reconcile_original(self,actor,org,emp,request_id):
        """Resolve only the immutable stored request, never rediscover a worker or grant."""
        from docker_departure_snapshot import hexstr
        from docker_departure_command import CHANGED
        with self.s.tx() as db:
            self.s.scope(db,actor,org,True);self.s.row(db,org,emp)
            need(hexstr(request_id,32),400,'INVALID_BODY')
            saved=db.execute('SELECT r.snapshot FROM docker_departure_requests r JOIN departures d USING(org,employee,request_id,actor) WHERE r.org=? AND r.employee=? AND r.request_id=?',(org,emp,request_id)).fetchone()
            need(saved,409,CHANGED);snapshot=json.loads(saved['snapshot'])
        self.reconcile_docker(actor,org,emp,snapshot)
        # Fresh projection retains the original-reference action only while still pending.
        return self.preview(actor,org,emp)

    def retire(self,actor,org,emp,payload):
        if type(payload) is dict and 'snapshot' in payload:
            need(set(payload)=={'confirm','snapshot'} and payload['confirm'] is True,400,'CONFIRM_REQUIRED')
            from docker_departure_command import call
            return call(self,actor,org,emp,payload['snapshot'],inspect=False)
        need(type(payload) is dict and set(payload)=={'confirm','deployment'} and payload['confirm'] is True,400,'CONFIRM_REQUIRED')
        return self._call(actor,org,emp,payload['deployment'],False)

    def reconcile(self,actor,org,emp,proof):return self._call(actor,org,emp,proof,True)

    def _call(self,actor,org,emp,proof,inspect):
        with self.s.tx(True) as db:
            p,old=self._context(db,actor,org,emp,True);need(not db.execute('SELECT 1 FROM docker_seats WHERE org=? AND employee=?',(org,emp)).fetchone(),409,'DOCKER_DEPARTURE_UNSUPPORTED');need(p is not None and type(proof) is dict and canon(proof)==canon(p),409,'DEPLOYMENT_CHANGED')
            if old and (not inspect or old['state']=='departed'):return self._public(p,old)
            need(not inspect or old,409,'DEPARTURE_NOT_STARTED');rid=old['request_id'] if old else secrets.token_hex(16)
            row=db.execute('SELECT target,username,public FROM profile_targets WHERE org=? AND employee=?',(org,emp)).fetchone();t=json.loads(row['target']);need(all(t[k]==p[k] for k in t),409,'TARGET_MISMATCH');peer=self.d.resolve_peer(db,t,p['digest'],row['username']);need(peer.user==row['username'],409,'TARGET_MISMATCH')
            ticket=dict(format='de-retire-status/1' if inspect else 'de-retire/1',target=t,revision=p['revision'],digest=p['digest'],computer=p['computer'],room=p['room'],request_id=rid,expires=int(time.time())+60)
            sig=self.d._sign(org,'sign',canon(ticket).encode());need(sig['public']==row['public'],409,'SIGNER_CHANGED')
            if not old:db.execute('INSERT INTO departures VALUES(?,?,?,?,?,?,?)',(org,emp,canon(p),rid,actor,'pending_reconcile',canon(EMPTY)))
        try:
            ack=peer.call('retire_status' if inspect else 'retire',t,p['revision'],p['digest'],ticket=ticket,signature=sig['signature']);need(type(ack) is dict,409,'DEPARTURE_RECEIPT');checks=ack.get('checks')
            need(set(ack)=={'state','digest','request_id','checks'} and ack['digest']==p['digest'] and ack['request_id']==rid and type(checks) is dict and set(checks)==set(CHECKS) and all(type(v) is bool for v in checks.values()),409,'DEPARTURE_RECEIPT')
            terminal=ack['state']=='departed';need(ack['state'] in ('departed','pending_reconcile') and terminal==all(checks.values()),409,'DEPARTURE_RECEIPT')
            need((checks['agent_stopped'] or not any(checks.values())) and
                 (not checks['workspace_removed'] or all(checks[k] for k in ('device_revoked','employee_departed','history_preserved'))) and
                 (not checks['install_removed'] or checks['workspace_removed']),409,'DEPARTURE_RECEIPT')
        except Problem:
            # Delivery or readback may have been lost. Keep the fence and original request.
            return self.preview(actor,org,emp)
        with self.s.tx(True) as db:
            _,latest=self._context(db,actor,org,emp,True)
            need(latest and latest['request_id']==rid,409,'DEPLOYMENT_CHANGED')
            previous=json.loads(latest['checks'])
            # A delayed status reply may predate another completed read. Use only
            # a single advancing snapshot, never combine unrelated partial proofs.
            if latest['state']!='departed' and all(not previous[k] or checks[k] for k in CHECKS):
                db.execute('UPDATE departures SET state=?,checks=? WHERE org=? AND employee=? AND request_id=?',
                           (ack['state'],canon(checks),org,emp,rid))
            return self._public(*self._context(db,actor,org,emp))
