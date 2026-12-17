from pathlib import Path
import sys,tempfile,time,unittest,threading
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/p) for p in ('de-client/resident','de-server/pilot','de-server/sales','de-server/resident')]
from turn_host import TurnHost
from pilot_model import Mailbox
from directory_store import DEFAULT,revision_digest

class Peer:
    def __init__(self):self.box=Mailbox(online=True)
    def request(self,q,timeout):
        if q['op']=='model_take':return self.box.take()
        if q['op']=='model_finish':return self.box.finish(q)
        raise ValueError('BAD_OP')
    def ask(self,mid,text):
        self.box.admit(mid,text)
        messages=[dict(role='system',content='fixed'),dict(role='user',content=text)]
        return self.box.publish(dict(model='deployment-chat',stream=True,origin=mid,messages=messages))

class HostTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT/'dist');self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name);self.peer=Peer()
        self.record=dict(profile=DEFAULT,digest=revision_digest(DEFAULT))

    def test_paused_and_expired_no_request(self):
        with TurnHost(self.peer,self.folder,self.record) as host:
            host.resume(time.time()+60)
            host.pause()
            with self.assertRaisesRegex(ValueError,'REVOKED'):host.respond({})
            with self.assertRaisesRegex(ValueError,'EXPIRED'):host.resume(time.time()-1)
            self.assertEqual(host.bridge.used(),0)

    def test_wrong_binding(self):
        with self.assertRaisesRegex(ValueError,'CONFIG_DRIFT'):
            TurnHost(self.peer,self.folder,self.record|{'digest':'changed'})

    def test_real_mailbox_replay(self):
        calls=[]
        with TurnHost(self.peer,self.folder,self.record) as host:
            host.bridge._infer=lambda mid,rows:calls.append((mid,rows[-1]['content'])) or '收到'
            host.resume(time.time()+40)
            result,finish=self.peer.ask('m-first','收到请回答')
            self.assertEqual((result['content'],finish),('收到','stop'))
            self.assertEqual(calls,[('m-first','收到请回答')])
            with self.assertRaises(ValueError):self.peer.ask('m-first','收到请回答')
            self.assertEqual(host.last_error,'DUPLICATE_ORIGIN')
            self.assertEqual(len(calls),1)

    def test_pause_during_budget_reservation(self):
        entered=threading.Event();release=threading.Event()
        def delayed(*args):entered.set();release.wait(4);return '不能发布'
        with TurnHost(self.peer,self.folder,self.record) as host,ThreadPoolExecutor(1) as pool:
            host.bridge._infer=delayed;host.resume(time.time()+40)
            f=pool.submit(self.peer.ask,'m-busy','不能发布')
            self.assertTrue(entered.wait(2));host.pause();release.set()
            with self.assertRaises(ValueError):f.result(5)
            self.assertFalse(self.peer.box.outcomes)

if __name__=='__main__':unittest.main()
