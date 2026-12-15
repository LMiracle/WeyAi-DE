from pathlib import Path
import json,subprocess,unittest
HERE=Path(__file__).resolve().parent
class Observe(unittest.TestCase):
    def check(self,name):
        r=subprocess.run(['node',str(HERE/'contract.mjs'),name],capture_output=True,timeout=8);self.assertEqual(r.returncode,0,r.stderr.decode(errors='replace'));self.assertEqual(json.loads(r.stdout),dict(ok=True,name=name))
    def test_starts_at_tail_and_emits_no_text(self):self.check('baseline')
    def test_unsigned_or_expired_never_opens_im(self):self.check('guard')
    def test_foreign_identity_inconsistent_row_or_gap_refused(self):self.check('invalid')
    def test_approval_lost_during_read_cannot_publish(self):self.check('lost')
    def test_filtered_rows_and_empty_reads_are_not_new_work(self):self.check('skip')
if __name__=='__main__':unittest.main()
