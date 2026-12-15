"""Sales demo composition root inside a disposable WSL PID namespace.

RPC is a private stdin pipe from the Windows operator console, NOT a network shell.
Only sanitized member views cross the pipe; credentials remain inside the seat.
"""
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
import hashlib
import json
import os
import re
import sqlite3
import sys
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
QA = ROOT / 'qa' / 'validation'
sys.path[:0] = [str(HERE), str(QA/'a02-web'), str(QA/'a04-owner')]
OWNERS = ('A-backup', 'A-peer')
ACTORS = ('A-requester', *OWNERS)
SAFE_ID = re.compile(r'[a-zA-Z0-9_.:-]{1,160}')

class Refusal(ValueError):
    pass

def require(ok, tag):
    if not ok:
        raise Refusal(tag)

def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()

def materials():
    # Public release inputs only. Never enumerate workspace config or user profiles.
    paths = [ROOT/'qa/evidence/verify13-bundle-20261208T145408Z-2b6a14/artifact/candidate.zip',
             ROOT/'qa/evidence/verify13-installed-211004c2b9c85815/layer/employee.zip',
             *(ROOT/'qa/fixtures/sales-week'/n for n in ('sales.csv','refunds.csv')),
             *(ROOT/'de-client/weekly-addon'/n for n in ('weekly_resident.py','weekly_engine.py')),
             *(ROOT/'de-client/tools/weekly-sales'/n for n in ('core.mjs','aggregate.mjs','dsh.mjs')),
             *sorted(p for p in HERE.glob('*.py') if not p.name.startswith('test_') and p.name not in ('acceptance.py','launch.py'))]
    result={}
    for p in paths:
        with p.open('rb') as f:result[p.relative_to(ROOT).as_posix()]=hashlib.file_digest(f,'sha256').hexdigest()
    return result

def error_code(exc):
    raw = str(exc)
    if re.fullmatch(r'[A-Z][A-Z0-9_]{1,70}(:[0-9]{1,4})?', raw):
        return raw
    site = traceback.extract_tb(exc.__traceback__)[-1]
    return f'{type(exc).__name__}@{Path(site.filename).name}:{site.lineno}'

class Control:
    def __init__(self, im, stack, db, install, serve):
        self.im, self.stack, self.db = im, stack, db
        self.install, self.serve = install, serve
        self.snapshot = lambda: {'online': False, 'tool_calls': 0}
        self.db.executescript('''CREATE TABLE config(id INTEGER PRIMARY KEY CHECK(id=1), owner TEXT NOT NULL, revision INTEGER NOT NULL, phase TEXT NOT NULL, approval TEXT, release TEXT, error TEXT);
        INSERT INTO config VALUES(1,'A-backup',0,'draft',NULL,NULL,NULL);''')
        self.facts = {};self.saved_materials=None;self.reviewed_release=None

    def state(self):
        owner, rev, phase, approval, release, error = self.db.execute('SELECT owner, revision, phase, approval, release, error FROM config WHERE id=1').fetchone()
        live = self.snapshot()
        online = live.get('online') is True
        return {'org':'A','employee':'A-sales','owner':owner,'revision':rev,'phase': 'error' if phase=='online' and not online else phase,
                'approval':approval, 'release':release, 'online':online, 'installed':bool(release), 'tool_calls':live.get('tool_calls',0),
                'mode':live.get('mode','offline-scripted'), 'error':error or (live.get('error') if live.get('error') else ('EMPLOYEE_OFFLINE' if phase=='online' and not online else None))}

    @staticmethod
    def config(owner, rev):
        return dict(org='A',employee='A-sales',template='sales-week-v1',model='offline-scripted',capabilities=['read_weekly_sales'],rules=['aggregate-only'],owner=owner,revision=rev,target='A-test-linux')

    def handle(self, msg):
        require(type(msg) is dict,'BAD_REQUEST')
        op = msg.get('op')
        expected = {'state':set(),'save':{'owner'},'approve':{'revision'},'deploy':{'revision'},'history':{'actor'},'send':{'actor','body','quote'},'_audit':set()}
        require(op in expected and set(msg)==expected[op]|{'op'},'BAD_REQUEST')
        owner, rev, phase, approval = self.db.execute('SELECT owner, revision, phase, approval FROM config WHERE id=1').fetchone()
        if op=='save':
            require(phase in ('draft','saved','approved'),'CONFIG_LOCKED')
            require(msg['owner'] in OWNERS,'OWNER_UNKNOWN')
            import delivery
            self.reviewed_release=delivery.review(msg['owner'],self.im)['release']
            self.saved_materials=materials()
            with self.db:
                self.db.execute("UPDATE config SET owner=?,revision=revision+1,phase='saved',approval=NULL WHERE id=1", (msg['owner'],))
        elif op in ('approve','deploy'):
            require(type(msg['revision']) is int and rev==msg['revision'],'REVISION_CHANGED')
            if self.saved_materials is not None and phase in ('saved','approved'):
                require(materials()==self.saved_materials,'RELEASE_INPUT_CHANGED')
            seal = self.reviewed_release
            if op=='approve':
                require(phase=='saved','SAVE_REQUIRED')
                import delivery
                require(delivery.approve(owner,self.im,seal)['release']==seal,'APPROVAL_READBACK')
                with self.db: self.db.execute("UPDATE config SET phase='approved', approval=? WHERE id=1", (seal,))
            elif phase!='online':
                require(phase=='approved' and seal==approval,'APPROVAL_REQUIRED')
                with self.db: self.db.execute("UPDATE config SET phase='deploying' WHERE id=1")
                try:
                    slot, release, facts = self.install(owner,self.im)
                    require(facts.get('owner')==owner and release==approval==facts.get('installed_digest') and isinstance(release,str) and re.fullmatch('[0-9a-f]{64}',release),'INSTALL_READBACK')
                    self.facts=facts
                    with self.db: self.db.execute('UPDATE config SET release=? WHERE id=1',(release,))
                    self.snapshot=self.stack.enter_context(self.serve(self.im,owner,slot,release))
                    require(self.snapshot().get('online') is True,'EMPLOYEE_NOT_ONLINE')
                    with self.db: self.db.execute("UPDATE config SET phase='online' WHERE id=1")
                except Exception as exc:
                    with self.db: self.db.execute("UPDATE config SET phase='error',error=? WHERE id=1",(error_code(exc),))
                    raise
        elif op in ('history','send'):
            actor=msg['actor']; require(actor in ACTORS,'UNKNOWN_MEMBER'); room=self.im.rooms[actor]
            if op=='history': return {'room':room,'rows':self.im.view(actor,room)}
            require(self.state()['phase']=='online','EMPLOYEE_NOT_ONLINE')
            body=msg['body']; require(isinstance(body,str) and 0<len(body.strip())<=800,'TEXT_LENGTH')
            quote=msg['quote']
            if quote is not None:
                require(isinstance(quote,str) and SAFE_ID.fullmatch(quote) and any(m['id']==quote for m in self.im.view(actor,room)),'QUOTE_NOT_IN_CHAT')
            return {'id':self.im.post(actor,room,body.strip(),quote)}
        elif op=='_audit':
            # Called by the local verifier only, never exposed by the HTTP gateway.
            binding=self.im._query("""SELECT json_build_object('device',c.id,'employee',p.id,'org',p.company_id,'heartbeat',c.last_seen_at IS NOT NULL,'assignment',p.runtime_assignment_id) FROM participants p JOIN computers c ON c.id=p.computer_id AND c.company_id=p.company_id WHERE p.company_id='A' AND p.id='A-sales' AND c.revoked_at IS NULL""") if self.facts and self.state()['online'] else None
            return dict(state=self.state(), rooms={a:self.im.sql(self.im.rooms[a]) for a in ACTORS}, worker=self.snapshot(), deployment=self.facts, binding=binding)
        return self.state()

def main():
    import worker, publish, people
    emit=sys.stdout
    def event(obj):
        print('@demo '+json.dumps(obj,ensure_ascii=True,separators=(',',':')),file=emit,flush=True)
    with redirect_stdout(sys.stderr), ExitStack() as stack:
        scope=Path('/proc/self/cgroup').read_text().strip().removeprefix('0::')
        require(re.fullmatch(r'/system.slice/weyai-sales-demo-[0-9a-f]{16}\.scope',scope),'PRIVATE_SCOPE_REQUIRED')
        require(Path('/sys/fs/cgroup'+scope,'memory.swap.max').read_text().strip()=='0','SWAP_MUST_BE_OFF')
        event({'event':'namespace','namespace':os.readlink('/proc/self/ns/mnt')})
        worker.preinstall(); worker.verify_sandbox(); publish.isolated()
        im=stack.enter_context(people.company());db=sqlite3.connect('/var/lib/sales-demo.sqlite');stack.callback(db.close)
        def install(*args):
            import delivery
            return delivery.install(*args)
        def serve(*args):
            import worker_host
            return worker_host.serve(*args)
        ctl=Control(im,stack,db,install,serve);event({'event':'ready','data':ctl.state()})
        for line in sys.stdin.buffer:
            if len(line)>12000: break
            try:
                msg=json.loads(line)
                if msg=={'op':'_stop'}: break
                event({'ok':True,'data':ctl.handle(msg)})
            except Exception as exc: event({'ok':False,'error':error_code(exc)})
    return 0

if __name__=='__main__':
    try: sys.exit(main())
    except Exception as exc:
        print('@demo '+json.dumps({'event':'failed','error':error_code(exc)}),flush=True);sys.exit(2)
