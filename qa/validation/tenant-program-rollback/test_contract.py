from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/lifecycle'));import program_trial as trial
A=('0.2.2-rc.2','a'*64);B=('0.2.3-alpha.3','b'*64)
class Trial(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name);self.calls=[]
        self.reg={k:dict(version=v,sha256=h) for k,(v,h) in zip(('previous','candidate'),(A,B))}
        self.state=trial.Slots(self.root,self.reg);self.state.prepare();self.fault={}
    def probe(self,slot,pin):
        self.calls.append((slot,self.state.inspect()['selected']));return dict(slot=slot,version=pin['version'],sha256=pin['sha256'],started=True,exit_code=23 if slot=='candidate' else 0,ready=slot=='previous')|self.fault.get(slot,{})
    def run_trial(self):return self.state.exercise(self.probe)
    def test_failed_candidate_then_old_ready(self):
        r=self.run_trial();self.assertEqual(self.calls,[('candidate','candidate'),('previous','previous')]);self.assertEqual(r['phase'],'rolled_back');self.assertFalse(r['activation_allowed']);self.assertEqual(self.state.inspect(),r)
    def test_candidate_success_no_old_launch(self):
        self.fault={'candidate':dict(exit_code=0,ready=True)};self.assertEqual(self.run_trial()['phase'],'candidate_ready');self.assertEqual(len(self.calls),1)
    def test_missing_exit_is_not_stopped(self):
        self.fault={'candidate':dict(exit_code=None)};self.assertEqual(self.run_trial()['phase'],'unknown');self.assertEqual(len(self.calls),1)
    def test_foreign_or_unstarted_image_not_a_failure_witness(self):
        self.fault={'candidate':dict(sha256=A[1],started=False)};self.assertEqual(self.run_trial()['phase'],'unknown');self.assertEqual(len(self.calls),1)
    def test_exit_zero_without_ready_is_unknown(self):
        self.fault={'candidate':dict(exit_code=0,ready=False)};self.assertEqual(self.run_trial()['phase'],'unknown');self.assertEqual(len(self.calls),1)
    def test_failed_old_is_not_a_rollback(self):
        self.fault={'previous':dict(exit_code=17,ready=False)};self.assertEqual(self.run_trial()['phase'],'fallback_failed')
    def test_lost_observer_no_replay(self):
        def lost(*a):raise RuntimeError('missing reply')
        self.assertEqual(self.state.exercise(lost)['phase'],'unknown');self.assertRaises(trial.Refused,self.run_trial);self.assertEqual(self.calls,[])
    def test_cold_open_cannot_repeat_or_rebind(self):
        self.run_trial();second=trial.Slots(self.root,self.reg);self.assertRaises(trial.Refused,second.prepare);self.assertRaises(trial.Refused,lambda:second.exercise(self.probe));self.assertEqual(len(self.calls),2);self.reg['candidate']={'version':'1.2.3','sha256':'f'*64};self.assertRaises(trial.Refused,lambda:trial.Slots(self.root,self.reg).inspect())
    def test_reentrant_controller_never_starts_again(self):
        def nested(k,p):
            with self.assertRaises(trial.Refused):trial.Slots(self.root,self.reg).exercise(self.probe)
            return self.probe(k,p)
        self.assertEqual(self.state.exercise(nested)['phase'],'rolled_back');self.assertEqual(len(self.calls),2)
    def test_aliased_programs_or_invalid_versions_refused(self):
        for bad in [dict(previous=self.reg['previous'],candidate=self.reg['previous']),dict(previous=self.reg['previous'],candidate=dict(version='../1',sha256=B[1]))]:
            self.assertRaises(trial.Refused,lambda:trial.Slots(self.root,bad))
if __name__=='__main__':unittest.main()
