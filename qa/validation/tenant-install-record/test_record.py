"""Current draft versus historical installation, with real HTTP, signer and SQLite, inert target."""
from pathlib import Path
import json,sys,unittest
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent/'tenant-profile'));import test_onboarding as fx
class Records(unittest.TestCase):
    def setUp(self):
        self.f=f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups)
    def detail(self):
        s,v=self.f.req(self.f.route);self.assertEqual(s,200);return v['delivery']
    def install(self):
        f=self.f;f.authorize();v=f.d.deploy('admin','alpha','emp',f.pin);self.assertEqual(v['config_sha256'],f.pin);return v
    def new(self,host=None):
        f=self.f;f.s.save('admin','alpha','emp',1,f.profile|dict(name='新修订',host=host or 'target'))
    def test_unconfirmed_or_authorized_only_is_not_an_install(self):
        f=self.f;self.assertIsNone(self.detail()['last_confirmed']);f.authorize();d=self.detail();self.assertEqual(d['state'],'authorized');self.assertIsNone(d['last_confirmed']);self.assertIsNone(d['pending_revision'])
    def test_new_draft_on_another_host_preserves_original_compact_receipt(self):
        f=self.f;r=self.install();f.s.resource('alpha','host','next','另一主机');self.new('next');ops=list(f.p.ops);db=f.s.path.read_bytes();d=self.detail();self.assertEqual((d['state'],d['observed'],d['pending_revision']),('not_authorized',None,None));self.assertEqual(d['last_confirmed'],dict(revision=1,digest=f.pin,host='target',instance=r['target']['instance']));self.assertEqual(f.p.ops,ops);self.assertEqual(db,f.s.path.read_bytes())
    def test_unresolved_install_survives_another_draft_and_never_looks_current(self):
        f=self.f;self.install();self.new();pin=f.s.freeze('admin','alpha','emp',2)['digest'];f.d.authorize('admin','alpha','emp',pin);f.p.bad_read=True;self.assertEqual(f.req(f.route+'/deploy',{'digest':pin})[0],409);ops=list(f.p.ops);f.s.save('admin','alpha','emp',2,f.profile|dict(name='草稿三'));d=self.detail();self.assertEqual((d['state'],d['pending_revision'],d['last_confirmed']['revision']),('not_authorized',2,1));self.assertEqual(f.p.ops,ops)
    def test_latest_successful_read_replaces_old_summary(self):
        f=self.f;self.install();self.new();p=f.s.freeze('admin','alpha','emp',2)['digest'];f.d.authorize('admin','alpha','emp',p);f.d.deploy('admin','alpha','emp',p);d=self.detail();self.assertEqual((d['last_confirmed']['digest'],d['last_confirmed']['revision'],d['pending_revision']),(p,2,None))
    def test_invalid_stored_receipt_not_published_as_success_or_fallback(self):
        f=self.f;self.install();self.new();p=f.s.freeze('admin','alpha','emp',2)['digest'];f.d.authorize('admin','alpha','emp',p);r=f.d.deploy('admin','alpha','emp',p);r['target']['tenant']='foreign-secret-marker';
        with f.s.tx(True) as db:db.execute('UPDATE profile_jobs SET observed=? WHERE org=? AND employee=? AND rev=?',(json.dumps(r),'alpha','emp',2))
        d=self.detail();self.assertEqual((d['state'],d['record_state'],d['last_confirmed'],d['observed']),('receipt_invalid','invalid',None,None));self.assertNotIn('foreign-secret-marker',json.dumps(d))
    def test_same_employee_id_across_tenants_and_viewer_read(self):
        f=self.f;self.install();self.new();s=f.s;s.provision('beta','其他企业','other-ws','beta-admin');s.resource('beta','owner','owner','负责人');s.resource('beta','host','target','主机');s.save('beta-admin','beta','emp',0,f.profile);self.assertEqual(f.req('/api/tenants/beta/employees/emp')[0],404);s.grant('beta','admin','viewer');status,v=f.req('/api/tenants/beta/employees/emp');self.assertEqual(status,200);self.assertIsNone(v['delivery']['last_confirmed']);s.grant('alpha','admin','viewer');self.assertEqual(self.detail()['last_confirmed']['digest'],f.pin);self.assertEqual(f.req(f.route+'/deploy',{'digest':f.pin})[0],403)
if __name__=='__main__':unittest.main()
