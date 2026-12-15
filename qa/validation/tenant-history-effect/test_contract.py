from pathlib import Path
import subprocess,unittest
class Effect(unittest.TestCase):
    def check(self,name):
        p=subprocess.run(["node",str(Path(__file__).with_name("contract.mjs")),name],capture_output=True,timeout=12);self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
    def test_denied(self):self.check('denied')
    def test_pending(self):self.check('pending')
    def test_normal(self):self.check('normal')
    def test_uncertain(self):self.check('uncertain')
    def test_mismatch(self):self.check('mismatch')
    def test_race(self):self.check('race')
    def test_source(self):self.check('source')
if __name__=='__main__':unittest.main()
