from hashlib import sha256
from pathlib import Path
import copy,json,sys,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'));import local_trial_host as host
H=lambda x:sha256(x.encode()).hexdigest()
class Protocol(unittest.TestCase):
    def setUp(self):
        self.identity=dict(format='de-local-observer/1',binding='docker-local:'+H('binding'),base=H('base'),decision='offline-1',target=dict(tenant='A',employee='sales',host='linux',instance='seat',workspace='w'),profile=H('profile'),memory=H('memory'),programs={k:dict(version=v,sha256=H(k)) for k,v in [('candidate','0.2.3-alpha.3'),('previous','0.2.2-rc.2')]},baseline=dict(session='de-'+H('s')[:24],message='m1',log=H('log'),file=H('data'),bytes=4,row='row1'),room='dm',executable_files={'candidate':{'deepseek-harness-sdk-runtime-linux-x64':H('candidate')},'previous':{'deepseek-harness-sdk-runtime-linux-x64':H('previous')}},uid=61124,generation=1,slot_public='a'*64,revision=1)
        self.pin=H('pin');self.req=dict(format='de-local-observe/1',action='candidate',registration=self.pin,decision='offline-1')
    def test_well_formed_exact_target(self):self.assertEqual(host.registration(self.identity),self.identity);self.assertEqual(host.action(self.req,self.pin,'offline-1'),'candidate')
    def test_only_fixed_verbs_no_paths(self):
        for data in [self.req|dict(action='run'),self.req|dict(argv=['/bin/true']),self.req|dict(path='/tmp/a')]:self.assertRaises(host.Refused,host.action,data,self.pin,'offline-1')
    def test_wrong_decision_or_registration(self):
        for k in ('registration','decision'):self.assertRaises(host.Refused,host.action,self.req|{k:'other'},self.pin,'offline-1')
    def test_no_alias_or_unpinned_executable(self):
        for k in ('candidate','previous'):
            i=copy.deepcopy(self.identity);i['executable_files'][k]={'../bin':H(k)};self.assertRaises(host.Refused,host.registration,i)
        i=copy.deepcopy(self.identity);i['programs']['candidate']=i['programs']['previous'];self.assertRaises(host.Refused,host.registration,i)
    def test_privileged_uid_and_active_flag_rejected(self):
        for delta in (dict(uid=0),dict(uid=True),dict(activate=True),dict(room='../dm')):self.assertRaises(host.Refused,host.registration,self.identity|delta)
    def test_wrong_baseline_or_unknown_backup_ref(self):
        for bad in [dict(bytes=0),dict(file='bad'),dict(session='../outside')]:self.assertRaises(host.Refused,host.registration,self.identity|dict(baseline=self.identity['baseline']|bad))
    def test_unscoped_release_binding_rejected(self):
        for bad in [dict(base='latest'),dict(target=self.identity['target']|dict(employee='../sales')),dict(binding='localhost')]:self.assertRaises(host.Refused,host.registration,self.identity|bad)
    def test_previous_program_drift_prevents_candidate_claim(self):
        from unittest.mock import patch,Mock
        h=object.__new__(host.Host);h.r=self.identity;h.pin=host.key(h.r);h.root=Path('/test-root');h.launch=Mock(return_value={});roles=[]
        def inventory(role):
            roles.append(role)
            if role=='previous':raise host.Refused('BASELINE_CHANGED')
        h.program=inventory
        with patch.object(host,'admin_json',return_value=h.r),self.assertRaises(host.Refused):h.dispatch(self.req|dict(registration=h.pin))
        self.assertEqual(roles,['previous']);h.launch.assert_not_called()
    def test_unexpected_exit_not_an_authorized_fallback(self):
        pin=self.identity['programs']['candidate'];v=dict(witness=dict(**pin,slot='candidate',ready=False,started=True,exit_code=1),reason='process_exit')
        self.assertRaises(host.Refused,host.confirm_failure,v)
        host.confirm_failure(v|dict(reason='missing_profile'))
if __name__=='__main__':unittest.main()
