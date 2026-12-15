from pathlib import Path
import json,subprocess as sp,unittest
HERE=Path(__file__).resolve().parent
class Candidate(unittest.TestCase):
    def check(self,case):
        p=sp.run(['node',str(HERE/'basis.mjs'),case],capture_output=True,timeout=10);self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace'));self.assertEqual(json.loads(p.stdout),dict(ok=True,section=case))
    def test_same_original_returns_readonly_not_permission(self):self.check('positive')
    def test_changed_clock_membership_origin_scope_or_body_is_terminal(self):self.check('im')
    def test_install_drift_or_failed_read_never_recovers_old_candidate(self):self.check('route')
    def test_incomplete_or_historical_or_nonwork_has_no_candidate(self):self.check('admission')
if __name__=='__main__':unittest.main()
