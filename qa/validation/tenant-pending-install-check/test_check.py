"""Historical install status checks: real tenant HTTP + SQLite, an inert controlled receiver."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent/'tenant-profile'));import test_onboarding as fx
class Checks(unittest.TestCase):
    def setUp(self):
        f=self.f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);f.authorize();f.d.deploy('admin','alpha','emp',f.pin);f.s.save('admin','alpha','emp',1,f.profile|dict(name='second'));self.pin=f.s.freeze('admin','alpha','emp',2)['digest'];f.d.authorize('admin','alpha','emp',self.pin);f.p.bad_read=True;self.assertEqual(f.req(f.route+'/deploy',dict(digest=self.pin))[0],409);f.p.bad_read=False;f.s.resource('alpha','host','next','下一主机');f.s.save('admin','alpha','emp',2,f.profile|dict(host='next',name='draft-three'));self.body=dict(revision=2,digest=self.pin);self.ops=list(f.p.ops)
    def check(self,body=None):return self.f.req(self.f.route+'/install-check',self.body if body is None else body)
    def state(self):
        with self.f.s.tx() as db:
            return tuple(db.execute("SELECT state,observed FROM profile_jobs WHERE org='alpha' AND employee='emp' AND rev=2").fetchone())
    def test_exact_original_read_only_and_cached_reopen(self):
        f=self.f;d=f.req(f.route)[1]['delivery'];self.assertEqual(d['pending_check'],self.body);t=f.p.facts['target'];self.assertEqual(t['host'],'target');seen=[];orig=f.p.call
        def observe(op,target,rev,pin,**kw):seen.append((op,target,rev,pin,kw));return orig(op,target,rev,pin,**kw)
        with patch.object(f.p,'call',side_effect=observe),patch.object(f.d,'_sign',side_effect=AssertionError('no signing')):
            self.assertEqual(self.check(),(200,{'revision':2,'digest':self.pin,'state':'config_installed'}));self.assertEqual(self.check()[0],200)
        self.assertEqual(seen,[('inspect',t,2,self.pin,{})]);self.assertEqual(f.p.ops,self.ops+['inspect']);state,data=self.state();self.assertEqual(state,'config_installed');self.assertEqual(json.loads(data),f.p.facts);detail=f.req(f.route)[1];self.assertEqual((detail['revision'],detail['profile']['host'],detail['digest']),(3,'next',None));self.assertEqual((detail['delivery']['last_confirmed']['revision'],detail['delivery']['pending_check']),(2,None))
    def test_wrong_or_extra_target_parameters_never_probe(self):
        for body in (self.body|dict(target='override'),dict(revision=True,digest=self.pin),dict(revision=2,digest='0'*64),dict(revision=1,digest=self.f.pin)):
            self.assertIn(self.check(body)[0],(400,409))
        self.assertEqual(self.f.p.ops,self.ops);self.assertEqual(self.state(),('pending_reconcile',None))
    def test_wrong_or_lost_target_read_keeps_pending_no_fallback(self):
        for err in ('bad','timeout'):
            with patch.object(self.f.p,'call',side_effect=(TimeoutError() if err=='timeout' else lambda *a,**k:{'secret':'not-public'})):
                s,v=self.check();self.assertIn(s,(409,503));self.assertNotIn('not-public',json.dumps(v));self.assertEqual(self.state(),('pending_reconcile',None))
        self.assertEqual(self.f.p.ops,self.ops)
    def test_missing_original_anchor_or_rebound_target_blocks_before_transport(self):
        f=self.f
        with f.s.tx(True) as db:db.execute("UPDATE profile_targets SET username='other-seat' WHERE org='alpha' AND employee='emp'")
        self.assertIsNone(f.req(f.route)[1]['delivery']['pending_check']);self.assertEqual(self.check()[0],409)
        with f.s.tx(True) as db:db.execute("UPDATE profile_targets SET username='seatuser'");db.execute('DELETE FROM profile_check_anchors WHERE rev=2')
        self.assertIsNone(f.req(f.route)[1]['delivery']['pending_check']);self.assertEqual(self.check()[0],409);self.assertEqual(f.p.ops,self.ops)
    def test_viewer_foreign_tenant_and_disabled_original_resource_denied(self):
        f=self.f;f.s.provision('beta','企业乙','workspace-b','other');self.assertEqual(f.req('/api/tenants/beta/employees/emp/install-check',self.body)[0],404);f.s.grant('alpha','admin','viewer');self.assertIsNone(f.req(f.route)[1]['delivery']['pending_check']);self.assertEqual(self.check()[0],403);f.s.grant('alpha','admin','admin');f.s.resource('alpha','host','target','旧主机',False);self.assertIsNone(f.req(f.route)[1]['delivery']['pending_check']);self.assertEqual(self.check()[0],409);self.assertEqual(f.p.ops,self.ops)
    def test_admin_revoked_or_newer_dispatch_during_read_cannot_commit(self):
        f=self.f
        def revoked(*a,**kw):f.s.grant('alpha','admin','viewer');return f.p.facts
        with patch.object(f.p,'call',side_effect=revoked):self.assertEqual(self.check()[0],403)
        self.assertEqual(self.state(),('pending_reconcile',None));f.s.grant('alpha','admin','admin')
        def superseded(*a,**kw):
            with f.s.tx(True) as db:db.execute("INSERT INTO profile_jobs VALUES('alpha','emp',3,?,'pending_reconcile',NULL)",('c'*64,))
            return f.p.facts
        with patch.object(f.p,'call',side_effect=superseded):self.assertEqual(self.check()[0],409)
        self.assertEqual(self.state(),('pending_reconcile',None))
if __name__=='__main__':unittest.main()
