"""One user confirmation; pairing claims are durable and scoped. Synthetic target contracts."""
import json,sys,unittest
from pathlib import Path
from threading import Event, Thread
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import test_onboarding as fixture
from runtime_gate import RuntimeGate
from store import Problem

class PairFlow(unittest.TestCase):
    def setUp(self):
        self.f=f=fixture.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);self.g=f.g;self.attempts=[];self.mode='ok';self.hook=lambda:None
        raw=f.p.call
        def call(op,t,rev,pin,**fields):
            if op not in ('pair','pair_status'):return raw(op,t,rev,pin,**fields)
            self.attempts.append((op,fields));q=fields['ticket'];f.p.ops.append(op);self.hook()
            if self.mode=='lost':raise Problem(503,'WSL_RECEIVER_UNAVAILABLE')
            if self.mode=='down':raise Problem(409,'PAIR_BROKER_NOT_READY')
            a=dict(format='de-paired/1',target=t,owner='owner',revision=rev,digest=pin,request_id=q['request_id'],computer='comp-A',room='dm-A')
            if self.mode=='foreign':a['owner']='different'
            if self.mode=='extra':a['deviceToken']='do-not-persist'
            return a
        f.p.call=call
    def allow(self):return self.g.pairing.allow('admin','alpha','emp',self.f.pin,'http://127.0.0.1:18490')
    def detail(self):return self.f.req(self.f.route)[1]
    def test_one_click_pairs_then_installs_and_starts(self):
        self.f.authorize();self.allow();self.assertEqual(self.detail()['activation'],'pair_available');self.assertEqual(self.f.send()[0],202);self.assertEqual(self.f.send()[0],202)
        self.assertEqual(self.f.p.ops,['authorize','pair','apply','inspect','activate']);q=self.attempts[0][1]['ticket'];self.assertEqual(q['owner'],'owner');self.assertEqual(q['format'],'de-pair/1');self.assertNotIn('deviceToken',str(self.detail()))
    def test_ambiguous_pair_checks_original_without_installing(self):
        f=self.f;f.authorize();self.allow();self.mode='lost';self.assertEqual(f.send()[0],409);self.assertEqual(self.detail()['activation'],'pair_pending');self.assertEqual(f.send()[0],409)
        with self.assertRaisesRegex(Problem,'PAIR_CONTROLLED'):self.g.prepare('admin','alpha','emp',f.pin,'manual','room','https://example.invalid')
        self.assertEqual(f.req(f.route+'/deploy',{'digest':f.pin})[0],409)
        self.mode='ok';self.assertEqual(f.req(f.route+'/pair-check',{'digest':f.pin})[0],200)
        self.assertEqual([op for op,_ in self.attempts],['pair','pair_status']);q1,q2=[a['ticket'] for _,a in self.attempts];self.assertEqual(q1['request_id'],q2['request_id']);self.assertEqual(q2['format'],'de-pair-status/1');self.assertEqual(f.p.ops,['authorize','pair','pair_status']);self.assertEqual(self.detail()['activation'],'prepared');self.assertEqual(f.send()[0],202)
    def test_unresolved_pair_pins_draft_until_read_only_recovery(self):
        f=self.f;f.authorize();self.allow();self.mode='lost';self.assertEqual(f.send()[0],409)
        with self.assertRaisesRegex(Problem,'PAIR_RECONCILE_REQUIRED'):
            f.s.save('admin','alpha','emp',1,f.profile|{'name':'other'})
        self.assertEqual(f.s.detail('admin','alpha','emp')['revision'],1)
        self.mode='ok';self.assertEqual(f.req(f.route+'/pair-check',{'digest':f.pin})[0],200)
        self.assertEqual(f.s.save('admin','alpha','emp',1,f.profile|{'name':'other'})['revision'],2)

    def test_bad_receipt_is_not_public_and_not_registered(self):
        f=self.f;f.authorize();self.allow();self.mode='extra';r=f.send();self.assertEqual(r,(409,{'error':'PAIR_RECONCILE_REQUIRED'}));self.assertNotIn('do-not-persist',str(self.detail()));self.mode='foreign';self.assertEqual(f.req(f.route+'/pair-check',{'digest':f.pin})[0],409)
        with f.s.tx() as db:self.assertEqual(db.execute('SELECT count(*) FROM runtime_entries').fetchone()[0],0)
    def test_revocation_between_dispatch_and_receipt_prevents_publication(self):
        f=self.f;f.authorize();self.allow();self.hook=lambda:f.s.grant('alpha','admin','viewer');self.assertEqual(f.send()[0],403)
        with f.s.tx() as db:self.assertEqual(db.execute('SELECT count(*) FROM runtime_entries').fetchone()[0],0)
        self.assertEqual(f.p.ops,['authorize','pair'])
    def test_peer_not_connected_allows_explicit_later_request_only(self):
        f=self.f;f.authorize();self.allow();self.mode='down';self.assertEqual(f.send(),(409,{'error':'PAIR_BROKER_NOT_READY'}));self.assertEqual(self.detail()['activation'],'pair_available');self.mode='ok';self.assertEqual(f.send()[0],202)
    def test_requires_authorized_unpaired_seat_and_fixed_owner(self):
        f=self.f
        with self.assertRaisesRegex(Problem,'TARGET_AUTH_REQUIRED'):self.allow()
        f.authorize();self.assertEqual(f.req(f.route+'/onboard',dict(digest=f.pin,owner='other'))[0],400)
        self.allow();self.allow()
        with self.assertRaisesRegex(Problem,'PAIR_POLICY_CHANGED'):self.g.pairing.allow('admin','alpha','emp',f.pin,'https://different.invalid')
        self.assertEqual(f.req(f.route+'/onboard',dict(digest='1'*64))[0],409);self.assertEqual(f.p.ops,['authorize'])
        f.s.grant('alpha','admin','viewer');self.assertEqual(f.send()[0],403);self.assertEqual(f.p.ops,['authorize'])
    def test_overlapping_click_does_not_dispatch_second_pair(self):
        f=self.f;f.authorize();self.allow();entered,release=Event(),Event()
        def hold():entered.set();self.assertTrue(release.wait(6))
        self.hook=hold;answer=[]
        th=Thread(target=lambda:answer.append(self.g.onboard('admin','alpha','emp',seen=f.pin)))
        th.start()
        try:
            self.assertTrue(entered.wait(4));self.assertEqual(f.send(),(409,{'error':'PAIR_RECONCILE_REQUIRED'}))
        finally:release.set();th.join(8)
        self.assertEqual(answer,[dict(state='start_requested',digest=f.pin)]);self.assertEqual(f.p.ops.count('pair'),1)
if __name__=='__main__':unittest.main()
