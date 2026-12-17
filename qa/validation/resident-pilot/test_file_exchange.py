import base64,tempfile,unittest
from pathlib import Path
from test_turn_host import TurnHost,Peer,DEFAULT,revision_digest
from file_exchange import Exchange

class ExchangeTests(unittest.TestCase):
    def test_scope_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/'employee';folder.mkdir()
            rec=dict(profile=DEFAULT,digest=revision_digest(DEFAULT))
            a=dict(id='a-1',name='经营.xlsx',data=base64.b64encode(b'first').decode())
            b=dict(a,id='a-2',data=base64.b64encode(b'second').decode())
            with TurnHost(Peer(),folder,rec) as h:
                x=Exchange(h);one=x.receive('m-1',[a]);two=x.receive('m-2',[b]);self.assertNotEqual(one,two)
                self.assertEqual(h.workspace.read(one[0]),b'first')
                for bad in ['../bad','a/b','C:xxx','CON','x\\file']:
                    with self.assertRaises(ValueError):x.receive('m-x',[dict(a,name=bad,id='a-x')])
                self.assertEqual(x.context('m-1'),one)
                with self.assertRaises(ValueError):x.receive('m-3',[a])
                with self.assertRaises(ValueError):x.reserve('m-2',one[0])
                h.workspace.write('report.xlsx',b'output');x.reserve('m-2','report.xlsx')
            with TurnHost(Peer(),folder,rec) as h:
                x=Exchange(h);self.assertEqual(x.receive('m-1',[a]),one)
                with self.assertRaises(ValueError):x.reserve('m-2','report.xlsx')
                self.assertNotIn('report.xlsx',x.context(None))
                x.confirm('m-2','m-result');self.assertIn('report.xlsx',x.context('m-result'))
                self.assertEqual(len(list(h.workspace.names())),3)
            h.remove_workspace();self.assertFalse(folder.exists())
if __name__=='__main__':unittest.main()
