"""Local-only smoke: actual admin exit, v1 worker mailbox, Qwen, restart + budget."""
import json, secrets, sys, tempfile, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_turn_host import ROOT,Peer,TurnHost,DEFAULT,revision_digest
from control import Admin


def main():
    record=dict(profile=DEFAULT,digest=revision_digest(DEFAULT))
    peer=Peer()
    peer.box.wait_seconds=90
    marker='星舟'+secrets.token_hex(2)
    with tempfile.TemporaryDirectory(dir=ROOT/'dist') as tmp,Admin(lambda *_:{}) as admin:
        admin.start()
        proc=admin.proc
        with TurnHost(peer,tmp,record) as host:
            host.resume(time.time()+150)
            admin.stop()
            assert proc.poll() is not None
            result,finish=peer.ask('m-live-demo','请原样复述以下项目代号：'+marker)
            assert finish=='stop' and marker in result['content'], 'MODEL_RECALL'
            assert host.bridge.used()==1 and host.last_tool is None
        with TurnHost(peer,tmp,record) as host:
            assert host.bridge.used()==1
        print(json.dumps(dict(admin_stopped=True,marker=marker,reply=result['content'],
                              local_calls=1,remote_calls=0,restored=1),ensure_ascii=False))

if __name__=='__main__':main()
