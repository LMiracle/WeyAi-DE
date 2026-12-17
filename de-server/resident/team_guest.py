"""Private WSL team host. Separate model responses from management RPC."""
import sys,os,json,socketserver,threading,queue,re,sqlite3,stat
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/p) for p in ('de-server/resident','de-im/resident','de-client/resident','qa/validation/g01','qa/validation/a02-web')]
from team_im import shared
from fleet import Fleet
from directory_store import DEFAULT,require
from resident_im import _scope,_private_dir

state=Path('/run/resident')
write=threading.Lock();inbox=queue.Queue();answers={};guard=threading.Lock()
def emit(obj):
    with write:print(json.dumps(obj),flush=True)

def reader():
    try:
        for raw in sys.stdin:
            obj=json.loads(raw)
            if 'answer' in obj:
                with guard:
                    if obj['key'] in answers:answers[obj['key']].put(obj['answer'])
            else:inbox.put(obj)
    finally:inbox.put(None)

class Model(socketserver.StreamRequestHandler):
    def handle(self):
        import secrets
        key=secrets.token_hex(12);q=queue.Queue()
        with guard:answers[key]=q
        try:
            packet=json.loads(self.rfile.readline(4*1024*1024))
            if 'files' in packet:
                try:reply=dict(answer=self.server.member.transfer(packet))
                except Exception:reply=dict(error='ATTACHMENT_DENIED')
                self.wfile.write(json.dumps(reply).encode()+b'\n');return
            emit(dict(key=key,web=packet['web']) if 'web' in packet else dict(key=key,model=packet['rows']))
            self.wfile.write(json.dumps(dict(answer=q.get(timeout=180))).encode()+b'\n')
        finally:
            with guard:answers.pop(key,None)

def main(count):
    _scope(state);os.umask(0o077)
    ids=['A-sales']+['A-member'+str(i) for i in range(2,count+1)]
    profiles={k:dict(DEFAULT,model='local',name='员工'+str(i),limit=100) for i,k in enumerate(ids,1)}
    root=state/'team';root.mkdir(mode=0o700,exist_ok=True);_private_dir(root)
    with shared(state,['A-sales','A-member2','A-member3']) as (co,resume):
        dbfile=root/'control.sqlite';require(dbfile.exists()==resume and dbfile.resolve()==dbfile,'TEAM_CATALOG')
        from contextlib import closing
        with closing(sqlite3.connect(dbfile)) as db, socketserver.ThreadingUnixStreamServer('/run/model.sock',Model) as srv:
            db.execute('PRAGMA synchronous=FULL')
            if not resume:db.execute('CREATE TABLE snapshot(id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)')
            def persist(data):
                with db:db.execute('INSERT OR REPLACE INTO snapshot VALUES(1,?)',(json.dumps(data),))
            snapshot=json.loads(db.execute('SELECT data FROM snapshot WHERE id=1').fetchone()[0]) if resume else None
            srv.member=co.member
            if snapshot:profiles={k:r['profile'] for k,r in snapshot['records'].items()}
            threading.Thread(target=reader,daemon=True).start();threading.Thread(target=srv.serve_forever,daemon=True).start()
            with Fleet(root,co,profiles,entry=ROOT/'de-client/resident/team_worker.py',snapshot=snapshot,checkpoint=persist) as f:
                co.member.fleet=f
                emit(dict(ready=True))
                while True:
                    obj=inbox.get()
                    if not obj:break
                    op,body=obj['op'],obj['body']
                    try:
                        if op in ('history','send','roster','download'):result=co.member.dispatch(op,body)
                        else:result=f.dispatch(op,body)
                        emit(dict(result=result))
                    except Exception as exc:
                        import traceback
                        frame=traceback.extract_tb(exc.__traceback__)[-1]
                        print(op,type(exc).__name__,Path(frame.filename).name,frame.lineno, str(exc) if re.fullmatch(r'native API [A-Z]+ status [0-9]+ \(expected [0-9]+\)',str(exc)) else '',file=sys.stderr,flush=True)
                        reason=str(exc);emit(dict(error=reason if re.fullmatch('[A-Z0-9_]{2,64}',reason) else 'TEAM_OPERATION'))
            srv.shutdown()
    emit(dict(stopped=True))
if __name__=='__main__':main(int(sys.argv[1]))
