from pathlib import Path
import sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/p) for p in ('de-client/resident','de-server/resident')]
from directory_store import Directory,DEFAULT
from resident_capability import validate

class WorkspaceTest(unittest.TestCase):
    def test_no_business_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Directory(Path(tmp)/'data.db',lambda op,r:dict(status='running',device='demo',digest=r['digest']),validate)
            state=d('state',{})
            self.assertFalse({'region','skill','csv','table'} & (set(state)|set(state['profile'])))
            p=DEFAULT|{'role':'设备工程师'}
            s=d('save',dict(profile=p,revision=state['revision']))
            self.assertEqual(d('onboard',dict(revision=s['revision']))['status'],'running')
    def test_files(self):
        from resident_capability import Workspace,answer
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);w=Workspace(base/'files');calls=[]
            for name,data in [('图纸.bin',bytes(range(256))),('订单.csv','编号,重量\n甲,21'.encode()),('交接.txt','班次三'.encode())]:
                w.write(name,data);self.assertEqual(w.read(name),data)
            for n in ('../requests.sqlite','C:/outside','a:stream'):
                with self.assertRaises(ValueError):w.write(n,b'test')
            answer(DEFAULT,'比较订单.csv和交接.txt',[],lambda m:calls.append(m) or 'ok',w)
            self.assertIn('班次三',str(calls));self.assertIn('甲,21',str(calls))
            self.assertFalse((base/'requests.sqlite').exists())

if __name__=='__main__':unittest.main()
