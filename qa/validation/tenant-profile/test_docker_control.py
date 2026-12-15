"""Product routes with a synthetic Docker daemon adapter; never executes docker."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import test_onboarding as fx
from store import Problem
from tenant_delivery import Delivery

ENGINE='9ea36c63-1883-4e6c-88d3-7a3f2bc62daa';IMG='sha256:'+'1'*64;RELAY='2'*64;OLD='3'*64;NEW='4'*64;BOOT='weyde-unit-boot'

class DockerRoute(unittest.TestCase):
    def setUp(self):
        f=self.f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);self.d=Delivery(f.s)
        self.current=OLD;self.replaces=0;self.drop_ack=False;self.live=False;self.bindings=[]
        def adapter(binding):
            self.bindings.append(dict(binding)); peer=fx.Receiver();peer.user='docker:'+binding['instance'];peer.call=self.call;peer.describe=lambda *args:dict(container_id=self.current,state_volume='weyde-unit-state',image_id=IMG);peer.replace=self.replace;return peer
        self.adapter=adapter;self.stop=patch('docker_control.make_target',side_effect=adapter);self.stop.start();self.addCleanup(self.stop.stop)
        # Serve the default resolver just as manage.py serve does; no injected Docker target.
        f.d.target=None
        self.base=fx.Receiver()
    def call(self,op,t,rev,pin,**extras):
        if op=='presence':
            if self.live:return dict(im_online=True,heartbeat=True,tenant=t['tenant'],workspace=t['workspace'],employee=t['employee'],computer='d',room='room',revision=rev,digest=pin)
            return dict(im_online=None)
        return self.base.call(op,t,rev,pin,**extras)
    def replace(self,t,rev,pin,expected):
        self.replaces+=1;self.assertEqual(self.current,expected)
        self.current=NEW;self.live=False
        if self.drop_ack:raise Problem(503,'LOST')
        return dict(state='start_requested',old_id=expected,container_id=NEW,digest=pin)
    def register(self):self.d.register_docker_host('admin','alpha','target','desktop-linux',ENGINE)
    def authorize(self):return self.d.authorize_docker('admin','alpha','emp',self.f.pin,IMG,RELAY,BOOT)
    def start(self):
        self.register();a=self.authorize();self.f.prepare();self.assertEqual(self.f.send()[0],202);self.assertEqual(self.base.ops,['authorize','apply','inspect','activate']);self.live=True;return a
    def swap(self,**more):return self.f.req(self.f.route+'/replace-container',dict(digest=self.f.pin,container_id=OLD)|more)
    def test_selected_registered_host_resolves_to_pinned_docker_after_reopen(self):
        self.start();self.assertTrue(all(b['image_id']==IMG and b['engine_id']==ENGINE and b['host']=='target' for b in self.bindings));
        row=self.f.req(self.f.route)[1]['docker'];self.assertEqual((row['container_id'],row['image_id'],row['mode']),(OLD,IMG,'docker'))
        self.assertNotIn('boot_volume',row);self.assertNotIn('relay_id',row);self.assertTrue(self.f.req(self.f.route+'/presence/'+self.f.pin)[1]['chat_available'])
    def test_replacement_preconditions_and_single_old_id(self):
        self.start();self.assertEqual(self.swap(image='latest')[0],400);self.assertEqual(self.swap(container_id='a'*64)[0],409);self.assertEqual(self.replaces,0)
        self.assertEqual(self.swap(),(202,dict(old_id=OLD,container_id=NEW,state='start_requested',digest=self.f.pin)));self.assertEqual(self.swap()[0],409);self.assertEqual(self.replaces,1)
        self.assertFalse(self.f.req(self.f.route+'/presence/'+self.f.pin)[1]['chat_available']);self.assertEqual(self.f.req(self.f.route)[1]['docker']['container_id'],NEW)
    def test_lost_ack_blocks_another_replacement_and_navigation(self):
        self.start();self.drop_ack=True;self.assertEqual(self.swap()[0],409);self.live=True
        self.assertEqual(self.f.req(self.f.route)[1]['docker']['replacement_state'],'pending_reconcile');self.assertFalse(self.f.req(self.f.route+'/presence/'+self.f.pin)[1]['chat_available']);self.assertEqual(self.swap(container_id=NEW)[0],409);self.assertEqual(self.replaces,1)
    def test_pending_replacement_pins_draft_and_same_state_volume(self):
        f=self.f;self.start();self.drop_ack=True;self.assertEqual(self.swap()[0],409)
        changed=dict(f.profile,name='different')
        self.assertEqual(f.req(f.route,dict(revision=1,profile=changed)),(409,{'error':'DOCKER_REPLACE_RECONCILE'}))
        self.assertEqual(f.s.detail('admin','alpha','emp')['revision'],1)

    def test_overlap_and_post_failure_never_retry_stop_create(self):
        from threading import Thread,Event
        self.start();original=self.replace;entered=Event();release=Event();result=[]
        def held(*args):entered.set();release.wait(6);return original(*args)
        self.replace=held
        th=Thread(target=lambda:result.append(self.swap()));th.start()
        try:
            self.assertTrue(entered.wait(4));self.assertEqual(self.swap()[0],409)
        finally:release.set();th.join(7)
        self.assertEqual(result[0][0],202);self.assertEqual(self.replaces,1)

    def test_unsupported_docker_operations_do_not_retire_or_create_a_pair(self):
        self.start();f=self.f;detail=f.req(f.route)[1];before=list(self.base.ops)
        self.assertEqual(f.req(f.route+'/retire',dict(confirm=True,deployment=detail['departure']['deployment'])),(409,{'error':'DOCKER_DEPARTURE_UNSUPPORTED'}))
        with f.s.tx() as db:self.assertFalse(db.execute('SELECT 1 FROM departures').fetchone())
        self.assertEqual(before,self.base.ops)

    def test_foreign_viewer_disabled_and_unregistered_cannot_mutate(self):
        with self.assertRaisesRegex(Problem,'DOCKER_HOST_REQUIRED'):self.authorize()
        self.start();self.f.s.grant('alpha','admin','viewer');self.assertEqual(self.swap()[0],403);self.assertEqual(self.f.req('/api/tenants/else/employees/emp/replace-container',dict(digest=self.f.pin,container_id=OLD))[0],404)
        self.f.s.grant('alpha','admin','admin');self.f.s.resource('alpha','host','target','offline',False);self.assertEqual(self.swap()[0],409);self.assertEqual(self.replaces,0)
    def test_unhandled_context_cannot_be_permanently_registered(self):
        with self.assertRaisesRegex(Problem,'DOCKER_ENGINE_INVALID'):
            self.d.register_docker_host('admin','alpha','target','default',ENGINE)
        with self.f.s.tx() as db:self.assertFalse(db.execute('SELECT 1 FROM docker_hosts').fetchone())
        self.register()

    def test_operator_preflight_supplies_public_boot_identity_without_engine_effects(self):
        import subprocess,json
        self.register();f=self.f;f.s.grant('alpha','local-operator','admin')
        with f.s.tx() as db:self.assertEqual(list(db.execute('SELECT * FROM docker_seats')),[])
        run=subprocess.run([sys.executable,'-IB',str(HERE.parents[2]/'de-server/tenant/manage.py'),'--db',str(f.s.path),'docker-seat-info','alpha','emp',f.pin],capture_output=True,timeout=6)
        self.assertEqual(run.returncode,0);plan=json.loads(run.stdout)
        self.assertEqual(set(plan),{'target','revision','digest','public'});self.assertEqual(len(plan['public']),64)
        self.assertEqual(plan['digest'],f.pin);self.assertEqual(plan['target']['host'],'target');self.assertEqual(self.bindings,[])
        actual=self.authorize();self.assertEqual((actual['target'],actual['public']),(plan['target'],plan['public']))

    def test_fail_closed_across_native_docker_modes_and_rebinding(self):
        self.register();self.authorize();n=len(self.base.ops)
        with self.assertRaises(Problem):self.d.authorize_docker('admin','alpha','emp',self.f.pin,'sha256:'+'5'*64,RELAY,BOOT)
        with self.assertRaises(Problem):self.d.register_docker_host('admin','alpha','target','desktop-linux','00000000-0000-0000-0000-000000000000')
        with self.assertRaises(Problem):Delivery(self.f.s,fx.Receiver()).authorize('admin','alpha','emp',self.f.pin)
        self.assertEqual(len(self.base.ops),n)

if __name__=='__main__':unittest.main()
