import copy,json,sys,unittest
from hashlib import sha256
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'));import installed_baseline as b,local_trial_host as host
from ledger import key,canon,Refused
H=lambda s:sha256(s.encode()).hexdigest();exe=host.EXE
class Baseline(unittest.TestCase):
    def setUp(self):
        t=dict(tenant='t',employee='e',host='h',instance='i',im='dm');self.release=dict(format='de-release/1',target=t,binding='docker-local:'+H('host'),runtime_sha256=H('r'),employee_sha256=H('a'),runtime_root=H('rk'),employee_root=H('ek'),runtime_manifest=H('rm'),employee_manifest=H('am'),runtime_files={exe:H('old')},employee_files={'engine.py':H('eng'),'employee.py':H('app')},cli_version='0.2.3-alpha.3',config_revision=2,config_approval=H('cfg'),route='e/chat');self.digest=key(self.release);self.intent=dict(format='de-installed-baseline-intent/1',decision='trial-1',base=self.digest,binding=self.release['binding'],target={k:v for k,v in t.items() if k!='im'}|dict(workspace='w'),room='dm',profile=H('prof'),memory=H('mem'),slot_public=H('public'),revision=1,generation=1,uid=61124,candidate=dict(version='0.3.0',sha256=H('new')),candidate_files={exe:H('new')},baseline=dict(session='de-'+'a'*24,message='m',file=H('f'),log=H('l'),bytes=1,row='r'),issued=100,expires=200);self.facts={k:self.release[k] for k in ('target','binding','runtime_sha256','employee_sha256','runtime_manifest','employee_manifest','runtime_files','employee_files','cli_version','config_approval','route')}|dict(release=self.digest,im_online=None);self.head=dict(digest=self.digest,release=copy.deepcopy(self.release),approved_by='publisher',deployment='installed_verified',last_receipt=copy.deepcopy(self.facts));self.pin=key(self.intent)
    def go(self,now=110):return b.join(self.intent,self.pin,self.release,self.head,self.facts,now)
    def test_derives_baseline_not_from_intent(self):
        result=self.go();self.assertEqual(result['base'],self.digest);self.assertEqual(result['programs']['previous'],dict(version=self.release['cli_version'],sha256=H('old')));self.assertEqual(result['executable_files']['previous'],{exe:H('old')});self.assertEqual(result['install_proof']['receipt_sha256'],key(self.facts));self.assertEqual(result['install_proof']['expires'],200);self.assertEqual(host.registration(result),result)
    def test_expired_or_not_yet_valid(self):
        for t in (99,200,201):self.assertRaises(Refused,self.go,t)
    def test_changed_intent_or_previous_override_refused(self):
        self.intent['decision']='replacement';self.assertRaises(Refused,self.go);self.intent['previous']=dict(version='fake');self.pin=key(self.intent);self.assertRaises(Refused,self.go)
    def test_foreign_room_host_or_instance_refused(self):
        for k in ('room','instance','host'):
            i=copy.deepcopy(self.intent)
            if k=='room':i[k]='other'
            else:i['target'][k]='other'
            with self.assertRaises(Refused):b.join(i,key(i),self.release,self.head,self.facts,110)
    def test_old_approval_or_missing_install_not_a_baseline(self):
        for delta in (dict(digest=H('old')),dict(deployment='pending_reconcile'),dict(approved_by=None),dict(last_receipt=None)):
            with self.assertRaises(Refused):b.join(self.intent,self.pin,self.release,self.head|delta,self.facts,110)
    def test_install_or_observed_companion_drift_refused(self):
        self.facts['employee_files']={'engine.py':H('wrong')};self.assertRaises(Refused,self.go);self.head['last_receipt']=copy.deepcopy(self.facts);self.assertRaises(Refused,self.go)
    def test_replacement_candidate_cannot_reuse_old_program(self):
        self.intent['candidate']=dict(version=self.release['cli_version'],sha256=H('old'));self.intent['candidate_files']={exe:H('old')};self.pin=key(self.intent);self.assertRaises(Refused,self.go)
if __name__=='__main__':unittest.main()
