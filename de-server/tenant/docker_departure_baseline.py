"""Single-capture pre-stop evidence. Host protects the path and continuously excludes writers."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import stat
from store import Problem, canon, digest, need

STOP_SCHEMA='''CREATE TABLE stop_claims(seat TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE, grant_id TEXT NOT NULL,
 snapshot_sha256 TEXT NOT NULL, container_id TEXT NOT NULL, started_at TEXT NOT NULL,
 finished_at TEXT, CHECK(finished_at IS NULL OR length(finished_at)>0))'''

APP_ID=0x44454842
CODE='DOCKER_BASELINE_UNAVAILABLE'
USED='DOCKER_BASELINE_SPENT'
KEYS=('seat','request_id','grant_id','container_id')
SCHEMA='''CREATE TABLE history_baselines(
 seat TEXT PRIMARY KEY NOT NULL,request_id TEXT NOT NULL UNIQUE,grant_id TEXT NOT NULL UNIQUE,
 container_id TEXT NOT NULL UNIQUE,scope TEXT NOT NULL,observation BLOB,leaf BLOB,seal TEXT,
 CHECK ((observation IS NULL AND leaf IS NULL AND seal IS NULL) OR
        (observation IS NOT NULL AND leaf IS NOT NULL AND seal IS NOT NULL)))'''

def require(ok,code=CODE):need(ok,409,code)

def strict(db):
    app=db.execute('PRAGMA application_id').fetchone()[0]
    objects=[tuple(row) for row in db.execute('SELECT type,name,sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY name')]
    stop_table=('table','stop_claims',STOP_SCHEMA)
    if app==0 and objects==[stop_table]:return False
    require(app==APP_ID and objects==[('table','history_baselines',SCHEMA),stop_table] and
            db.execute('PRAGMA journal_mode').fetchone()[0]=='delete')
    return True

def identity(path):
    try:
        p=Path(path);m=p.lstat()
        require(p.is_absolute() and p.resolve(strict=True)==p and stat.S_ISREG(m.st_mode) and m.st_nlink==1 and m.st_ino>0)
        return m.st_dev,m.st_ino
    except (OSError,RuntimeError):raise Problem(409,CODE) from None

def pinned(path, ident):
    require(type(ident) is tuple and len(ident)==2 and all(type(n) is int for n in ident) and identity(path)==ident)

def _open(path,ident,write):
    pinned(path,ident)
    db=sqlite3.connect(path.as_uri()+'?mode='+('rw' if write else 'ro'),uri=True,isolation_level=None,timeout=4)
    try:
        db.row_factory=sqlite3.Row;db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA synchronous=EXTRA' if write else 'PRAGMA query_only=ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN');require(strict(db));pinned(path,ident);return db
    except BaseException:db.close();raise

def _one(db,scope):
    rows=db.execute('SELECT * FROM history_baselines WHERE seat=? OR request_id=? OR grant_id=? OR container_id=?',tuple(scope[k] for k in KEYS)).fetchall()
    if not rows:return None
    require(len(rows)==1 and rows[0]['scope']==canon(scope) and all(rows[0][k]==scope[k] for k in KEYS),USED)
    return rows[0]

def _seal(scope,ident,obs,leaf):
    require(all(type(v) is bytes and 0<len(v)<=8192 for v in (obs,leaf)))
    return digest(canon(['de-pre-stop-history/1',ident,scope,digest(obs),digest(leaf)]).encode())

def _bytes(row,scope,ident,pin):
    require(row is not None and row['seal'] is not None,USED)
    require(type(pin) is str and row['seal']==pin==_seal(scope,ident,row['observation'],row['leaf']))
    return row['observation'],row['leaf']

def read_pinned(path,identity_pin,scope,seal):
    try:
        with closing(_open(path,identity_pin,False)) as db:
            result=_bytes(_one(db,scope),scope,identity_pin,seal);pinned(path,identity_pin);return result
    except (OSError,sqlite3.Error,KeyError,TypeError):raise Problem(409,CODE) from None

def check_stop(db,path,seat,pin,cid,rid,gid,seal):
    if not strict(db):
        require(seal is None);return
    row=db.execute('SELECT * FROM history_baselines WHERE seat=?',(seat,)).fetchone();require(row is not None)
    try:scope=json.loads(row['scope'])
    except (ValueError,TypeError):raise Problem(409,CODE) from None
    expected=dict(seat=seat,snapshot_sha256=pin,container_id=cid,request_id=rid,grant_id=gid)
    require(type(scope) is dict and all(scope.get(k)==v for k,v in expected.items()))
    _bytes(_one(db,scope),scope,identity(path),seal)

def retain(path,identity_pin,scope,*,capture,window_valid):
    """Internal storage primitive. Only the trusted host supplies the validated collector."""
    require(callable(capture) and callable(window_valid))
    def no_stop(db):
        require(not db.execute('SELECT 1 FROM stop_claims WHERE seat=? OR request_id=? OR grant_id=? OR container_id=?',tuple(scope[k] for k in KEYS)).fetchone(),USED)
    try:
        with closing(_open(path,identity_pin,True)) as db:
            prior=_one(db,scope)
            if prior is not None:
                _bytes(prior,scope,identity_pin,prior['seal']);return dict(scope=scope.copy(),seal=prior['seal'])
            no_stop(db);require(window_valid() is True)
            db.execute('INSERT INTO history_baselines(seat,request_id,grant_id,container_id,scope) VALUES(?,?,?,?,?)',(*[scope[k] for k in KEYS],canon(scope)));db.commit()
        # A dead collector leaves the reservation spent; never repeat an uncertain read.
        obs,leaf=capture();seal=_seal(scope,identity_pin,obs,leaf)
        with closing(_open(path,identity_pin,True)) as db:
            no_stop(db);row=_one(db,scope);require(row is not None and row['seal'] is None,USED)
            require(window_valid() is True);pinned(path,identity_pin)
            require(db.execute('UPDATE history_baselines SET observation=?,leaf=?,seal=? WHERE seat=? AND seal IS NULL',(obs,leaf,seal,scope['seat'])).rowcount==1);db.commit()
        require(read_pinned(path,identity_pin,scope,seal)==(obs,leaf));return dict(scope=scope.copy(),seal=seal)
    except Problem:raise
    except Exception:raise Problem(409,CODE) from None
