"""Standalone departure-preview contract; seed already-installed facts, never pair/start an employee."""
import hashlib,json,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/tenant'))
from employees import Employees
from runtime_gate import RuntimeGate
from store import canon,digest,Problem
from tenant_delivery import Delivery
from tenant_departure import DepartureControl

class Snapshot(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.db=Path(tmp.name)/'admin.sqlite';s=self.s=Employees(self.db);self.d=Delivery(s);RuntimeGate(self.d);self.ctl=DepartureControl(self.d)
        org='alpha';emp='sales';actor='local-operator';owner='member';host='node';ws='team';s.provision(org,'测试企业',ws,actor);s.grant(org,'reader','viewer');s.resource(org,'host',host,'测试主机');s.resource(org,'owner',owner,'原负责人');p=dict(host=host,owner=owner,name='sales',agent='agent',soul='role',memory='memory',rules='rules',groups=[],skills=[],plugins=[]);s.save(actor,org,emp,0,p);pin=self.pin=s.freeze(actor,org,emp,1)['digest'];cfg=json.loads(s.candidate(actor,org,emp,pin));t=self.t=self.d.target_identity(org,emp,cfg)
        self.img='sha256:'+'a'*64;engine='9ea36c63-1883-4e6c-88d3-7a3f2bc62daa';self.d.register_docker_host(actor,org,host,'desktop-linux',engine);b=dict(t,context='desktop-linux',engine_id=engine,image_id=self.img,relay_id='b'*64,boot_volume='qa-seat-boot',pair_volume='qa-seat-grant',pair_owner=owner,revision=1,digest=pin)
        raw=canon(dict(format='de-signed-onboarding/1',target=t,config=cfg,config_sha256=pin)).encode();files={'onboarding-config.json':pin,'resources.json':digest(canon({k:p[k] for k in ('owner','host','groups','skills','plugins')}).encode())};files.update({n:digest(p[k].encode()) for n,k in [('SOUL.md','soul'),('AGENT.md','agent'),('MEMORY.md','memory'),('rules.md','rules')]});self.observed=dict(target=t,revision=1,config_sha256=pin,release_sha256=digest(raw),files=files,im_online=None)
        with s.tx(True) as db:
            db.execute('INSERT INTO docker_seats VALUES(?,?,?,?,?,?)',(org,emp,engine,b['relay_id'],b['boot_volume'],canon(b)));db.execute('INSERT INTO docker_pair_grants VALUES(?,?,?,?)',(org,emp,engine,b['pair_volume']));db.execute('INSERT INTO profile_targets VALUES(?,?,?,?,?)',(org,emp,canon(t),'1'*64,'docker:'+t['instance']));db.execute('INSERT INTO profile_jobs VALUES(?,?,?,?,?,?)',(org,emp,1,pin,'config_installed',canon(self.observed)));db.execute('INSERT INTO runtime_entries VALUES(?,?,?,?,?,?)',(org,emp,pin,'device','owner-room','http://127.0.0.1:18181/'));db.execute('INSERT INTO runtime_starts VALUES(?,?,?,?,?,?)',(org,emp,pin,actor,'3'*32,'start_requested'));db.execute('INSERT INTO pair_intents VALUES(?,?,?,?,?,?,?,?,?,?)',(org,emp,pin,1,canon(t),owner,'http://127.0.0.1:18181/','verified','4'*32,actor))
        self.proof=dict(container_id='5'*64,image_id=self.img,resources_sha256='6'*64,generation='7'*32);self.peer=Mock(spec=['user','departure_snapshot']);self.peer.user='docker:'+t['instance'];self.peer.departure_snapshot.return_value=self.proof;ctx=patch('docker_control.make_target',return_value=self.peer);ctx.start();self.addCleanup(ctx.stop)
    def snap(self,actor='local-operator',org='alpha'):return self.ctl.docker_snapshot(actor,org,'sales')
    def edit(self,sql,params=()):
        with self.s.tx(True) as con:con.execute(sql,params)
    def cli(self,path,*extra):return subprocess.run([sys.executable,'-IB',str(ROOT/'de-server/tenant/manage.py'),'--db',str(path),'inspect-docker-departure','alpha','sales',*extra],capture_output=True,timeout=12)
    def test_exact_installed_seat_no_writes_or_intent_even_after_new_draft(self):
        self.s.resource('alpha','owner','replacement','新负责人');draft=self.s.detail('local-operator','alpha','sales')['profile'];self.s.save('local-operator','alpha','sales',1,draft|{'name':'新草稿','owner':'replacement'});self.s.freeze('local-operator','alpha','sales',2)
        before=self.db.read_bytes();r=self.snap();self.assertEqual(r,self.proof|dict(deployment=dict(self.t,revision=1,digest=self.pin,computer='device',room='owner-room')));self.peer.departure_snapshot.assert_called_once_with(self.t,1,self.pin,computer='device',room='owner-room',expected_public='1'*64);self.assertEqual(self.db.read_bytes(),before)
        with self.s.tx() as con:self.assertIsNone(con.execute('SELECT 1 FROM departures').fetchone())
    def test_denies_viewer_and_foreign_scope_before_contact(self):
        for actor,org,code in [('reader','alpha',403),('local-operator','beta',404)]:
            with self.subTest(actor=actor),self.assertRaises(Problem) as e:self.snap(actor,org)
            self.assertEqual(e.exception.status,code)
        self.peer.departure_snapshot.assert_not_called()
    def test_pending_replacement_and_unconfirmed_install_fail_before_target(self):
        self.edit("INSERT INTO docker_replacements VALUES('alpha','sales',?,'old','op','pending_reconcile',NULL)",(self.pin,));
        with self.assertRaisesRegex(Problem,'DOCKER_REPLACE_RECONCILE'):self.snap()
        self.edit('DELETE FROM docker_replacements');self.edit("INSERT INTO profile_jobs VALUES('alpha','sales',2,?,'pending_reconcile',NULL)",('9'*64,));
        with self.assertRaises(Problem):self.snap()
        self.peer.departure_snapshot.assert_not_called()
    def test_changed_pair_authority_or_install_receipt_blocks_preview(self):
        self.edit("UPDATE pair_intents SET owner='another'");
        with self.assertRaises(Problem):self.snap()
        self.edit("UPDATE pair_intents SET owner='member'");self.edit('UPDATE profile_jobs SET observed=?',(canon(self.observed|{'config_sha256':'e'*64}),));
        with self.assertRaises(Problem):self.snap()
        self.peer.departure_snapshot.assert_not_called()
    def test_target_claims_are_strict_and_private_fields_never_return(self):
        for delta in ({'image_id':'sha256:'+'8'*64},{'container_id':'short'},{'generation':None},{'resources_sha256':'bad'},{'credential':'do-not-release'}):
            self.peer.departure_snapshot.return_value=self.proof|delta
            with self.subTest(fields=tuple(delta)),self.assertRaisesRegex(Problem,'DOCKER_DEPARTURE_PROOF_INVALID'):self.snap()
    def test_finished_replacement_during_inspection_invalidates_snapshot(self):
        def changed(*args,**kwargs):
            self.edit("INSERT INTO docker_replacements VALUES('alpha','sales',?,?,'op','replaced',?)",(self.pin,'5'*64,'8'*64));return self.proof
        self.peer.departure_snapshot.side_effect=changed
        with self.assertRaisesRegex(Problem,'DOCKER_DEPARTURE_CHANGED'):self.snap()
    def test_authority_is_rechecked_after_target_read(self):
        def revoke(*args,**kwargs):self.s.grant('alpha','local-operator','viewer');return self.proof
        self.peer.departure_snapshot.side_effect=revoke
        with self.assertRaises(Problem) as error:self.snap()
        self.assertEqual(error.exception.status,403)
    def test_cli_no_implicit_provisioning_or_database_migration(self):
        missing=self.db.parent/'does-not-exist'/'db.sqlite';p=self.cli(missing);self.assertNotEqual(p.returncode,0);self.assertIn(b'DOCKER_DEPARTURE_DB_UNAVAILABLE',p.stderr);self.assertFalse(missing.parent.exists())
        old=self.db.parent/'old.sqlite';con=sqlite3.connect(old);con.execute('CREATE TABLE placeholder(id)');con.commit();con.close();before=old.read_bytes();p=self.cli(old);self.assertIn(b'DOCKER_DEPARTURE_DB_UNAVAILABLE',p.stderr);self.assertEqual(old.read_bytes(),before);self.assertFalse(p.stdout)
        self.s.grant('alpha','local-operator','viewer');before=self.db.read_bytes();p=self.cli(self.db);self.assertIn(b'FORBIDDEN',p.stderr);self.assertFalse(p.stdout);self.assertEqual(self.db.read_bytes(),before)
if __name__=='__main__':unittest.main()
