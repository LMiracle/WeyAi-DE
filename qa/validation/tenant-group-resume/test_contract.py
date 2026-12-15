from pathlib import Path
import subprocess,unittest
class Resume(unittest.TestCase):
    def check(self,name):
        p=subprocess.run(["node",str(Path(__file__).with_name("contract.mjs")),name],capture_output=True,timeout=10);self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
    def test_authorized(self):self.check('authorized')
    def test_scope(self):self.check('scope')
    def test_failure(self):self.check('failure')
    def test_late(self):self.check('late')
    def test_concurrent(self):self.check('concurrent')
if __name__=='__main__':unittest.main()
