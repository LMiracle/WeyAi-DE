"""Persistent release gate. Trusted bootstrap owns enrollment and staging; request methods take a verified principal, never a client-supplied org or role."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib,json,re,sqlite3
from pathlib import Path

class Refused(ValueError): pass
def need(ok,code):
    if not ok: raise Refused(code)
def canon(x): return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def key(x): return hashlib.sha256(canon(x).encode()).hexdigest()
@dataclass(frozen=True)
class Principal:
    org:str
    actor:str
    role:str

class Ledger:
    def __init__(self,path):
        self.path=Path(path)
        with self.tx() as db:
            db.execute('CREATE TABLE IF NOT EXISTS hosts(org TEXT,employee TEXT,target TEXT NOT NULL,binding TEXT NOT NULL,PRIMARY KEY(org,employee))')
            db.execute('CREATE TABLE IF NOT EXISTS heads(org TEXT,employee TEXT,digest TEXT NOT NULL,body TEXT NOT NULL,approver TEXT,phase TEXT,facts TEXT,PRIMARY KEY(org,employee))')
            db.execute('CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY,at TEXT DEFAULT CURRENT_TIMESTAMP,org TEXT NOT NULL,employee TEXT NOT NULL,digest TEXT NOT NULL,actor TEXT NOT NULL,event TEXT NOT NULL)')
    @contextmanager
    def tx(self,write=True):
        db=sqlite3.connect(self.path,timeout=8,isolation_level=None);db.row_factory=sqlite3.Row
        try:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN');yield db;db.commit()
        except Exception:
            db.rollback();raise
        finally:db.close()
    def enroll(self,target,binding):
        need(set(target)==set('tenant employee host instance im'.split()) and all(type(v) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}',v) for v in target.values()),'TARGET')
        need(type(binding) is str and re.fullmatch('(?:docker-local|ssh-ed25519|seat-local):[a-f0-9]{64}',binding),'HOST_BINDING')
        args=(target['tenant'],target['employee']);val=(canon(target),binding)
        with self.tx() as db:
            prior=db.execute('SELECT target,binding FROM hosts WHERE org=? AND employee=?',args).fetchone()
            if prior:need(tuple(prior)==val,'ENROLLMENT_CONFLICT')
            else:db.execute('INSERT INTO hosts VALUES(?,?,?,?)',args+val)
    @staticmethod
    def log(db,scope,digest,actor,event):
        db.execute('INSERT INTO journal(org,employee,digest,actor,event) VALUES(?,?,?,?,?)',(*scope,digest,actor,event))
    def stage(self,body):
        # Called only by the verified artifact catalog, not by HTTP.
        t=body['target'];scope=(t['tenant'],t['employee']);digest=key(body)
        with self.tx() as db:
            h=db.execute('SELECT target,binding FROM hosts WHERE org=? AND employee=?',scope).fetchone();need(h and tuple(h)==(canon(t),body['binding']),'HOST_BINDING')
            old=db.execute('SELECT digest,phase FROM heads WHERE org=? AND employee=?',scope).fetchone()
            if old and old['digest']==digest:return digest
            need(not old or not old['phase'],'DEPLOYMENT_EXISTS');db.execute('INSERT INTO heads VALUES(?,?,?,?,NULL,NULL,NULL) ON CONFLICT(org,employee) DO UPDATE SET digest=excluded.digest,body=excluded.body,approver=NULL',(*scope,digest,canon(body)));self.log(db,scope,digest,'catalog','staged');return digest
    @staticmethod
    def _row(db,p,e,role=None,seen=None):
        need(isinstance(p,Principal) and p.role in ('viewer','publisher','deployer'),'UNAUTHENTICATED');row=db.execute('SELECT * FROM heads WHERE org=? AND employee=?',(p.org,e)).fetchone();need(row is not None,'NOT_FOUND');need(not role or role==p.role,'FORBIDDEN');need(seen is None or row['digest']==seen,'STALE');return row
    def view(self,p,e):
        with self.tx(False) as db:
            r=self._row(db,p,e);return dict(digest=r['digest'],release=json.loads(r['body']),approved_by=r['approver'],deployment=r['phase'],last_receipt=json.loads(r['facts']) if r['facts'] else None)
    def approve(self,p,e,seen):
        need(isinstance(seen,str),'STALE')
        with self.tx() as db:
            r=self._row(db,p,e,'publisher',seen)
            if not r['approver']:
                db.execute('UPDATE heads SET approver=? WHERE org=? AND employee=?',(p.actor,p.org,e));self.log(db,(p.org,e),seen,p.actor,'approved')
    def reserve(self,p,e,seen):
        need(isinstance(seen,str),'STALE')
        with self.tx() as db:
            r=self._row(db,p,e,'deployer',seen);need(r['approver'],'NOT_APPROVED')
            if r['phase']:return 'inspect'
            db.execute("UPDATE heads SET phase='pending_reconcile' WHERE org=? AND employee=?",(p.org,e));self.log(db,(p.org,e),seen,p.actor,'dispatch_reserved');return 'send'
    def record(self,p,e,seen,facts):
        need(isinstance(seen,str),'STALE')
        with self.tx() as db:
            r=self._row(db,p,e,'deployer',seen);need(r['approver'] and r['phase'],'NOT_DISPATCHED');b=json.loads(r['body']);expected={k:b[k] for k in ('binding','target','runtime_sha256','employee_sha256','runtime_manifest','employee_manifest','runtime_files','employee_files','cli_version','config_approval','route')};expected.update(release=seen,im_online=None)
            need(type(facts) is dict and canon(facts)==canon(expected),'TARGET_RECEIPT')
            if r['phase']!='installed_verified':
                db.execute("UPDATE heads SET phase='installed_verified',facts=? WHERE org=? AND employee=?",(canon(facts),p.org,e));self.log(db,(p.org,e),seen,p.actor,'installed_verified')
