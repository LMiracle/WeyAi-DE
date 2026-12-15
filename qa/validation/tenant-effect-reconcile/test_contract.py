from pathlib import Path
import subprocess,unittest
class Reconcile(unittest.TestCase):
    def check(self,name):
        p=subprocess.run(["node",str(Path(__file__).with_name("contract.mjs")),name],capture_output=True,timeout=12);self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
    def test_exact(self):self.check('exact')
    def test_no_claim(self):self.check('no_claim')
    def test_missing(self):self.check('missing')
    def test_absent_file(self):self.check('absent_file')
    def test_conflicts(self):self.check('conflicts')
    def test_auth(self):self.check('auth')
    def test_late(self):self.check('late')
    def test_race(self):self.check('race')
    def test_expired_proof(self):self.check('expired_proof')
    def test_atomic(self):self.check('atomic')
    def test_io(self):self.check('io')
if __name__=='__main__':unittest.main()
