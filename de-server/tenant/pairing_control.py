"""DE-Server opt-in policy and single-dispatch journal for targeted employee pairing.
Only public identifiers cross this boundary. Native credentials stay at the target.
"""
import json
import secrets
import time
from store import Problem, canon, ident, need
from tenant_delivery import WslTarget


class Pairing:
    def __init__(self,delivery):self.d=delivery;self.s=delivery.store

    def _context(self,db,actor,org,emp,pin):
        cfg=self.d._candidate(db,actor,org,emp,pin)
        p=cfg['profile'];need(not any(p[k] for k in ('groups','skills','plugins')),409,'TEXT_ONLY_PROFILE_REQUIRED')
        reg=db.execute('SELECT t.target,t.username,t.public,j.state FROM profile_targets t JOIN profile_jobs j USING(org,employee) WHERE t.org=? AND t.employee=? AND j.sha=? AND j.rev=?',(org,emp,pin,cfg['revision'])).fetchone()
        need(reg and reg['state']=='authorized',409,'TARGET_AUTH_REQUIRED')
        target=json.loads(reg['target']);need((target['tenant'],target['workspace'],target['employee'],target['host'])==(org,cfg['workspace'],emp,p['host']),409,'TARGET_MISMATCH')
        return reg,target,cfg['revision'],p['owner']

    def allow(self,actor,org,emp,pin,url):
        from runtime_gate import member_origin
        with self.s.tx(True) as db:
            reg,target,rev,owner=self._context(db,actor,org,emp,pin);url=member_origin(url)
            if reg['username'].startswith('docker:'):need(self.d.docker.targeted(db,org,emp,pin),409,'DOCKER_PREPAIRED_REQUIRED')
            key=(org,emp);need(not db.execute('SELECT 1 FROM runtime_entries WHERE org=? AND employee=?',key).fetchone(),409,'PAIR_EXISTING_BINDING')
            previous=db.execute('SELECT digest,revision,target,owner,origin,state FROM pair_intents WHERE org=? AND employee=?',key).fetchone()
            values=(pin,rev,canon(target),owner,url)
            if previous:
                # An unconsumed policy can be replaced only by authorizing a later frozen revision.
                if tuple(previous) == (*values,'allowed'):return
                need(previous['state']=='allowed' and rev>previous['revision'],409,'PAIR_POLICY_CHANGED')
                db.execute("DELETE FROM pair_intents WHERE org=? AND employee=? AND state='allowed'",key)
            db.execute("INSERT INTO pair_intents(org,employee,digest,revision,target,owner,origin,state) VALUES(?,?,?,?,?,?,?,'allowed')",(*key,*values))

    def state(self,db,org,emp,pin):
        r=db.execute('SELECT state FROM pair_intents WHERE org=? AND employee=? AND digest=?',(org,emp,pin)).fetchone()
        return r['state'] if r else None

    def run(self,actor,org,emp,pin,*,inspect=False):
        key=(org,emp,pin)
        with self.s.tx(True) as db:
            reg,target,rev,owner=self._context(db,actor,org,emp,pin)
            row=db.execute('SELECT * FROM pair_intents WHERE org=? AND employee=? AND digest=?',key).fetchone()
            need(row and (row['target'],row['revision'],row['owner'])==(canon(target),rev,owner),409,'PAIR_APPROVAL_REQUIRED')
            if row['state']=='verified':return {'state':'prepared','digest':pin}
            if inspect:need(row['state']=='pending',409,'PAIR_NOT_STARTED')
            else:need(row['state']=='allowed',409,'PAIR_RECONCILE_REQUIRED')
            rid=row['request_id'] if inspect else secrets.token_hex(16)
            ticket=dict(format='de-pair-status/1' if inspect else 'de-pair/1',target=target,revision=rev,digest=pin,owner=owner,request_id=rid,expires=int(time.time())+60)
            peer=self.d.resolve_peer(db,target,pin,reg['username']);need(peer.user==reg['username'],409,'TARGET_MISMATCH')
            signature=self.d._sign(org,'sign',canon(ticket).encode());need(signature['public']==reg['public'],409,'SIGNER_CHANGED')
            if not inspect:db.execute("UPDATE pair_intents SET state='pending',request_id=?,actor=? WHERE org=? AND employee=? AND digest=?",(rid,actor,*key))
        try:receipt=peer.call('pair_status' if inspect else 'pair',target,rev,pin,ticket=ticket,signature=signature['signature'])
        except Problem as exc:
            # Only pre-connect refusal is repeatable; every other outcome is unknown.
            if not inspect and exc.code=='PAIR_BROKER_NOT_READY':
                with self.s.tx(True) as db:db.execute("UPDATE pair_intents SET state='allowed',request_id=NULL,actor=NULL WHERE org=? AND employee=? AND digest=? AND request_id=? AND state='pending'",(*key,rid))
                raise
            raise Problem(409,'PAIR_RECONCILE_REQUIRED') from None
        fixed=dict(format='de-paired/1',target=target,revision=rev,digest=pin,owner=owner,request_id=rid)
        need(type(receipt) is dict and set(receipt)==set(fixed)|{'computer','room'} and all(type(receipt[k]) is type(v) and receipt[k]==v for k,v in fixed.items()),409,'PAIR_RECONCILE_REQUIRED')
        try:computer,room=ident(receipt['computer']),ident(receipt['room'])
        except Problem:raise Problem(409,'PAIR_RECONCILE_REQUIRED') from None
        with self.s.tx(True) as db:
            reg2,t2,rev2,owner2=self._context(db,actor,org,emp,pin);need((target,rev,owner,reg['public'],reg['username'])==(t2,rev2,owner2,reg2['public'],reg2['username']),409,'PAIR_POLICY_CHANGED')
            final=db.execute('SELECT * FROM pair_intents WHERE org=? AND employee=? AND digest=?',key).fetchone()
            need(final and (final['request_id'],final['target'],final['origin'])==(rid,row['target'],row['origin']) and final['state'] in ('pending','verified'),409,'PAIR_POLICY_CHANGED')
            values=(computer,room,row['origin'])
            db.execute('INSERT OR IGNORE INTO runtime_entries VALUES(?,?,?,?,?,?)',(*key,*values))
            actual=db.execute('SELECT computer,room,origin FROM runtime_entries WHERE org=? AND employee=? AND digest=?',key).fetchone();need(tuple(actual)==values,409,'RUNTIME_REBIND_REQUIRED')
            db.execute("UPDATE pair_intents SET state='verified' WHERE org=? AND employee=? AND digest=?",key)
        return {'state':'prepared','digest':pin}
