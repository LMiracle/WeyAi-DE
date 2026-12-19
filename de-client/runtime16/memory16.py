"""Owner-only MemOS. One consumer per leased employee, never a turn callback."""
import hashlib, json, os, sqlite3, subprocess, threading, time
from contextlib import closing, nullcontext
from pathlib import Path
from memory_relay16 import memory_relay


class OwnerMemory:
    def __init__(self,host,boot,model,reserve):
        self.host=host
        self.model=model
        self.reserve=reserve
        self.folder=host.folder/'dsh-state'/'memos'
        self.binding={k:boot[k] for k in ('tenant','employee','owner')}
        self.binding.update(room=boot['direct'])
        user=json.dumps([self.binding[k] for k in ('employee','owner','room')],ensure_ascii=False,separators=(',',':'))
        account=json.dumps(['organization',user,self.binding['tenant']],ensure_ascii=False,separators=(',',':'))
        self.scope=hashlib.sha256(account.encode()).hexdigest()[:24]
        self.db=self.folder/self.scope/'personal-v2/data/memory.db'
        self.queue=self.folder/(self.scope+'.sqlite')
        self.command=['/opt/dsh/node/bin/node',str(Path(__file__).with_name('memos16.mjs'))]
        self.engine=threading.Lock()
        self.guard=threading.Lock()
        self.stop=threading.Event()
        self.wake=threading.Event()
        self.proc=self.thread=None

    def _prepare(self):
        if any(p.resolve()!=p for p in (self.folder,self.queue,self.db)):raise ValueError('MEMORY_PATH')
        self.folder.mkdir(mode=0o700,parents=True,exist_ok=True)

    def _connect(self):
        self._prepare()
        return sqlite3.connect(self.queue,timeout=.25)

    def defer(self,sid,mid,question,answer):
        # No network, SDK or MemOS DB lock on the delivery path. Completed
        # rows retain only an idempotency key and timestamp, not a second transcript.
        try:
            with closing(self._connect()) as db,db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('CREATE TABLE IF NOT EXISTS jobs(mid TEXT PRIMARY KEY,sid TEXT,stamp INTEGER UNIQUE,question TEXT,answer TEXT,failures INTEGER DEFAULT 0,retry INTEGER DEFAULT 0)')
                db.execute('CREATE INDEX IF NOT EXISTS pending ON jobs(retry,stamp) WHERE question IS NOT NULL')
                db.execute('INSERT OR IGNORE INTO jobs(mid,sid,stamp,question,answer) VALUES(?,?,max(?,coalesce((SELECT max(stamp)+1 FROM jobs),0)),?,?)',
                           (mid,sid,time.time_ns()//1000000,question,answer))
            self.wake.set()
        except Exception:self.host.memory_status='error'

    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stop.clear();self.wake.set()
        self.thread=threading.Thread(target=self._consume,name='memos-'+self.scope,daemon=True)
        self.thread.start()

    def cancel(self):
        with self.guard:
            self.stop.set();self.wake.set()
            if self.proc is not None and self.proc.poll() is None:self.proc.kill()

    def close(self):
        self.cancel()
        if self.thread:self.thread.join()
        self.thread=None

    def _consume(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                delay=self._next() if self.queue.exists() else None
            except Exception:
                self.host.memory_status='error';delay=10
            if delay!=0:self.wake.wait(delay)

    def _next(self):
        with closing(self._connect()) as db:
            row=db.execute('SELECT mid,sid,stamp,question,answer,retry FROM jobs WHERE question IS NOT NULL ORDER BY retry,stamp LIMIT 1').fetchone()
        if not row:return None
        mid,sid,stamp,question,answer,retry=row
        if retry>time.time():return retry-time.time()
        bridge=self.host.bridge
        generation=bridge.generation
        step=0
        def reserve():
            nonlocal step
            if self.stop.is_set():raise ValueError('REVOKED')
            # A separate namespace: counted against budget, not as a new DM.
            # Stable across crashes: never repay an ambiguous previous dispatch.
            claim=f'{mid}:memory-{self.scope}-{step}'
            with bridge.serial:bridge._reserve(claim,0,generation)
            step+=1
            return claim
        with self.engine:
            if self.stop.is_set():return None
            try:
                bridge._active(generation)
                # The pinned adapter persists the assistant event time as traces.ts.
                # A crash between trace commit and queue ack must not capture again.
                if not self._trace(sid,stamp):
                    data=dict(self.binding,sessionId=sid,mid=mid,question=question,answer=answer,stamp=stamp)
                    self._status(self._run(data,reserve))
            except Exception:
                if self.stop.is_set():return None
                self.host.memory_status='error'
                with closing(self._connect()) as db,db:
                    db.execute('UPDATE jobs SET failures=failures+1,retry=?+min(3600,5 << min(failures,10)) WHERE mid=?',(int(time.time()),mid))
                return 0
        with closing(self._connect()) as db,db:
            db.execute('UPDATE jobs SET question=NULL,answer=NULL,sid=NULL WHERE mid=?',(mid,))
        return 0

    def _trace(self,sid,stamp):
        if not self.db.exists():return None
        with closing(sqlite3.connect(self.db.as_uri()+'?mode=ro',uri=True,timeout=1)) as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='traces'").fetchone():return None
            return conn.execute('SELECT length(vec_summary) FROM traces WHERE session_id=? AND ts=?',(sid,stamp)).fetchone()

    def _run(self,data,reserve):
        self._prepare()
        remote=getattr(self.model,'wey_token',False)
        with (memory_relay(self.model,reserve,self.host.bridge.receipt) if remote else nullcontext(dict(endpoint=self.model.target[1]))) as binding:
            data.update(binding)
            with self.guard:
                if self.stop.is_set():raise ValueError('REVOKED')
                env={'HOME':str(self.folder),'LANG':'C.UTF-8','PATH':'/opt/dsh/node/bin'}
                if os.name=='nt':env['SystemRoot']=os.environ['SystemRoot']
                proc=self.proc=subprocess.Popen(self.command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    cwd=self.folder,env=env)
            try:
                with proc:
                    try:out,_=proc.communicate(json.dumps(data).encode(),timeout=85 if remote else 16)
                    except subprocess.TimeoutExpired:
                        proc.kill();proc.communicate();raise
                    if proc.returncode:raise ValueError('MEMORY_PROCESS')
            finally:
                with self.guard:self.proc=None
        result=json.loads(out)
        if 'answer' in data:
            row=self._trace(data['sessionId'],data['stamp'])
            if not row:raise ValueError('CAPTURE')
            if not row[0]:result['keywordOnly']=True
        return result

    def _status(self,result):
        self.host.memory_status='llm_error' if result.get('llmError') else 'keyword' if result['keywordOnly'] else 'active'

    def invoke(self,sid,mid,question,answer=None):
        # Foreground recall is opportunistic. Never queue behind training or
        # run two plugin engines over the same account. Synchronous capture
        # remains available to the standalone provider validation probe.
        if not self.engine.acquire(blocking=False):return ''
        try:
            data=dict(self.binding,sessionId=sid,mid=mid,question=question)
            if answer is not None:data.update(answer=answer,stamp=time.time_ns()//1000000)
            result=self._run(data,self.reserve)
            self._status(result)
            return result['notice']
        except Exception:
            self.host.memory_status='error'
            return ''
        finally:self.engine.release()
