from pathlib import Path
import json,subprocess as sp,unittest
class Commit(unittest.TestCase):
    def check(self,name):
        p=sp.run(['node',str(Path(__file__).with_name('submit.mjs')),name],capture_output=True,timeout=8);self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace'));self.assertEqual(json.loads(p.stdout),dict(ok=True,name=name))
    def test_no_submit_without_exact_body_root_versions_and_seat(self):self.check('bound')
    def test_explicit_dispatch_once_with_original_versions_and_quote(self):self.check('dispatch')
    def test_lost_or_unverifiable_receipt_is_unknown_without_replay(self):self.check('uncertain')
    def test_conflict_or_invalid_candidate_does_not_refresh_or_retry(self):self.check('stale')
if __name__=='__main__':unittest.main()
