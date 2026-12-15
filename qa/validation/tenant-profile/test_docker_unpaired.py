"""Delta only: unpaired Docker control gates; target adapter is synthetic, not a live IM."""
import sys,sqlite3
from pathlib import Path
import unittest
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import test_docker_control as dc
from store import Problem

class DockerUnpaired(unittest.TestCase):
    def setUp(self):
        self.c=c=dc.DockerRoute('test_selected_registered_host_resolves_to_pinned_docker_after_reopen');c.setUp();self.addCleanup(c.doCleanups);self.f=f=c.f;self.d=c.d;self.g=f.g;self.pair_volume='weyde-only-pair'
        c.register();raw=c.call;self.ops=[];self.fail_pair=False
        def call(op,t,rev,pin,**kw):
            self.ops.append(op)
            if op in ('pair','pair_status'):
                if self.fail_pair:raise Problem(503,'TARGET_IO')
                q=kw['ticket'];self.assertEqual(q['owner'],f.profile['owner']);self.assertEqual(t,q['target']);self.assertEqual(pin,q['digest']);self.assertRegex(kw['signature'],r'^[0-9a-f]{128}$');return dict(format='de-paired/1',target=t,revision=rev,digest=pin,owner=q['owner'],request_id=q['request_id'],computer='d',room='room')
            return raw(op,t,rev,pin,**kw)
        c.call=call
    def authorize(self,which=None):
        return self.d.authorize_docker('admin','alpha','emp',self.f.pin,dc.IMG,dc.RELAY,dc.BOOT,pair_volume=which or self.pair_volume)
    def allow(self):return self.g.pairing.allow('admin','alpha','emp',self.f.pin,'http://127.0.0.1:18181')
    def test_unpaired_binding_freezes_owner_and_excludes_secret_from_http(self):
        self.authorize();b=self.c.bindings[-1];self.assertEqual((b['pair_owner'],b['pair_volume']),('owner',self.pair_volume));self.assertNotIn('pair_volume',str(self.f.req(self.f.route)[1]));self.assertNotIn(self.pair_volume,str(self.f.req(self.f.route)[1]));self.assertEqual(self.ops,['authorize'])
        with self.assertRaisesRegex(Problem,'DOCKER_SEAT_REBIND'):self.authorize('different-grant')
    def test_prepaired_mode_still_rejects_pair_and_unpaired_cannot_manual_prepare(self):
        self.authorize()
        with self.assertRaisesRegex(Problem,'DOCKER_PAIR_REQUIRED'):self.f.prepare()
        self.assertEqual(self.f.req(self.f.route+'/deploy',{'digest':self.f.pin})[0],409);self.assertEqual(self.ops,['authorize'])
    def test_confirm_dispatches_one_pair_then_install_start_no_fallback(self):
        self.authorize();self.assertEqual(self.f.send()[0],409);self.allow();self.assertEqual(self.f.req(self.f.route)[1]['activation'],'pair_available');self.assertEqual(self.f.send()[0],202);self.assertEqual(self.f.send()[0],202);self.assertEqual(self.ops,['authorize','pair','apply','inspect','activate'])
    def test_lost_pair_result_read_only_recovers_without_second_device(self):
        self.authorize();self.allow();self.fail_pair=True;self.assertEqual(self.f.send()[0],409);self.assertEqual(self.f.send()[0],409);self.fail_pair=False;self.assertEqual(self.f.req(self.f.route+'/pair-check',dict(digest=self.f.pin))[0],200);self.assertEqual(self.ops,['authorize','pair','pair_status']);self.assertEqual(self.f.send()[0],202);self.assertEqual(self.ops.count('pair'),1)
    def test_grant_cannot_alias_boot_or_cross_tenant_volume(self):
        with self.assertRaises(Problem):self.authorize(dc.BOOT)
        self.authorize()
        f=self.f;f.s.provision('beta','其他企业','ws-b','admin');f.s.resource('beta','host','target','主机');f.s.resource('beta','owner','owner','负责人');f.s.save('admin','beta','emp',0,f.profile);pin=f.s.freeze('admin','beta','emp',1)['digest'];self.d.register_docker_host('admin','beta','target','desktop-linux',dc.ENGINE)
        for boot,pair in [('otherboot',self.pair_volume),(self.pair_volume,'othergrant'),('otherboot',dc.BOOT)]:
            with self.subTest(boot=boot,pair=pair),self.assertRaisesRegex(Problem,'DOCKER_RESOURCE_IN_USE'):self.d.authorize_docker('admin','beta','emp',pin,dc.IMG,'e'*64,boot,pair_volume=pair)
        self.assertEqual(self.ops,['authorize'])
    def test_old_prepaired_binding_never_acquires_pair_authority(self):
        self.c.authorize()
        with self.assertRaisesRegex(Problem,'DOCKER_PREPAIRED_REQUIRED'):self.allow()
        with self.assertRaisesRegex(Problem,'DOCKER_SEAT_REBIND'):self.authorize()
        self.assertEqual(self.ops,['authorize'])
if __name__=='__main__':unittest.main()
