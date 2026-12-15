"""Real console + HTTP + SQLite; only the remote receiver is a contract fixture."""
from contextlib import ExitStack
import json,os,re,socket,sys,threading
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(HERE),str(HERE.parent/'tenant-profile'),str(ROOT/'de-server/tenant')]
from driver import drive
from test_activation import Activation
from tenant_departure import CHECKS
from web import make_server

def main(mode,nonce):
    assert __debug__ and mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce)
    assert os.getpid()==1 and os.getuid()==0 and socket.gethostname()=='A-test-linux' and {n for _,n in socket.if_nameindex()}=={'lo'}
    assert Path('/proc/self/cgroup').read_text().strip()==f'0::/system.slice/weyai-tenant-runtime-{nonce}.scope' and not Path('/mnt/c').exists()
    print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True)
    os.environ['PATH']='/root/.nvm/versions/node/v24.14.1/bin:'+os.environ['PATH']
    f=Activation('test_denials_before_dispatch');ops=[]
    with ExitStack() as stack:
        stack.callback(f.doCleanups);f.setUp();f.bind();path=f.s.path
        def receive(op,target,revision,digest,**kw):
            t=kw['ticket'];assert (target,revision,digest)==(t['target'],t['revision'],f.pin) and digest==t['digest']
            assert (op,[k for k,_ in ops]) in [('retire',[]),('retire_status',['retire'])]
            ops.append((op,t['request_id']));terminal=op=='retire_status'
            return dict(state='departed' if terminal else 'pending_reconcile',request_id=t['request_id'],digest=digest,checks={k:terminal or k=='agent_stopped' for k in CHECKS})
        f.peer.call=receive
        server,grant=make_server(f.s,'admin',0,delivery=f.g.d);stack.enter_context(server)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def stop():server.shutdown();thread.join(4);assert not thread.is_alive()
        stack.callback(stop)
        print('@phase browser_actions',flush=True)
        browser=drive(path.parent,server.server_port,grant,'alpha','emp',f.pin,mode='partial')
        with f.s.tx() as db:
            row,=db.execute('SELECT org,employee,actor,request_id,state,checks FROM departures').fetchall()
        assert [k for k,_ in ops]==['retire','retire_status'] and all(r==row['request_id'] for _,r in ops)
        assert (row['org'],row['employee'],row['actor'],row['state'])==('alpha','emp','admin','departed') and json.loads(row['checks'])==dict.fromkeys(CHECKS,True)
        print('@observation '+json.dumps(dict(browser=browser,db_readback=True,receiver='synthetic partial then complete; no IM or actual deletion')),flush=True)
    assert not path.parent.exists();print('@result '+json.dumps(dict(status='PASS',formal_release=False)),flush=True)
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as ex:
        safe=str(ex) if type(ex) is ValueError and re.fullmatch('[A-Za-z_0-9]{1,110}',str(ex)) else type(ex).__name__
        print('@error '+json.dumps(dict(code=safe)),flush=True);sys.exit(2)
