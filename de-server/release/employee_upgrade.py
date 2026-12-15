"""One registered, single-employee service-package upgrade. This ledger never installs from request data."""
import json,re
from ledger import Principal,Refused,canon,key,need
FIELDS=('target','binding','workspace','computer','profile','storage','anchor')
TABLE="""CREATE TABLE IF NOT EXISTS employee_upgrades(org TEXT,employee TEXT,decision TEXT,digest TEXT UNIQUE NOT NULL,body TEXT NOT NULL,phase TEXT NOT NULL,publisher TEXT,deployer TEXT,receipt TEXT,PRIMARY KEY(org,employee,decision))"""
def ident(v):return type(v) is str and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}',v)
def sha(v):return type(v) is str and re.fullmatch('[a-f0-9]{64}',v)
def pid(v):return type(v) is str and re.fullmatch('[1-9][0-9]{0,9}:[0-9]{1,22}',v)
def valid(body):
    need(type(body) is dict and set(body)==set(FIELDS)|{'format','decision','old_process','old','candidate'} and body['format']=='de-employee-package-upgrade/1','UPGRADE_REGISTRATION');t=body['target'];need(type(t) is dict and set(t)==set('tenant employee instance im host'.split()) and all(ident(v) for v in t.values()),'UPGRADE_REGISTRATION');need(all(ident(body[k]) for k in ('workspace','computer','decision')) and all(sha(body[k]) for k in ('profile','storage','anchor')) and pid(body['old_process']),'UPGRADE_REGISTRATION');need(type(body['binding']) is str and re.fullmatch('(?:ssh-ed25519|docker-local|seat-local):[a-f0-9]{64}',body['binding']),'HOST_BINDING')
    for p in (body['old'],body['candidate']):need(type(p) is dict and set(p)=={'version','sha256','worker'} and type(p['version']) is str and re.fullmatch('[0-9][0-9a-zA-Z.~+-]{0,63}',p['version']) and sha(p['sha256']) and sha(p['worker']),'UPGRADE_REGISTRATION')
    need(all(body['old'][k]!=body['candidate'][k] for k in body['old']),'UPGRADE_REGISTRATION')

class Upgrade:
    def __init__(self,ledger,body,seat):
        self.db=ledger;self.b=json.loads(canon(body));valid(self.b);t=self.b['target'];self.scope=(t['tenant'],t['employee']);self.d=key(self.b);self.seat=seat
        with ledger.tx() as c:
            c.execute(TABLE);self.binding(c);old=c.execute('SELECT digest FROM employee_upgrades WHERE org=? AND employee=? AND decision=?',(*self.scope,self.b['decision'])).fetchone()
            if old:need(old[0]==self.d,'UPGRADE_REBIND')
            else:
                need(not c.execute("SELECT 1 FROM employee_upgrades WHERE org=? AND employee=? AND phase!='verified'",self.scope).fetchone(),'UNRESOLVED_UPGRADE');c.execute('INSERT INTO employee_upgrades VALUES(?,?,?,?,?,?,NULL,NULL,NULL)',(*self.scope,self.b['decision'],self.d,canon(self.b),'preview'));self.audit(c,'catalog','preview')
    def binding(self,c):
        item=c.execute('SELECT target,binding FROM hosts WHERE org=? AND employee=?',self.scope).fetchone();need(item and tuple(item)==(canon(self.b['target']),self.b['binding']),'HOST_BINDING')
    def row(self,c):
        self.binding(c);r=c.execute('SELECT * FROM employee_upgrades WHERE digest=?',(self.d,)).fetchone();need(r and r['body']==canon(self.b),'UPGRADE_REBIND');return r
    def audit(self,c,actor,phase):self.db.log(c,self.scope,self.d,actor,'employee_upgrade_'+phase)
    def view(self,r):return dict(format=self.b['format'],digest=self.d,target=self.b['target'],previous=self.b['old'],candidate=self.b['candidate'],decision=self.b['decision'],phase=r['phase'],publisher=r['publisher'],deployer=r['deployer'],receipt=json.loads(r['receipt']) if r['receipt'] else None)
    def observe(self,stage):
        v=self.seat.inspect();need(type(v) is dict and set(v)==set(FIELDS)|{'package','process','online','readable'} and all(v[k]==self.b[k] for k in FIELDS),'UPGRADE_UNCONFIRMED');old=stage in ('old','stopped');on=stage in ('old','new');need(v['package']==self.b['old' if old else 'candidate'] and v['online'] is on and type(v['readable']) is bool,'UPGRADE_UNCONFIRMED');need((stage=='old' and v['process']==self.b['old_process']) or (not on and v['process'] is None) or (stage=='new' and pid(v['process']) and v['process']!=self.b['old_process'] and v['readable'] is True),'UPGRADE_UNCONFIRMED');return v
    def advance(self,p,was,to):
        with self.db.tx() as c:
            r=self.row(c);need(r['phase']==was and r['deployer']==p.actor,'UPGRADE_UNCONFIRMED');c.execute('UPDATE employee_upgrades SET phase=? WHERE digest=?',(to,self.d));self.audit(c,p.actor,to)
    def finish(self,p):
        v=self.observe('new');receipt=dict(decision=self.b['decision'],target=self.b['target'],package=v['package'],process=v['process'],storage=v['storage'],anchor=v['anchor'],readable=True,online_at_check=True)
        with self.db.tx() as c:
            r=self.row(c);need(r['deployer']==p.actor,'FORBIDDEN')
            if r['phase']=='verified':need(r['receipt']==canon(receipt),'UPGRADE_UNCONFIRMED')
            else:
                need(r['phase']=='start_reserved','UPGRADE_UNCONFIRMED');c.execute("UPDATE employee_upgrades SET phase='verified',receipt=? WHERE digest=?",(canon(receipt),self.d));self.audit(c,p.actor,'verified')
            return self.view(self.row(c))
    def action(self,p,e,op,d):
        need(isinstance(p,Principal) and p.role in ('viewer','publisher','deployer'),'UNAUTHENTICATED');need((p.org,e)==self.scope and op in ('review','approve','deploy','reconcile'),'NOT_FOUND')
        with self.db.tx(op!='review') as c:
            r=self.row(c)
            if op=='review':return self.view(r)
            need(p.role==('publisher' if op=='approve' else 'deployer'),'FORBIDDEN');need(d==self.d,'STALE')
            if op=='approve':
                if r['phase']=='preview':c.execute("UPDATE employee_upgrades SET phase='approved',publisher=? WHERE digest=?",(p.actor,d));self.audit(c,p.actor,'approved')
                else:need(r['publisher']==p.actor,'FORBIDDEN')
                return self.view(self.row(c))
            need(r['publisher'],'NOT_APPROVED');need(r['publisher']!=p.actor,'SEPARATE_ROLES');send=r['phase']=='approved' and op=='deploy'
            if send:c.execute("UPDATE employee_upgrades SET phase='stop_reserved',deployer=? WHERE digest=?",(p.actor,d));self.audit(c,p.actor,'stop_reserved')
            else:
                need(r['deployer'] is not None,'NOT_DISPATCHED');need(r['deployer']==p.actor,'FORBIDDEN')
                if r['phase']=='verified':return self.view(r)
                need(r['phase']=='start_reserved','UPGRADE_UNCONFIRMED')
        try:
            if send:
                self.observe('old');self.seat.stop_old();self.observe('stopped');self.advance(p,'stop_reserved','install_reserved');self.seat.install_pinned();self.observe('installed');self.advance(p,'install_reserved','start_reserved');self.seat.start_candidate()
            return self.finish(p)
        except Exception:raise Refused('UPGRADE_UNCONFIRMED') from None
