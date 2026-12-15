import hashlib,json,sys,time,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE.parent/'tenant-profile'),str(HERE.parent/'tenant-routing-freeze')];import test_onboarding as fx
from test_routing import seed
from group_routing import GroupRouting
import route_release
class Release(unittest.TestCase):
    def setUp(self):
        f=self.f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);p=seed(f);self.r=GroupRouting(f.s);self.p=p;self.r.save('admin','alpha','desk',dict(revision=0,policy=p));frozen=self.r.freeze('admin','alpha','desk',dict(revision=1));pin=f.s.freeze('admin','alpha','emp',2)['digest'];a=f.d.authorize('admin','alpha','emp',pin);f.g.prepare('admin','alpha','emp',pin,'device','dm','http://127.0.0.1:18181');f.d.deploy('admin','alpha','emp',pin);self.b=dict(target=a['target'],revision=2,digest=pin,public=a['public'],computer='device',assignment='gen-a');self.ap=dict(group='desk',route_revision=1,route_digest=frozen['digest'],expires=int(time.time())+240);self.sign=route_release.RouteRelease(f.d)
    def seal(self,actor='admin',b=None,ap=None):return self.sign.seal(actor,'alpha','emp',self.b if b is None else b,self.ap if ap is None else ap)
    def test_signed_bytes_and_both_pins_bound_no_deploy_or_start(self):
        f=self.f;ops=list(f.p.ops);v=self.seal();self.assertEqual(set(v),{'body','signature'});body=v['body'];self.assertEqual(body['format'],'de-employee-group-route/1');self.assertEqual(body['binding'],self.b);self.assertEqual(body['approval'],self.ap);raw=body['route'].encode();self.assertEqual(hashlib.sha256(raw).hexdigest(),self.ap['route_digest']);self.assertEqual(raw,self.r.candidate('admin','alpha','desk',self.ap['route_digest']));self.assertRegex(v['signature'],r'^[0-9a-f]{128}$');self.assertEqual(f.p.ops,ops)
        with f.s.tx() as db:self.assertEqual(tuple(db.execute('SELECT org,employee,room,profile_sha,route_sha,actor FROM route_issues').fetchone()),('alpha','emp','desk',self.b['digest'],self.ap['route_digest'],'admin'))
    def test_stale_route_disabled_or_not_listed_employee_refused_before_sign(self):
        self.r.save('admin','alpha','desk',dict(revision=1,policy=self.p|dict(employees=[self.p['employees'][1]],contactId=None)));new=self.r.freeze('admin','alpha','desk',dict(revision=2));
        with patch.object(self.f.d,'_sign',side_effect=AssertionError('should not sign')):
            with self.assertRaises(fx.Problem):self.seal()
            with self.assertRaises(fx.Problem):self.seal(ap=self.ap|dict(route_revision=2,route_digest=new['digest']))
            self.f.s.resource('alpha','group','desk','disabled',False)
            with self.assertRaises(fx.Problem):self.seal()
    def test_time_role_and_changed_deployment_fail_closed(self):
        with patch.object(self.f.d,'_sign',side_effect=AssertionError('should not sign')):
            for delta in [dict(expires=int(time.time())-1),dict(expires=int(time.time())+7200),dict(route_revision=True),dict(group='other'),dict(scope='*')]:
                with self.assertRaises(fx.Problem):self.seal(ap=self.ap|delta)
            for delta in [dict(public='0'*64),dict(revision=1),dict(computer='other'),dict(target=self.b['target']|dict(employee='fin'))]:
                with self.assertRaises(fx.Problem):self.seal(b=self.b|delta)
            with self.assertRaises(fx.Problem):self.seal(actor='viewer')
            self.f.s.save('admin','alpha','emp',2,self.f.profile|dict(groups=['desk'],name='new'))
            with self.assertRaises(fx.Problem):self.seal()
    def test_corrupt_receipt_or_signer_not_published(self):
        with patch.object(self.f.d,'_sign',return_value={'public':'f'*64,'signature':'f'*128}):
            with self.assertRaises(fx.Problem):self.seal()
        with self.f.s.tx(True) as db:db.execute("UPDATE profile_jobs SET observed='{}' WHERE rev=2")
        with patch.object(self.f.d,'_sign',side_effect=AssertionError('should not sign')):
            with self.assertRaises(fx.Problem):self.seal()
if __name__=='__main__':unittest.main()
