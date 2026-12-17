import unittest,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/tenant'))
from fleet16 import Fleet
class Scope(unittest.TestCase):
 def test_model(self):
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/'fleet.db';f=Fleet(path,['http://worker:8080'])
        key=f.reserve('alpha','alice',dict(name='Lin',role='Sales'))
        f.change('alpha',key,'pending','running')
        with self.assertRaisesRegex(ValueError,'NOT_FOUND'): f.model('beta',key,'pending')
        self.assertEqual(f.list('alpha')[0]['modelGrant'],'granted')
        f.model('alpha',key,'pending')
        with self.assertRaisesRegex(ValueError,'STALE'): f.model('alpha',key,'granted')
        f.model('alpha',key,'revoked')
        slot=Fleet(path,[]).get('alpha',key)
        self.assertEqual((slot['status'],slot['modelGrant']),('paused','revoked'))
        f.model('alpha',key,'granted');self.assertEqual(f.get('alpha',key)['status'],'paused')
 def test_scope(self):
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/'fleet.db';f=Fleet(path,['http://worker:8080']);a=f.reserve('alpha','alice',{'name':'陈','role':'销售','limit':20})
        self.assertEqual(f.list('beta'),[])
        with self.assertRaisesRegex(ValueError,'NOT_FOUND'):f.get('beta',a)
        with self.assertRaisesRegex(ValueError,'NO_CAPACITY'):f.reserve('beta','bob',{'name':'陈','role':'销售'})
        f=Fleet(path,['http://worker:8080']);self.assertEqual(f.get('alpha',a)['status'],'pending')
        with self.assertRaisesRegex(ValueError,'STALE'):f.change('alpha',a,'running','retired')
        f.change('alpha',a,'pending','running');self.assertEqual(f.get('alpha',a)['status'],'running')
        with self.assertRaisesRegex(ValueError,'NOT_FOUND'):f.change('beta',a,'running','paused')
        self.assertEqual(f.get('alpha',a)['status'],'running')
        self.assertNotIn('url',f.list('alpha')[0]);self.assertNotIn('profile',f.list('alpha')[0])
if __name__=='__main__':unittest.main()
