"""Persistent DE-Server tenant directory. Operator registration is local, never a browser grant."""
from contextlib import closing, contextmanager
from pathlib import Path
import hashlib, json, re, sqlite3, unicodedata

class Problem(ValueError):
    def __init__(self,status,code): super().__init__(code); self.status=status; self.code=code

def need(ok,status,code):
    if not ok: raise Problem(status,code)

def ident(v):
    need(type(v) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',v),400,'INVALID_ID'); return v

def text(v,limit,required=False):
    need(type(v) is str and len(v)<=limit and (not required or v.strip()) and all(c in '\n\t' or unicodedata.category(c)[0]!='C' for c in v),400,'INVALID_TEXT');return v

def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(raw):return hashlib.sha256(raw).hexdigest()

DDL='''
CREATE TABLE IF NOT EXISTS docker_hosts(org TEXT NOT NULL,host TEXT NOT NULL,context TEXT NOT NULL,engine_id TEXT NOT NULL,PRIMARY KEY(org,host));
CREATE TABLE IF NOT EXISTS docker_seats(org TEXT NOT NULL,employee TEXT NOT NULL,engine_id TEXT NOT NULL,relay_id TEXT NOT NULL,boot_volume TEXT NOT NULL,binding TEXT NOT NULL,PRIMARY KEY(org,employee),UNIQUE(engine_id,relay_id),UNIQUE(engine_id,boot_volume));
CREATE TABLE IF NOT EXISTS docker_pair_grants(org TEXT NOT NULL,employee TEXT NOT NULL,engine_id TEXT NOT NULL,volume TEXT NOT NULL,PRIMARY KEY(org,employee),UNIQUE(engine_id,volume),FOREIGN KEY(org,employee) REFERENCES docker_seats(org,employee));
CREATE TABLE IF NOT EXISTS docker_replacements(org TEXT NOT NULL,employee TEXT NOT NULL,digest TEXT NOT NULL,old_id TEXT NOT NULL,actor TEXT NOT NULL,state TEXT NOT NULL,new_id TEXT,PRIMARY KEY(org,employee,old_id));
CREATE TABLE IF NOT EXISTS pair_intents (
 org TEXT NOT NULL, employee TEXT NOT NULL, digest TEXT NOT NULL, revision INTEGER NOT NULL,
 target TEXT NOT NULL, owner TEXT NOT NULL, origin TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('allowed','pending','verified')),
 request_id TEXT, actor TEXT, PRIMARY KEY(org,employee));
CREATE TABLE IF NOT EXISTS departures(org TEXT NOT NULL,employee TEXT NOT NULL,deployment TEXT NOT NULL,request_id TEXT NOT NULL,actor TEXT NOT NULL,state TEXT NOT NULL,checks TEXT NOT NULL,PRIMARY KEY(org,employee));
CREATE TABLE IF NOT EXISTS docker_departure_requests(org TEXT NOT NULL,employee TEXT NOT NULL,request_id TEXT NOT NULL UNIQUE,actor TEXT NOT NULL,snapshot TEXT NOT NULL,binding TEXT NOT NULL,public_key TEXT NOT NULL,grant_id TEXT NOT NULL,PRIMARY KEY(org,employee),FOREIGN KEY(org,employee) REFERENCES departures(org,employee));
CREATE TABLE IF NOT EXISTS tenants(org TEXT PRIMARY KEY,name TEXT NOT NULL,workspace TEXT NOT NULL UNIQUE,enabled INTEGER NOT NULL CHECK(enabled IN (0,1)));
CREATE TABLE IF NOT EXISTS roles(org TEXT REFERENCES tenants(org),actor TEXT,role TEXT NOT NULL CHECK(role IN ('admin','viewer')),PRIMARY KEY(org,actor));
CREATE TABLE IF NOT EXISTS directory(org TEXT REFERENCES tenants(org),kind TEXT CHECK(kind IN ('owner','host','skill','plugin','group')),id TEXT,name TEXT NOT NULL,enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),PRIMARY KEY(org,kind,id));
CREATE TABLE IF NOT EXISTS employees(org TEXT REFERENCES tenants(org),id TEXT,rev INTEGER NOT NULL,profile TEXT NOT NULL,PRIMARY KEY(org,id));
CREATE TABLE IF NOT EXISTS candidates(org TEXT,id TEXT,rev INTEGER,sha TEXT NOT NULL,body TEXT NOT NULL,actor TEXT NOT NULL,PRIMARY KEY(org,id,rev),FOREIGN KEY(org,id) REFERENCES employees(org,id));
'''
KINDS=('owner','host','skill','plugin','group')
FIELDS={'name','owner','host','groups','skills','plugins','soul','agent','memory','rules'}

class Store:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:db.executescript(DDL)

    @contextmanager
    def tx(self,write=False):
        with closing(sqlite3.connect(self.path,timeout=5,isolation_level=None)) as db:
            db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON');db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            try:yield db;db.commit()
            except BaseException:db.rollback();raise

    def provision(self,org,name,workspace,admin):
        vals=(ident(org),text(name,80,True),ident(workspace));ident(admin)
        with self.tx(True) as db:
            try:db.execute('INSERT INTO tenants VALUES(?,?,?,1)',vals)
            except sqlite3.IntegrityError:raise Problem(409,'ORG_OR_WORKSPACE_EXISTS') from None
            db.execute('INSERT INTO roles VALUES(?,?,?)',(org,admin,'admin'))

    def grant(self,org,actor,role):
        ident(org);ident(actor);need(role in ('admin','viewer','none'),400,'INVALID_ROLE')
        with self.tx(True) as db:
            need(db.execute('SELECT 1 FROM tenants WHERE org=?',(org,)).fetchone(),404,'NOT_FOUND')
            if role=='none':db.execute('DELETE FROM roles WHERE org=? AND actor=?',(org,actor))
            else:db.execute('INSERT INTO roles VALUES(?,?,?) ON CONFLICT(org,actor) DO UPDATE SET role=excluded.role',(org,actor,role))

    def resource(self,org,kind,id,name,enabled=True):
        ident(org);ident(id);text(name,80,True);need(kind in KINDS,400,'INVALID_KIND')
        with self.tx(True) as db:
            need(db.execute('SELECT 1 FROM tenants WHERE org=?',(org,)).fetchone(),404,'NOT_FOUND')
            db.execute('INSERT INTO directory VALUES(?,?,?,?,?) ON CONFLICT(org,kind,id) DO UPDATE SET name=excluded.name,enabled=excluded.enabled',(org,kind,id,name,int(enabled)))

    @staticmethod
    def fenced(db,org,emp):return db.execute('SELECT 1 FROM departures WHERE org=? AND employee=?',(org,emp)).fetchone() is not None

    @classmethod
    def active_employee(cls,db,org,emp):
        need(not cls.fenced(db,org,emp),409,'DEPARTURE_FENCED')

    @staticmethod
    def docker_pending(db,org,emp):
        return db.execute("SELECT 1 FROM docker_replacements WHERE org=? AND employee=? AND state='pending_reconcile'",(org,emp)).fetchone() is not None

    def enable(self,org,enabled):
        with self.tx(True) as db:need(db.execute('UPDATE tenants SET enabled=? WHERE org=?',(int(enabled),ident(org))).rowcount==1,404,'NOT_FOUND')

    def orgs(self,actor):
        with self.tx() as db:return [dict(r) for r in db.execute('SELECT t.org,t.name,r.role FROM tenants t JOIN roles r USING(org) WHERE r.actor=? AND t.enabled=1 ORDER BY t.name,t.org',(ident(actor),))]

    @staticmethod
    def scope(db,actor,org,write=False):
        row=db.execute('SELECT t.org,t.name,t.workspace,r.role FROM tenants t JOIN roles r USING(org) WHERE r.actor=? AND t.org=? AND t.enabled=1',(ident(actor),ident(org))).fetchone()
        need(row is not None,404,'NOT_FOUND');need(not write or row['role']=='admin',403,'FORBIDDEN');return dict(row)

    def overview(self,actor,org):
        with self.tx() as db:
            scope=self.scope(db,actor,org);directory={k:[] for k in KINDS}
            for r in db.execute('SELECT kind,id,name FROM directory WHERE org=? AND enabled=1 ORDER BY name,id',(org,)):directory[r['kind']].append({'id':r['id'],'name':r['name']})
            docker_hosts={r[0] for r in db.execute('SELECT host FROM docker_hosts WHERE org=?',(org,))}
            for h in directory['host']:
                if h['id'] in docker_hosts:h['mode']='docker'
            sql='''SELECT e.id,e.profile,e.rev,d.state AS departure_state,
                     EXISTS(SELECT 1 FROM candidates c WHERE c.org=e.org AND c.id=e.id AND c.rev=e.rev) AS frozen
                   FROM employees e LEFT JOIN departures d ON d.org=e.org AND d.employee=e.id
                   WHERE e.org=? ORDER BY e.id'''
            employees=[dict(id=r['id'],name=json.loads(r['profile'])['name'],revision=r['rev'],
                            frozen=bool(r['frozen']),departure_state=r['departure_state'] or 'none')
                       for r in db.execute(sql,(org,))]
            return dict(tenant=scope,directory=directory,employees=employees)
