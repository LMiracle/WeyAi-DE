"""Focused activation API and replay contract; synthetic target, no shared services."""
import json, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; sys.path.insert(0,str(ROOT/'de-server/tenant'))
from employees import Employees
from tenant_delivery import Delivery
from runtime_gate import RuntimeGate
from store import Problem,canon

class Peer:
    user='seatuser'
    def __init__(self):self.starts=0;self.fail=False;self.pulses=False
    def call(self,op,target,revision,sha,**extra):
        if op=='activate':
            self.starts+=1
            if self.fail:raise Problem(503,'TARGET_IO')
            return dict(state='start_requested',digest=sha)
        if op=='presence' and self.pulses:return dict(im_online=True,heartbeat=True,tenant=target['tenant'],workspace=target['workspace'],employee=target['employee'],revision=revision,digest=sha,computer='comp-fixture',room='room-fixture')
        return {'im_online':None}

class Activation(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.s=Employees(Path(d.name)/'state.sqlite');s=self.s;s.provision('alpha','A','workspace','admin');s.resource('alpha','owner','owner','owner');s.resource('alpha','host','host','host');s.grant('alpha','viewer','viewer');p=dict(name='employee',host='host',owner='owner',soul='s',agent='a',rules='r',memory='',skills=[],plugins=[],groups=[]);s.save('admin','alpha','emp',0,p);self.pin=s.freeze('admin','alpha','emp',1)['digest'];self.peer=Peer();d=Delivery(s,self.peer);self.g=RuntimeGate(d);t=dict(tenant='alpha',employee='emp',workspace='workspace',host='host',instance='i')
        receipt_key=d._sign('alpha','enroll')['public']
        with s.tx(True) as db:
            db.execute('INSERT INTO profile_targets VALUES(?,?,?,?,?)',('alpha','emp',canon(t),receipt_key,'seatuser'));db.execute('INSERT INTO profile_jobs VALUES(?,?,?,?,?,?)',('alpha','emp',1,self.pin,'config_installed',None))
    def bind(self):self.g.register('admin','alpha','emp',self.pin,'comp-fixture','room-fixture','https://im.example.invalid')
    def activate(self,actor='admin',pin=None):return self.g.activate(actor,'alpha','emp',seen=pin or self.pin)
    def test_start_once_and_require_independent_presence(self):
        self.bind();self.assertEqual(self.activate()['state'],'start_requested');self.activate();self.assertEqual(self.peer.starts,1);self.assertFalse(self.g.observe('admin','alpha','emp',seen=self.pin)['chat_available']);self.peer.pulses=True;self.assertTrue(self.g.observe('admin','alpha','emp',seen=self.pin)['chat_available'])
    def test_denials_before_dispatch(self):
        for actor,pin,code in [('viewer',self.pin,'FORBIDDEN'),('other',self.pin,'NOT_FOUND'),('admin','0'*64,'FROZEN_VERSION_CHANGED'),('admin',self.pin,'STARTER_REGISTRATION_REQUIRED')]:
            with self.subTest(actor=actor,code=code),self.assertRaisesRegex(Problem,'^'+code+'$'):self.activate(actor,pin)
        self.assertEqual(self.peer.starts,0)
    def test_unconnected_starter_allows_a_later_manual_start(self):
        self.bind()
        from unittest.mock import patch
        with patch.object(self.peer,'call',side_effect=Problem(409,'STARTER_NOT_READY')):
            with self.assertRaisesRegex(Problem,'STARTER_NOT_READY'):self.activate()
        self.assertEqual(self.g.activation_state('admin','alpha','emp',self.pin),'available')
        self.assertEqual(self.activate()['state'],'start_requested');self.assertEqual(self.peer.starts,1)

    def test_unknown_never_resubmitted(self):
        self.bind();self.peer.fail=True
        with self.assertRaises(Problem):self.activate()
        self.assertEqual(self.activate()['state'],'pending_reconcile');self.assertEqual(self.peer.starts,1)
if __name__=='__main__':unittest.main()
