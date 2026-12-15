import hashlib, json, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'))
from ledger import Ledger, Principal, Refused

def h(s):return hashlib.sha256(s.encode()).hexdigest()
A=Principal('A','A-review','publisher'); B=Principal('B','B-review','publisher'); D=Principal('A','A-deploy','deployer'); M=Principal('A','member','viewer')
BODY={'format':'de-release/1','target':{'tenant':'A','employee':'A-sales','host':'A-test-linux','instance':'inst-sales-01','im':'fixture-im-sales'},'binding':'docker-local:'+h('device1'),'route':'A-sales/chat','config_revision':2,'config_approval':h('config'),'runtime_sha256':h('zip1'),'employee_sha256':h('zip2'),'runtime_root':h('root1'),'employee_root':h('root2'),'runtime_manifest':h('manifest1'),'employee_manifest':h('manifest2'),'runtime_files':{'exe':h('runtime')},'employee_files':{'employee.py':h('employee'),'engine.py':h('engine')},'cli_version':'0.2.3-alpha.3'}
class Gates(unittest.TestCase):
 def setUp(self):
    self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent);self.addCleanup(self.temp.cleanup);self.path=Path(self.temp.name)/'gate.db';self.l=Ledger(self.path);self.l.enroll(BODY['target'],BODY['binding']);self.r=self.l.stage(BODY)
 def test_no_dispatch_before_approval(self):
    with self.assertRaisesRegex(Refused,'NOT_APPROVED'):self.l.reserve(D,'A-sales',self.r)
    self.assertIsNone(self.l.view(D,'A-sales')['deployment'])
 def test_tenant_role_digest(self):
    for actor,code in [(M,'FORBIDDEN'),(B,'NOT_FOUND')]:
        with self.assertRaisesRegex(Refused,code):self.l.approve(actor,'A-sales',self.r)
    with self.assertRaisesRegex(Refused,'STALE'):self.l.approve(A,'A-sales',h('wrong'))
    self.assertIsNone(self.l.view(A,'A-sales')['approved_by'])
 def test_new_candidate_invalidates_seen_digest(self):
    other=self.l.stage(dict(BODY,employee_sha256=h('changed')));self.assertNotEqual(other,self.r)
    with self.assertRaisesRegex(Refused,'STALE'):self.l.approve(A,'A-sales',self.r)
    with self.assertRaisesRegex(Refused,'HOST_BINDING'):self.l.stage(dict(BODY,binding='docker-local:'+h('wrong')))
 def test_repeat_after_lost_ack_is_read_only(self):
    self.l.approve(A,'A-sales',self.r);self.l.approve(A,'A-sales',self.r)
    self.assertEqual(self.l.reserve(D,'A-sales',self.r),'send');self.assertEqual(Ledger(self.path).reserve(D,'A-sales',self.r),'inspect');self.assertEqual(self.l.view(D,'A-sales')['deployment'],'pending_reconcile')
    with self.assertRaisesRegex(Refused,'TARGET_RECEIPT'):self.l.record(D,'A-sales',self.r,{'im_online':True})
    self.assertEqual(self.l.view(A,'A-sales')['deployment'],'pending_reconcile')
 def test_no_replacement_while_dispatch_is_unresolved(self):
    self.l.approve(A,'A-sales',self.r);self.l.reserve(D,'A-sales',self.r)
    with self.assertRaisesRegex(Refused,'DEPLOYMENT_EXISTS'):self.l.stage(dict(BODY,employee_sha256=h('other')))
if __name__=='__main__':unittest.main()
