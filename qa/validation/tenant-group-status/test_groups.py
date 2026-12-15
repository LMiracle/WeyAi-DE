"""Public local employee detail; no actual IM service and no group sends."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent/'tenant-profile'));import test_onboarding as fx
class Groups(unittest.TestCase):
    def setUp(self):
        f=self.f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups)
        for g in ['shared','field']:f.s.resource('alpha','group',g,g)
    def read(self):
        f=self.f;code,data=f.req(f.route);self.assertEqual(code,200);return data['group_status']
    def configure(self):
        f=self.f;f.s.save('admin','alpha','emp',1,f.profile|{'groups':['shared','field']})
    def install(self):
        self.configure();f=self.f;pin=f.s.freeze('admin','alpha','emp',2)['digest'];f.d.authorize('admin','alpha','emp',pin);f.g.prepare('admin','alpha','emp',pin,'d','r','http://127.0.0.1:18181');f.d.deploy('admin','alpha','emp',pin);return pin
    def test_projection_tracks_saved_frozen_and_installed_without_execution(self):
        f=self.f;self.assertEqual(self.read()['groups'],[]);self.configure();expect=[dict(id=g,directory_state='enabled',work_state='unverified') for g in ('shared','field')];self.assertEqual(self.read(),dict(revision=2,configuration='draft',groups=expect));pin=f.s.freeze('admin','alpha','emp',2)['digest'];f.d.authorize('admin','alpha','emp',pin);self.assertEqual(self.read()['configuration'],'frozen');f.d.deploy('admin','alpha','emp',pin);ops=f.p.ops.copy();before=f.s.path.read_bytes();self.assertEqual(self.read(),dict(revision=2,configuration='installation_confirmed',groups=expect));self.assertEqual(f.s.path.read_bytes(),before);self.assertEqual(f.p.ops,ops)
    def test_direct_heartbeat_and_user_supplied_claim_are_not_group_receipts(self):
        f=self.f;pin=self.install();good=dict(im_online=True,heartbeat=True,tenant='alpha',workspace='team',employee='emp',room='r',computer='d',revision=2,digest=pin)
        with patch.object(f.p,'call',return_value=good):self.assertTrue(f.req(f.route+'/presence/'+pin)[1]['chat_available'])
        self.assertIsNotNone(f.req(f.route)[1]['last_heartbeat_check_at']);self.assertTrue(all(i['work_state']=='unverified' for i in self.read()['groups']));ops=f.p.ops.copy();self.assertEqual(f.req(f.route+'/activate',{'digest':pin}),(409,{'error':'TEXT_ONLY_PROFILE_REQUIRED'}));self.assertEqual(f.req(f.route,{'revision':2,'profile':f.profile,'group_status':{'work_state':'verified'}})[0],400);self.assertEqual(f.p.ops,ops)
    def test_new_revision_disabled_and_missing_groups_are_not_installed_or_verified(self):
        f=self.f;self.install();f.s.save('admin','alpha','emp',2,f.profile|dict(groups=['field','shared'],name='new'));f.s.resource('alpha','group','shared','已停用',False)
        with f.s.tx(True) as db:db.execute("DELETE FROM directory WHERE org='alpha' AND kind='group' AND id='field'")
        p=self.read();self.assertEqual((p['revision'],p['configuration']),(3,'draft'));self.assertEqual([(r['id'],r['directory_state'],r['work_state']) for r in p['groups']],[('field','missing','unverified'),('shared','disabled','unverified')]);self.assertEqual(f.req(f.route)[1]['delivery']['last_confirmed']['revision'],2)
    def test_damaged_receipt_does_not_mark_group_config_installed(self):
        f=self.f;self.install();
        with f.s.tx(True) as db:db.execute("UPDATE profile_jobs SET observed='{}' WHERE rev=2")
        self.assertEqual(self.read()['configuration'],'frozen');self.assertEqual(f.req(f.route)[1]['delivery']['record_state'],'invalid')
    def test_viewer_reads_only_own_tenant_even_when_ids_match(self):
        f=self.f;self.install();f.s.provision('beta','乙','team-b','other');f.s.resource('beta','host','target','乙主机');f.s.resource('beta','owner','owner','乙负责人');f.s.resource('beta','group','shared','乙群');f.s.save('other','beta','emp',0,f.profile|dict(groups=['shared']));f.s.grant('alpha','admin','viewer');self.assertEqual(self.read()['configuration'],'installation_confirmed');r=f.route.replace('alpha','beta');self.assertEqual(f.req(r)[0],404);f.s.grant('beta','admin','viewer');self.assertEqual(f.req(r)[1]['group_status'],dict(revision=1,configuration='draft',groups=[dict(id='shared',directory_state='enabled',work_state='unverified')]))
if __name__=='__main__':unittest.main()
