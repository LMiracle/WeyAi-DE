from pathlib import Path
import subprocess,unittest
HERE=Path(__file__).resolve().parent
class FileRead(unittest.TestCase):
    def check(self,name):
        v=subprocess.run(['node',str(HERE/'contract.mjs'),name],capture_output=True,timeout=8);self.assertEqual(v.returncode,0,v.stderr.decode()[:400])
    def test_exact(self):self.check('exact')
    def test_deny(self):self.check('deny')
    def test_cross_scope(self):self.check('cross_scope')
    def test_wrong_log(self):self.check('wrong_log')
    def test_not_user(self):self.check('not_user')
    def test_other_message(self):self.check('other_message')
    def test_unsafe_name(self):self.check('unsafe_name')
    def test_stream_error(self):self.check('stream_error')
    def test_bad_bytes(self):self.check('bad_bytes')
    def test_oversize(self):self.check('oversize')
    def test_revoked_late(self):self.check('revoked_late')
    def test_expired_late(self):self.check('expired_late')
if __name__=='__main__':unittest.main()
