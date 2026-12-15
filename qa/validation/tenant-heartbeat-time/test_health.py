"""Current-binding heartbeat check time, not presence inferred from past receipts."""
import json,sqlite3,sys,unittest
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent/'tenant-profile'));import test_onboarding as fx
class Health(unittest.TestCase):
    def setUp(self):
        f=self.f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);f.authorize();f.prepare();f.d.deploy('admin','alpha','emp',f.pin);self.url=f.route+'/presence/'+f.pin;self.good=dict(im_online=True,heartbeat=True,tenant='alpha',workspace='team',employee='emp',room='room',computer='d',revision=1,digest=f.pin)
    def detail(self):return self.f.req(self.f.route)[1]['last_heartbeat_check_at']
    def test_valid_observation_persists_and_unknown_keeps_time_not_permission(self):
        f=self.f;self.assertIsNone(self.detail());before=datetime.now(timezone.utc)
        with patch.object(f.p,'call',return_value=self.good) as p:
            code,v=f.req(self.url);self.assertEqual(code,200);self.assertTrue(v['chat_available']);stamp=v['last_heartbeat_check_at'];dt=datetime.fromisoformat(stamp);self.assertLessEqual(before,dt);self.assertLessEqual(dt,datetime.now(timezone.utc));self.assertTrue(stamp.endswith('Z'));self.assertEqual(self.detail(),stamp);self.assertEqual(p.call_count,1)
        self.assertEqual(f.req(self.url),(200,{'im_online':None,'chat_available':False}));self.assertEqual(f.req(f.route+'/chat/'+f.pin)[0],409);self.assertEqual(self.detail(),stamp)
        with closing(sqlite3.connect(f.s.path.as_uri()+'?mode=ro',uri=True)) as db:self.assertEqual(db.execute('SELECT checked_at FROM runtime_health_checks').fetchall(),[(stamp,)]);self.assertEqual(db.execute('SELECT count(*) FROM runtime_starts').fetchone()[0],0)
    def test_wrong_type_wrong_scope_and_provider_time_do_not_create_record(self):
        f=self.f
        for delta in ({'revision':True},{'heartbeat':1},{'im_online':1},{'room':'other'},{'checked_at':'2020-01-01T00:00:00Z'}):
            with self.subTest(delta=delta),patch.object(f.p,'call',return_value=self.good|delta):self.assertEqual(f.req(self.url),(200,{'im_online':None,'chat_available':False}))
        self.assertIsNone(self.detail())
    def test_changed_draft_and_foreign_tenant_never_inherit_date(self):
        f=self.f
        with patch.object(f.p,'call',return_value=self.good):stamp=f.req(self.url)[1]['last_heartbeat_check_at']
        f.s.grant('alpha','admin','viewer');self.assertEqual(self.detail(),stamp);f.s.provision('beta','企业乙','other','other');self.assertEqual(f.req(f.route.replace('alpha','beta'))[0],404);f.s.grant('alpha','admin','admin');f.s.save('admin','alpha','emp',1,f.profile|dict(name='new'));self.assertIsNone(self.detail());self.assertFalse(f.req(self.url)[1]['chat_available'])
    def test_binding_changed_while_waiting_never_commits_health(self):
        f=self.f
        def moved(*args):
            with f.s.tx(True) as db:db.execute("UPDATE runtime_entries SET computer='replacement' WHERE org='alpha'")
            return self.good
        with patch.object(f.p,'call',side_effect=moved):self.assertFalse(f.req(self.url)[1]['chat_available'])
        self.assertIsNone(self.detail());
        with closing(sqlite3.connect(f.s.path.as_uri()+'?mode=ro',uri=True)) as db:self.assertEqual(db.execute('SELECT count(*) FROM runtime_health_checks').fetchone()[0],0)
if __name__=='__main__':unittest.main()
