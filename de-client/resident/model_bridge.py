"""Host-side inference. A single authenticated employee, no management HTTP dependency."""
from contextlib import ExitStack, closing
import math
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'de-server/sales'), str(ROOT/'de-server/pilot')]


def require(ok, code):
    if not ok:
        raise ValueError(code)


class ModelBridge:
    employee: dict | None = None
    def __init__(self, folder, digest, model, limit=None):
        # The fourth argument is accepted only for old resident callers.
        require(model in ('local','online'), 'MODEL_BINDING')
        require(re.fullmatch('[0-9a-f]{64}',digest),'DIGEST')
        self.folder = Path(folder).resolve(strict=True)
        self.db = self.folder/'requests.sqlite'
        self.binding = (digest,model)
        self.cost = (0,0)
        self.stack = ExitStack()
        self.lock = threading.Lock()
        self.serial = threading.Lock()
        self.generation = 0
        self.closed = False
        self.deadline = self.expires = 0
        self.provider = None
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM sqlite_master').fetchone():
                db.execute('CREATE TABLE binding(digest TEXT PRIMARY KEY, model TEXT)')
                db.execute('INSERT INTO binding VALUES(?,?)',self.binding)
                db.execute('CREATE TABLE claims(mid TEXT PRIMARY KEY, reserved INTEGER NOT NULL)')
            elif 'cap' in {row[1] for row in db.execute('PRAGMA table_info(binding)')}:
                db.execute('ALTER TABLE binding DROP COLUMN cap')
            self._check(db)
            db.execute('CREATE TABLE IF NOT EXISTS events(origin TEXT,step INTEGER,tool TEXT,status TEXT,stamp INTEGER,PRIMARY KEY(origin,step))')

    def bind_cost(self,unit,budget,restore):
        with closing(sqlite3.connect(self.db.as_uri()+'?mode=rw',uri=True)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            self._check(db)
            db.execute('CREATE TABLE IF NOT EXISTS receipts16(mid TEXT PRIMARY KEY, incoming INTEGER NOT NULL, outgoing INTEGER NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS cost16(unit INTEGER NOT NULL,budget INTEGER NOT NULL)')
            rows=db.execute('SELECT unit,budget FROM cost16').fetchall()
            if not rows:
                require(not restore or (unit,budget)==(0,0),'COST_MISSING')
                db.execute('INSERT INTO cost16 VALUES(?,?)',(unit,budget))
            else:require(rows==[(unit,budget)],'COST_DRIFT')
        self.cost=(unit,budget)

    def audit(self,origin,step,tool,status):
        with closing(sqlite3.connect(self.db.as_uri()+'?mode=rw',uri=True)) as db,db:
            self._check(db)
            db.execute('INSERT OR REPLACE INTO events VALUES(?,?,?,?,?)',(origin,step,tool,status,int(time.time())))

    def activity(self):
        with closing(sqlite3.connect(self.db.as_uri()+'?mode=ro',uri=True)) as db:
            self._check(db)
            count=db.execute("SELECT count(*) FROM claims WHERE instr(mid,':')=0").fetchone()[0]
            events=db.execute('SELECT tool,status,stamp FROM events ORDER BY rowid DESC LIMIT 8')
            return dict(messages=count,tools=[dict(tool=t,status=s,stamp=k) for t,s,k in events])

    def _check(self, db):
        require(db.execute('SELECT * FROM binding').fetchall()==[self.binding],'MODEL_BINDING')

    def activate(self, expires):
        with self.lock:
            require(not self.closed,'REVOKED')
            self.generation += 1
            self.expires = self.deadline = 0
            require(type(expires) in (int,float) and math.isfinite(expires) and expires>time.time(),'EXPIRED')
            self.expires = expires
            self.deadline = time.monotonic()+expires-time.time()

    def pause(self):
        with self.lock:
            self.generation += 1
            self.expires = self.deadline = 0

    def _active(self, generation):
        require(not self.closed and self.generation==generation and self.deadline,'REVOKED')
        require(time.monotonic()<self.deadline and time.time()<self.expires,'EXPIRED')

    def receipt(self,mid,incoming,outgoing):
        if not all(type(n) is int and 0<=n<=2147483647 for n in (incoming,outgoing)):
            return
        with closing(sqlite3.connect(self.db.as_uri()+'?mode=rw',uri=True)) as db,db:
            self._check(db)
            saved=db.execute('INSERT INTO receipts16 SELECT mid,?,? FROM claims WHERE mid=?',
                             (incoming,outgoing,mid))
            require(saved.rowcount==1,'UNKNOWN_CLAIM')

    def usage16(self):
        with closing(sqlite3.connect(self.db.as_uri()+'?mode=ro',uri=True)) as db:
            self._check(db)
            used,missing,a,b=db.execute('SELECT count(*),count(*)-count(r.mid),sum(r.incoming),sum(r.outgoing) '
                                        'FROM claims c LEFT JOIN receipts16 r ON c.mid=r.mid').fetchone()
            return used,dict(input=a or 0,output=b or 0,missing=missing)

    def used(self):
        with closing(sqlite3.connect(self.db.as_uri()+'?mode=ro',uri=True)) as db:
            self._check(db)
            return db.execute('SELECT count(*) FROM claims').fetchone()[0]

    def reserve_dsh(self,origin,step,generation):
        require(self.binding[1]=='local' and re.fullmatch('m-[A-Za-z0-9_-]{1,126}',origin),'ORIGIN')
        require(type(step) is int and step>=0,'INVALID_STEP')
        mid=origin+(':'+str(step) if step else '')
        with self.serial:
            self._reserve(mid,step,generation)
        return mid

    def _reserve(self,mid,step,generation):
        with self.lock, closing(sqlite3.connect(self.db.as_uri()+'?mode=rw',uri=True)) as db, db:
            self._active(generation)
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            self._check(db)
            if step:
                prev=mid.split(':')[0]+(':'+str(step-1) if step>1 else '')
                require(db.execute('SELECT 1 FROM claims WHERE mid=?',(prev,)).fetchone(),'INVALID_STEP')
            require(not db.execute('SELECT 1 FROM claims WHERE mid=?',(mid,)).fetchone(),'DUPLICATE_ORIGIN')
            unit,budget=self.cost
            if unit:
                count=db.execute('SELECT count(*) FROM claims').fetchone()[0]
                require(db.execute('SELECT unit,budget FROM cost16').fetchall()==[self.cost],'COST_DRIFT')
                require((count+1)*unit<=budget,'COST_LIMIT')
            db.execute('INSERT INTO claims VALUES(?,?)',(mid,int(time.time())))

    def infer(self, mid, messages, *, step=0, group=False):
        require(type(mid) is str and re.fullmatch('m-[A-Za-z0-9_-]{1,126}',mid),'ORIGIN')
        if step:
            require(type(step)==int and step>=1,'INVALID_STEP')
            mid+=':'+str(step)
        require(isinstance(messages,list) and 2<=len(messages)<=10 and len(messages)%2==0,'MODEL_MESSAGES')
        rows=[]
        for i,row in enumerate(messages):
            role='system' if i==0 else ('user' if i%2 else 'assistant')
            require(type(row) is dict and set(row)=={'role','content'} and row['role']==role and
                    type(row['content']) is str and 0<len(row['content'])<=8192,'MODEL_MESSAGES')
            rows.append(row.copy())
        if self.employee is not None:
            from employee_identity import system
            p=self.employee
            if group:
                require(self.binding[1]=='local' and not step and len(rows)==2,'GROUP_SCOPE')
                p=dict(p,memory='')
            rows[0]['content']=system(p,rows[0]['content'])
            require(len(rows[0]['content'].encode())<=8192,'PROFILE_TOO_LARGE')
        with self.lock:
            generation=self.generation
            self._active(generation)
        with self.serial:
            self._reserve(mid,step,generation)
            # Commit before dispatch. A timeout is not permission to spend twice.
            answer=self._infer(mid,rows)
            with self.lock:
                self._active(generation)
            return answer

    def _infer(self,mid,rows):
        if self.binding[1]=='local':
            if self.provider is None:
                import sales_model
                self.provider=self.stack.enter_context(sales_model.local())
            assert self.provider is not None
            self.provider.chat_timeout=42
            return self.provider.chat(rows)
        from online_model import Online,config_root
        # Fresh provider instance, persistent origin-specific exclusive attempt file.
        target=self.folder/mid.replace(':','.')
        target.mkdir(mode=0o700)
        remote=Online(config_root(ROOT),target)
        try:
            return remote.infer({'origin':mid.split(':')[0],'messages':rows},agent=True,employee=getattr(self,'employee',None))['text']
        finally:
            remote.close()

    def close(self):
        with self.lock:
            self.closed=True
            self.generation+=1
        with self.serial:
            self.stack.close()
