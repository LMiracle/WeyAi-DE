import hashlib,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/tenant'))
from org16 import Org
from bridge16 import DirectoryBridge

class Sync(unittest.TestCase):
    def test_revocation(self):
        with tempfile.TemporaryDirectory() as d:
            org=Org(Path(d)/'org.db','root'); bridge=DirectoryBridge(org)
            call=org.dispatch
            a,b=[call('root','createTenant',dict(name=x,adminName='主管')) for x in '甲乙']
            dep=call(a['token'],'createDepartment',dict(name='销售'))
            m=call(a['token'],'createMember',dict(name='陈',department=dep['id']))
            snap=bridge.snapshot(a['id']);person=snap['members'][0]
            self.assertEqual(person['credentialHash'],hashlib.sha256(m['token'].encode()).hexdigest())
            self.assertNotIn('credentialHash',str(call(a['token'],'state',{})))
            self.assertEqual(bridge.snapshot(b['id'])['members'],[])
            call('root','setTenant',dict(id=a['id'],active=False))
            bridge.ack(snap);self.assertIn(a['id'],bridge.pending())
            bridge=DirectoryBridge(Org(Path(d)/'org.db','root'))
            revoked=bridge.snapshot(a['id']);self.assertFalse(revoked['members'][0]['active'])
            self.assertNotIn('credentialHash',revoked['members'][0]);bridge.ack(revoked)
            self.assertEqual(bridge.pending(),[b['id']])
if __name__=='__main__':unittest.main()
