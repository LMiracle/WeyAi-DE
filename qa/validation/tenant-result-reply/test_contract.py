from pathlib import Path
import subprocess,unittest
class Delivery(unittest.TestCase):
    def check(self,name):
        p=subprocess.run(["node",str(Path(__file__).with_name("contract.mjs")),name],capture_output=True,timeout=12);self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
    def test_unknown(self):self.check('unknown')
    def test_scope(self):self.check('scope')
    def test_normal(self):self.check('normal')
    def test_missing(self):self.check('missing')
    def test_corrupt(self):self.check('corrupt')
    def test_verify(self):self.check('verify')
    def test_race(self):self.check('race')
    def test_revoked(self):self.check('revoked')
    def test_stale(self):self.check('stale')
if __name__=='__main__':unittest.main()
