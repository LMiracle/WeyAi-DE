from pathlib import Path
import copy,json,sqlite3,sys,tempfile,time,unittest,uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'de-server/lifecycle'));import lifecycle as life, handoff as H
class Intent(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)/'state';life.init(self.root);self.key=self.root;self.a=dict(tenant='business',employee='sales',im='im-sales',host='h1',instance='old');self.b=self.a|dict(host='h2',instance='new');self.clock=int(time.time()*1000)+100000;self.sig=patch.object(life,'ed25519',side_effect=lambda body,**kw:{'body':body,'signature':'ab'*64});self.sig.start();self.addCleanup(self.sig.stop);self.ts=patch.object(life.time,'time_ns',side_effect=lambda:self.clock*1000000);self.ts.start();self.addCleanup(self.ts.stop);self.g=dict(format='de-handoff-approval/1',id=str(uuid.uuid4()),workspace='A',source=self.a,destination=self.b,old_generation=1,source_assignment=str(uuid.uuid4()),expires_ms=self.clock+90000);life.control('issue',self.root,self.key,5000,self.a);self.clock+=5001;self.calls=[];self.proof=None;self.current=None
    def prepare(self,g=None):return H.prepare(self.root,self.key,g or self.g)
    def send(self,fn=None):return H.dispatch(self.root,'business','A',self.g['id'],fn or self.apply)
    def apply(self,env):
        b=env['body'];self.calls.append(b['id']);self.current=dict(device=b['destination']['instance'],assignment=str(uuid.uuid4()));self.proof=dict(id=b['id'],workspace=b['workspace'],employee=b['source']['im'],digest=life.sha(life.json_bytes(b)),source=b['source']['instance'],old_assignment=b['source_assignment'],destination=b['destination']['instance'],new_assignment=self.current['assignment']);return dict(receipt=self.proof,current=self.current)
    def verify(self,fn=None):return H.verify(self.root,'business','A',self.g['id'],fn or (lambda op:dict(receipt=self.proof,current=self.current)))
    def test_live_lease_rejects_without_issue_or_dispatch(self):
        self.clock-=4000
        with self.assertRaises(life.Denied):self.prepare()
        self.clock+=4000;self.assertEqual(self.prepare()['state'],'prepared');self.assertEqual(self.calls,[])
    def test_approval_is_immutable_and_generation_is_exact(self):
        for alt in [self.g|dict(old_generation=2),self.g|dict(source=self.a|dict(instance='sibling')),self.g|dict(destination=self.b|dict(tenant='B')),self.g|dict(expires_ms=self.clock),self.g|dict(destination=self.a)]:
            with self.assertRaises(life.Denied):self.prepare(alt)
        self.assertEqual(self.prepare(),self.prepare());other=self.g|dict(destination=self.b|dict(host='h3'))
        with self.assertRaises(life.Denied):self.prepare(other)
    def test_lost_ack_only_reads_exact_receipt(self):
        self.prepare()
        def lost(env):self.apply(env);raise OSError('lost')
        self.assertEqual(self.send(lost)['state'],'unknown');self.assertEqual(self.send()['state'],'unknown');self.assertEqual(self.verify()['state'],'confirmed');self.assertEqual(len(self.calls),1)
    def test_missing_or_wrong_receipt_never_promotes(self):
        self.prepare();self.send(lambda env:None);self.assertEqual(self.verify()['state'],'unknown');self.assertEqual(self.calls,[])
        wrong=dict(id=self.g['id'],workspace='A',employee='im-sales',digest='f'*64,source='old',old_assignment=self.g['source_assignment'],destination='new',new_assignment=str(uuid.uuid4()));self.assertEqual(self.verify(lambda _:dict(receipt=wrong,current=dict(device='new',assignment=wrong['new_assignment'])))['state'],'unknown')
    def test_superseded_even_if_device_returns_to_destination(self):
        self.prepare();self.send();self.current['assignment']=str(uuid.uuid4());self.assertEqual(self.verify()['state'],'superseded');self.assertEqual(self.send()['state'],'superseded');self.assertEqual(len(self.calls),1)
    def test_concurrent_dispatch_only_once(self):
        self.prepare()
        with ThreadPoolExecutor(2) as e:r=list(e.map(lambda _:self.send(),range(2)))
        self.assertEqual(len(self.calls),1);self.assertEqual(self.verify()['state'],'confirmed')
    def test_confirmed_but_unobservable_is_not_current_success(self):
        self.prepare();self.send();r=self.verify(lambda _:None);self.assertEqual(r['state'],'observation_unavailable');self.assertEqual(r['historical_state'],'confirmed');self.assertEqual(self.verify()['state'],'confirmed');self.assertEqual(len(self.calls),1)
    def test_expired_prepared_intent_never_dispatches(self):
        self.prepare();self.clock=self.g['expires_ms'];
        with self.assertRaises(life.Denied):self.send()
        self.assertEqual(self.calls,[])
    def test_expiry_and_revoke_deny_pending_send(self):
        self.prepare();life.control('revoke',self.root,self.key,2,self.b)
        with self.assertRaises(life.Denied):self.send()
        self.assertEqual(self.calls,[])
    def test_foreign_workspace_cannot_read_or_dispatch(self):
        self.prepare()
        with self.assertRaises(life.Denied):H.dispatch(self.root,'business','B',self.g['id'],self.apply)
        with self.assertRaises(life.Denied):H.verify(self.root,'other','A',self.g['id'],lambda _:self.fail('not called'))
        self.assertEqual(self.calls,[])
if __name__=='__main__':unittest.main()
