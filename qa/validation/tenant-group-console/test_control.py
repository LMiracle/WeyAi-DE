"""Admin HTTP receipt admission, actual store/signature, no IM or target write here."""
from pathlib import Path
from threading import Thread
from unittest.mock import Mock
import json,sys,unittest
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent/'tenant-profile'));import test_onboarding as fx
from web import make_server
class Cases(unittest.TestCase):
    def setUp(self):
        f=self.f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);f.s.resource('alpha','group','sales','销售');f.s.save('admin','alpha','emp',1,f.profile|dict(groups=['sales']));self.pin=f.s.freeze('admin','alpha','emp',2)['digest'];a=f.d.authorize('admin','alpha','emp',self.pin);f.g.prepare('admin','alpha','emp',self.pin,'device','dm','http://127.0.0.1:18181');f.d.deploy('admin','alpha','emp',self.pin);self.binding=dict(target=a['target'],revision=2,digest=self.pin,public=a['public'],computer='device',assignment='generation-2');self.good={k:v for k,v in self.binding.items() if k!='public'}|dict(format='de-member-observation/1',group='sales',membership='confirmed');self.channel=Mock();self.channel.binding=self.binding;self.channel.ready=True;self.channel.check.return_value=self.good;self.req=dict(revision=2,digest=self.pin,group='sales');self.ops=list(f.p.ops)
        self.web,self.grant=make_server(f.s,'admin',0,delivery=f.d,group_channel=self.channel);self.th=Thread(target=self.web.serve_forever,daemon=True);self.th.start();self.addCleanup(lambda:(self.web.shutdown(),self.th.join(3),self.web.server_close()));self.initial=f.srv;self.initial_cookie=f.cookie;f.srv=self.web;f.req('/api/session',dict(grant=self.grant));self.addCleanup(setattr,f,'srv',self.initial)
    def check(self,body=None):return self.f.req(self.f.route+'/group-check',self.req if body is None else body)
    def test_good_is_point_in_time_and_second_failure_does_not_reuse(self):
        f=self.f;before=f.s.path.read_bytes();self.assertTrue(f.req(f.route)[1]['can_check_membership']);self.channel.check.assert_not_called();s,v=self.check();self.assertEqual((s,v),(200,self.req|dict(membership='confirmed')));self.channel.check.side_effect=OSError('SECRET');self.assertEqual(self.check(),(200,self.req|dict(membership='unconfirmed')));self.assertNotIn('confirmed',str(f.req(f.route)[1]['group_status']['groups']));self.assertEqual(self.channel.check.call_count,2);self.assertEqual(f.s.path.read_bytes(),before);self.assertEqual(f.p.ops,self.ops)
    def test_wrong_generation_group_and_type_or_extra_fields_are_unknown(self):
        for delta in [dict(assignment='generation-1'),dict(group='other'),dict(computer='peer'),dict(revision=True),dict(target=self.good['target']|dict(tenant='other')),dict(raw='SECRET')]:
            self.channel.check.return_value=self.good|delta;self.assertEqual(self.check(),(200,self.req|dict(membership='unconfirmed')))
    def test_unavailable_install_wrong_scope_and_browser_claim_never_reach_reader(self):
        f=self.f;self.assertEqual(self.check(self.req|dict(assignment='override'))[0],400);self.assertEqual(self.check(self.req|dict(group='elsewhere'))[0],409);self.assertEqual(self.check(self.req|dict(revision=True))[0],400);f.s.provision('beta','乙','other','other');self.assertEqual(f.req('/api/tenants/beta/employees/emp/group-check',self.req)[0],404);f.s.grant('alpha','admin','viewer');self.assertFalse(f.req(f.route)[1]['can_check_membership']);self.assertEqual(self.check()[0],403);f.s.grant('alpha','admin','admin')
        with f.s.tx(True) as db:db.execute("UPDATE profile_jobs SET observed='{}' WHERE rev=2")
        self.assertFalse(f.req(f.route)[1]['can_check_membership']);self.assertEqual(self.check()[0],409);self.channel.check.assert_not_called()
    def test_revalidate_after_read_and_no_implicit_check_on_refresh(self):
        f=self.f
        def changed(group):f.s.save('admin','alpha','emp',2,f.profile|dict(name='改版',groups=['sales']));return self.good
        self.channel.check.side_effect=changed;self.assertEqual(self.check()[0],409);self.assertFalse(f.req(f.route)[1]['can_check_membership']);self.assertEqual(self.channel.check.call_count,1);self.assertEqual(f.p.ops,self.ops)
    def test_default_listener_has_no_observer(self):
        f=self.f;cookie=f.cookie;f.srv=self.initial;f.cookie=self.initial_cookie
        try:self.assertFalse(f.req(f.route)[1]['can_check_membership']);self.assertEqual(self.check()[0],409)
        finally:f.srv=self.web;f.cookie=cookie
        self.channel.ready=False;self.assertFalse(f.req(f.route)[1]['can_check_membership']);self.assertEqual(self.check()[0],409);self.channel.check.assert_not_called()
if __name__=='__main__':unittest.main()
