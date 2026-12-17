from pathlib import Path
import sys, tempfile, unittest, time, threading
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'de-client/resident'))
from model_bridge import ModelBridge

class Budget(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT/'dist');self.addCleanup(tmp.cleanup)
        self.loc=Path(tmp.name)
        self.messages=[dict(role='system',content='员工'),dict(role='user',content='起草一条通知')]
        self.calls=[]

    def open(self,limit=2):
        b=ModelBridge(self.loc,'a'*64,'local',limit)
        self.addCleanup(b.close)
        b.activate(time.time()+60)
        return b

    def fake(self,mid,rows):
        self.calls.append(mid)
        return '通知'

    def test_reboot_and_boundaries(self):
        b=self.open(); b._infer=self.fake
        self.assertEqual(b.infer('m-one',self.messages),'通知')
        b.close()
        b=self.open(); b._infer=self.fake
        with self.assertRaisesRegex(ValueError,'DUPLICATE'):b.infer('m-one',self.messages)
        self.assertEqual(b.infer('m-two',self.messages),'通知')
        with self.assertRaisesRegex(ValueError,'LIMIT'):b.infer('m-three',self.messages)
        self.assertEqual(self.calls,['m-one','m-two'])
        with self.assertRaisesRegex(ValueError,'BINDING'):self.open(3)

    def test_timeout_no_replay(self):
        b=self.open()
        def fail(*_):raise TimeoutError()
        b._infer=fail
        with self.assertRaises(TimeoutError):b.infer('m-x',self.messages)
        b.close();again=self.open()
        self.assertEqual(again.used(),1)
        with self.assertRaisesRegex(ValueError,'DUPLICATE'):again.infer('m-x',self.messages)

    def test_pause_inflight(self):
        b=self.open();entered=threading.Event();release=threading.Event()
        def slow(*_):
            entered.set();release.wait(3);return '迟到'
        b._infer=slow
        with ThreadPoolExecutor(1) as pool:
            f=pool.submit(b.infer,'m-a',self.messages)
            self.assertTrue(entered.wait(2));b.pause();release.set()
            with self.assertRaisesRegex(ValueError,'REVOKED'):f.result(3)
        with self.assertRaisesRegex(ValueError,'REVOKED'):b.infer('m-b',self.messages)
        self.assertEqual(b.used(),1)

    def test_bad_messages_and_expiry(self):
        b=self.open();b._infer=self.fake
        with self.assertRaises(ValueError):b.infer('m-bad',[dict(role='tool',content='x')])
        with self.assertRaisesRegex(ValueError,'EXPIRED'):b.activate(time.time()-1)
        self.assertEqual(b.used(),0)

if __name__=='__main__':unittest.main()
