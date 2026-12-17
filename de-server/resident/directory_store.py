"""Durable single-employee control state. No messages or provider keys in this DB."""
from contextlib import closing
import hashlib
from pathlib import Path
import json
import secrets
import sqlite3
import threading

DEFAULT = dict(name='数字员工',role='助理',owner='A-backup',model='local',
               limit=32,agent='按负责人要求完成写作、分析和总结。',
               soul='用简洁中文回答，说明不确定之处。',memory='',rules='不对外发送，不虚构业务数据。')
if (Path(__file__).resolve().parents[2]/'manifest.json').is_file():
    DEFAULT.update(model='online',limit=100)
TRANSITIONS = {('draft','onboard'):'running', ('running','pause'):'paused',
               ('running','restart'):'running', ('paused','resume'):'running',
               ('paused','retire'):'retired', ('running','retire'):'retired'}


def require(condition, code):
    if not condition:
        raise ValueError(code)


def encode(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':'))


def revision_digest(profile):
    return hashlib.sha256(encode(profile).encode()).hexdigest()


class Directory:
    def __init__(self,path,execute,validate):
        self.path,self.execute,self.validate=path,execute,validate
        self.lock=threading.RLock()
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='directory'").fetchone():
                require(not db.execute('SELECT 1 FROM sqlite_master').fetchone(),'FOREIGN_STATE')
                db.execute('CREATE TABLE directory(id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER, data TEXT NOT NULL)')
                initial=dict(profile=DEFAULT,status='draft',device='',pending=None,
                             digest=revision_digest(DEFAULT),instance=secrets.token_hex(16))
                db.execute('INSERT INTO directory VALUES(1,0,?)',(encode(initial),))
            self.read(db)

    def connect(self):
        db=sqlite3.connect(self.path,timeout=5)
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('PRAGMA secure_delete=ON')
        return db

    @staticmethod
    def read(db):
        row=db.execute('SELECT version,data FROM directory WHERE id=1').fetchone()
        require(row is not None,'DIRECTORY_MISSING')
        record=json.loads(row[1])
        if record['status']!='retired':
            require(record['digest']==revision_digest(record['profile']),'CONFIG_DRIFT')
        return record | {'revision':row[0]}

    def record(self):
        with closing(self.connect()) as db:
            return self.read(db)

    @staticmethod
    def write(db,record):
        version=record['revision']
        payload={k:v for k,v in record.items() if k!='revision'}
        cur=db.execute('UPDATE directory SET version=version+1,data=? WHERE id=1 AND version=?',
                       (encode(payload),version))
        require(cur.rowcount==1,'STALE_REVISION')
        db.commit()
        return record | {'revision':version+1}

    @staticmethod
    def view(record,live=None):
        live=live or {}
        return dict(profile=record['profile'],revision=record['revision'],status=record['status'],
                    host='本机 WSL · Ubuntu-22.04',
                    device=record['device'],version=live.get('version','1.2'),heartbeat=live.get('heartbeat',''),
                    activity=live.get('activity',{}),workspace=live.get('workspace',''),used=live.get('used',0))

    @staticmethod
    def matches(record,live):
        return (live.get('device')==record['device'] and live.get('digest')==record['digest']
                and live.get('status')==record['status'])

    def __call__(self,op,body):
        with self.lock,closing(self.connect()) as db:
            r=self.read(db)
            status=r['status']
            live={}
            if op=='state':
                require(not body,'INVALID_BODY')
                if status in ('running','paused'):
                    try:
                        live=self.execute('state',r)
                        if not self.matches(r,live):
                            return self.view(r | {'status':'unknown'})
                    except Exception:
                        return self.view(r | {'status':'unknown'})
                return self.view(r,live)
            fields={'revision','profile'} if op=='save' else {'revision'}
            require(set(body)==fields,'INVALID_BODY')
            require(type(body['revision']) is int and body['revision']==r['revision'],'STALE_REVISION')
            if op=='save':
                require(status=='draft','INVALID_TRANSITION')
                p=body['profile']
                require(type(p) is dict and set(p)==set(DEFAULT),'PROFILE_FIELDS')
                p=self.validate(p)
                r.update(profile=p,digest=revision_digest(p))
                return self.view(self.write(db,r))
            if op=='chat':
                require(status in ('running','paused','retired'),'INVALID_TRANSITION')
                require(self.matches(r,self.execute('state',r)),'TARGET_DRIFT')
                return self.execute('chat',r)
            expected=TRANSITIONS.get((status,op))
            require(expected is not None,'INVALID_TRANSITION')
            if op=='onboard':
                p=self.validate(r['profile'])
                require(p==r['profile'],'CONFIG_DRIFT')
            else:
                require(self.matches(r,self.execute('state',r)),'TARGET_DRIFT')
            # Commit the intent before the first potentially irreversible operation.
            r=self.write(db,r | {'status':'unknown','pending':dict(op=op,id=secrets.token_hex(16))})
            live=self.execute(op,r)
            return self.finalize(db,r,live,expected)

    def finalize(self,db,r,live,expected):
        require(live.get('status')==expected and live.get('digest')==r['digest'] and
                type(live.get('device')) is str and live['device'] and
                (not r['device'] or live['device']==r['device']),'OPERATION_UNKNOWN')
        r.update(status=expected,device=live['device'],pending=None)
        if expected=='retired':
            r.update(profile=DEFAULT | {'name':r['profile']['name']})
        return self.view(self.write(db,r),live)

    def reconcile(self):
        # Recovery is read-only at the remote end; never replay a lost operation.
        with self.lock,closing(self.connect()) as db:
            r=self.read(db)
            if r['pending'] is None:
                return self.view(r)
            live=self.execute('state',r)
            require(live.get('receipt')==r['pending'],'OPERATION_UNKNOWN')
            expected={'onboard':'running','pause':'paused','resume':'running',
                      'restart':'running','retire':'retired'}[r['pending']['op']]
            return self.finalize(db,r,live,expected)
