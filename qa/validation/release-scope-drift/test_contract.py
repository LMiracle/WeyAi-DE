import importlib.util,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'));from ledger import Refused,key,canon
import retained_scope as scope
p=ROOT/'qa/validation/release-offline-trial/test_contract.py';spec=importlib.util.spec_from_file_location('release_fixture',p);fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
class Drift(unittest.TestCase):
    def setUp(self):
        f=self.f=fixture.Operator();f.setUp();self.addCleanup(f.doCleanups);self.pin=f.approved_scope=fixture.H('content A');self.live=self.pin;self.block=False
        def read():
            if self.block:raise Refused('LOCAL_OBSERVER_UNCONFIRMED')
            return self.live
        f.read_scope_pin=read;f.mount();f.act(fixture.pub,'approve',f.d)
    def state(self):return self.f.act(fixture.viewer,'review')['phase']
    def drift(self):
        self.live=fixture.H('content B');self.assertRaisesRegex(Refused,'RETAINED_SCOPE_CHANGED',self.f.act,fixture.dep,'deploy',self.f.d)
    def test_second_row_content_not_just_id(self):
        f=self.f;r=dict(format='de-local-observer/2',**{k:f.man[k] for k in ('decision','target','profile','memory')},generation=1,baseline=f.items[0]);src=dict(decision=r['decision'],target=r['target'],items=f.items);info=dict(profile=r['profile'],memory=r['memory'],items=f.items,business_ids=[i['row'] for i in f.items]);h=[fixture.H('row1'),fixture.H('row2')];a=scope.seal(r,src,info|dict(business_rows_sha256=h),fixture.H('authority'));b=scope.seal(r,src,info|dict(business_rows_sha256=[h[0],fixture.H('new due')]),fixture.H('authority'));self.assertNotEqual(a['scope_sha256'],b['scope_sha256']);self.assertEqual(set(a),{'format','registration_sha256','scope_sha256','count','activation_allowed'})
    def test_confirmed_drift_consumes_old_approval_not_dispatch(self):
        self.drift();self.assertEqual(self.state(),'scope_changed');self.assertEqual(self.f.calls,[]);self.assertFalse((self.f.lane/'program-trial.sqlite').exists())
    def test_revert_or_cold_reopen_never_resurrects_old_decision(self):
        self.drift();f=self.f;self.live=self.pin;f.mount();self.assertRaisesRegex(Refused,'NEW_DECISION_REQUIRED',f.act,fixture.pub,'approve',f.d);self.assertRaisesRegex(Refused,'NEW_DECISION_REQUIRED',f.act,fixture.dep,'deploy',f.d);self.assertEqual(f.calls,[])
    def test_new_decision_needs_new_publisher_approval(self):
        self.drift();f=self.f;old=f.d;f.man=f.man|dict(decision='another-decision');f.approved_scope=self.live;f.mount();self.assertNotEqual(f.d,old);self.assertEqual(self.state(),'preview');self.assertRaisesRegex(Refused,'STALE',f.act,fixture.dep,'deploy',old);self.assertRaisesRegex(Refused,'NOT_APPROVED',f.act,fixture.dep,'deploy',f.d);self.assertEqual(f.act(fixture.pub,'approve',f.d)['phase'],'approved');self.assertEqual(f.calls,[])
    def test_unavailable_is_not_positive_scope_drift(self):
        self.block=True;self.assertRaisesRegex(Refused,'LOCAL_OBSERVER_UNCONFIRMED',self.f.act,fixture.dep,'deploy',self.f.d);self.assertEqual(self.state(),'approved');self.assertEqual(self.f.calls,[])
    def test_pending_decision_never_retired_as_undispatched(self):
        f=self.f
        with f.l.tx() as c:c.execute("UPDATE offline_trials SET phase='pending_reconcile',deployer=? WHERE digest=?",(fixture.dep.actor,f.d))
        self.drift();self.assertEqual(self.state(),'pending_reconcile');self.assertEqual(f.calls,[])
    def test_non_deployer_cannot_lapse_an_approval(self):
        self.live=fixture.H('drift');self.assertRaisesRegex(Refused,'FORBIDDEN',self.f.act,fixture.viewer,'deploy',self.f.d);self.assertEqual(self.state(),'approved')
if __name__=='__main__':unittest.main()
