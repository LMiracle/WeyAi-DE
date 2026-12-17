"""One local group employee per process. Only lifecycle commands on stdin."""
import json, sys, threading, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from turn_host import TurnHost
from group_peer import GroupPeer
from group_turn import GroupTurn
from model_bridge import require


class NoDM:
    def request(self, request, timeout):
        return {'work':None}


def serve(configure=None):
    boot=json.loads(sys.stdin.readline())
    folder=Path.cwd()/'employee'
    host=TurnHost(NoDM(),folder,boot['record'])
    if configure:configure(host)
    route=boot['route'].encode()
    turn=GroupTurn(host,route,boot['scope'],boot['computer'],boot['assignment'])
    peer=GroupPeer(turn,boot['port'],boot.pop('token'))
    direct=None
    if 'direct' in boot:
        from direct_peer import Direct
        direct=Direct(host,peer,boot)
    channel='de-group-events-v2/'+turn.binding['group']+'/'
    def tail():
        page=peer._api(channel+'tail')
        require(all(page.get(k)==v for k,v in turn.binding.items()),'GROUP_BINDING')
        return page['next']
    stop=threading.Event(); gate=threading.Lock(); fault=[]
    cursor=tail(); active=not boot.get('paused',False) and boot['expiry']>time.time()
    def pump():
        nonlocal cursor,active
        while not stop.wait(.15):
            with gate:
                if not active:continue
                try:
                    if time.time()>=boot['expiry']:
                        host.pause();active=False;continue
                    if direct:direct.poll()
                    if tail()<=cursor:continue
                    draft=peer.read_draft(cursor)
                    if draft:
                        result=peer.commit(draft)
                        if result!='posted':print('group commit',turn.binding['employee'],result,file=sys.stderr,flush=True)
                    cursor+=1
                except Exception as exc:
                    reason=str(exc) if isinstance(exc,ValueError) and str(exc).isidentifier() else type(exc).__name__
                    print('group fault',turn.binding['employee'],reason,file=sys.stderr,flush=True)
                    fault.append(reason);return
    def emit(status):
        print(json.dumps(dict(status=status,used=host.bridge.used(),cursor=cursor,errorCode=fault[0] if fault else host.last_error)),flush=True)
    retired=False
    with host:
        if active:host.resume(boot['expiry'])
        worker=threading.Thread(target=pump,daemon=True);worker.start()
        try:
            emit('running' if active else 'paused')
            for line in sys.stdin:
                op=line.strip()
                with gate:
                    if op in ('stop','retire'):
                        stop.set();retired=op=='retire';break
                    if op=='pause':
                        host.pause();active=False
                    elif op.startswith('route:'):
                        update=json.loads(op[6:]);turn.__init__(host,update['route'].encode(),update['scope'],boot['computer'],boot['assignment'])
                    elif op=='resume':
                        if direct:direct.skip()
                        cursor=tail();host.resume(boot['expiry']);active=True
                    elif op!='state':raise ValueError('BAD_OPERATION')
                    emit('fault' if fault else ('running' if active else 'paused'))
        finally:
            stop.set();worker.join(60);require(not worker.is_alive(),'GROUP_STOP_PENDING')
    if retired:
        host.remove_workspace()
        if direct:direct.runtime.remove_if_present()
    print(json.dumps(dict(status='retired' if retired else 'stopped')),flush=True)

if __name__=='__main__':serve()
