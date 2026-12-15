from pathlib import Path
import subprocess,unittest
HERE=Path(__file__).resolve().parent
class ImageGrant(unittest.TestCase):
    def check(self,c):
        v=subprocess.run(['node',str(HERE/'contract.mjs'),c],capture_output=True,timeout=9);self.assertEqual(v.returncode,0,v.stderr.decode()[:350])
    def test_allowed_normalized_only(self):self.check('allowed_normalized_only')
    def test_wrong_human_scope(self):self.check('wrong_human_scope')
    def test_wrong_purpose(self):self.check('wrong_purpose')
    def test_source_instead_of_normalized(self):self.check('source_instead_of_normalized')
    def test_changed_log_message(self):self.check('changed_log_message')
    def test_wrong_dimensions(self):self.check('wrong_dimensions')
    def test_expired(self):self.check('expired')
    def test_late_revocation(self):self.check('late_revocation')
    def test_mismatched_service_ref(self):self.check('mismatched_service_ref')
    def test_reject_oversize(self):self.check('reject_oversize')
if __name__=='__main__':unittest.main()
