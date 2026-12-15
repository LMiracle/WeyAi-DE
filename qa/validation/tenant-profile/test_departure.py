"""Scoped departure control contract. All records/peers are disposable fixtures."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_activation import Activation
from store import Problem

class Departure(unittest.TestCase):
    def setUp(self):
        self.fixture=Activation('test_denials_before_dispatch');self.fixture.setUp();self.addCleanup(self.fixture.doCleanups);self.fixture.bind();self.f=self.fixture
        from tenant_departure import DepartureControl, CHECKS
        self.ctl=DepartureControl(self.f.d if hasattr(self.f,'d') else self.f.g.d);self.checks=CHECKS;self.ops=[];self.partial=False;self.lost=False;self.wire={}
        def call(op,t,rev,pin,**kw):
            self.ops.append(op);ticket=kw['ticket'];self.assertEqual(ticket['target'],t);self.assertEqual(ticket['digest'],pin);self.assertEqual(ticket['format'],{'retire':'de-retire/1','retire_status':'de-retire-status/1'}[op]);self.wire[op]=ticket
            if op=='retire' and self.lost:raise Problem(503,'TRANSPORT')
            return dict(state='pending_reconcile' if self.partial else 'departed',digest=pin,request_id=ticket['request_id'],checks={k:(not self.partial or k=='agent_stopped') for k in self.checks})
        self.f.peer.call=call
    def proof(self):return self.ctl.preview('admin','alpha','emp')['deployment']
    def retire(self,proof):return self.ctl.retire('admin','alpha','emp',dict(confirm=True,deployment=proof))
    def test_cancel_stale_and_roles_have_no_side_effect(self):
        p=self.proof();self.assertEqual(p['digest'],self.f.pin)
        for actor,payload in [('viewer',dict(confirm=True,deployment=p)),('other',dict(confirm=True,deployment=p)),('admin',dict(confirm=False,deployment=p)),('admin',dict(confirm=True,deployment=p|{'instance':'different'}))]:
            with self.assertRaises(Problem):self.ctl.retire(actor,'alpha','emp',payload)
        self.assertEqual(self.ops,[]);self.assertEqual(self.ctl.preview('admin','alpha','emp')['state'],'eligible')
    def test_clear_exact_deployment_block_replay_and_preserve_other_org(self):
        f=self.f;p=self.proof();out=self.retire(p);self.assertEqual(out['state'],'departed');self.assertEqual(self.retire(p),out);self.assertEqual(self.ops,['retire']);self.assertEqual(f.g.observe('admin','alpha','emp',seen=f.pin),{'im_online':None,'chat_available':False})
        with self.assertRaisesRegex(Problem,'DEPARTURE_FENCED'):f.activate()
        with self.assertRaisesRegex(Problem,'DEPARTURE_FENCED'):f.g.d.deploy('admin','alpha','emp',f.pin)
        f.s.provision('beta','乙','elsewhere','b');self.assertEqual(f.s.overview('b','beta')['employees'],[]);self.assertEqual(f.s.detail('admin','alpha','emp')['profile']['name'],'employee')
    def test_new_draft_does_not_retarget_departure_or_hide_installed_employee(self):
        f=self.f;p=self.proof();draft=f.s.detail('admin','alpha','emp');f.s.save('admin','alpha','emp',1,draft['profile']|{'name':'new draft'});self.assertEqual(self.proof(),p);self.retire(p)
        with self.assertRaisesRegex(Problem,'DEPARTURE_FENCED'):f.s.freeze('admin','alpha','emp',2)
        with self.assertRaisesRegex(Problem,'DEPARTURE_FENCED'):f.s.save('admin','alpha','emp',2,draft['profile'])

    def test_roster_shows_lifecycle_even_with_newer_draft(self):
        f=self.f
        def roster():return f.s.overview('admin','alpha')['employees'][0]
        self.assertEqual(roster().get('departure_state'),'none')
        p=self.proof(); draft=f.s.detail('admin','alpha','emp')['profile']
        f.s.save('admin','alpha','emp',1,draft|{'name':'renamed'})
        self.lost=True;self.retire(p)
        self.assertEqual((roster()['departure_state'],roster()['revision'],roster()['frozen']),('pending_reconcile',2,False))
        self.ctl.reconcile('admin','alpha','emp',p)
        self.assertEqual(roster()['departure_state'],'departed')

    def test_older_partial_readback_does_not_erase_confirmed_steps(self):
        p=self.proof(); self.partial=True; self.retire(p)
        def stale(op,t,rev,pin,**kw):return dict(state='pending_reconcile',digest=pin,request_id=kw['ticket']['request_id'],checks=dict.fromkeys(self.checks,False))
        self.f.peer.call=stale
        self.assertTrue(self.ctl.reconcile('admin','alpha','emp',p)['checks']['agent_stopped'])

    def test_receipt_cannot_claim_install_removed_before_workspace(self):
        p=self.proof()
        def inconsistent(op,t,rev,pin,**kw):return dict(state='pending_reconcile',digest=pin,request_id=kw['ticket']['request_id'],checks={k:k=='install_removed' for k in self.checks})
        self.f.peer.call=inconsistent
        self.assertFalse(any(self.retire(p)['checks'].values()))

    def test_invalid_receipt_never_marks_departed(self):
        p=self.proof();self.f.peer.call=lambda *a,**kw:dict(state='departed',digest=p['digest'],request_id=kw['ticket']['request_id'],checks={n:(1 if n=='device_revoked' else True) for n in self.checks});out=self.retire(p);self.assertEqual(out['state'],'pending_reconcile');self.assertFalse(any(out['checks'].values()))

    def test_partial_lost_ack_only_readback(self):
        p=self.proof();self.lost=True;out=self.retire(p);self.assertEqual(out['state'],'pending_reconcile');self.assertFalse(any(out['checks'].values()));self.partial=True;out=self.ctl.reconcile('admin','alpha','emp',p);self.assertTrue(out['checks']['agent_stopped']);self.assertNotEqual(out['state'],'departed');self.partial=False;out=self.ctl.reconcile('admin','alpha','emp',p);self.assertEqual(out['state'],'departed');self.assertEqual(self.ops,['retire','retire_status','retire_status']);self.assertEqual(self.wire['retire']['request_id'],self.wire['retire_status']['request_id'])
if __name__=='__main__':unittest.main()
