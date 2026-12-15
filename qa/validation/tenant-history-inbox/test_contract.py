from pathlib import Path
import subprocess,unittest
class Handoff(unittest.TestCase):
    def check(self,name):
        p=subprocess.run(["node",str(Path(__file__).with_name("contract.mjs")),name],capture_output=True,timeout=12);self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
    def test_dedup(self):self.check('dedup')
    def test_scope(self):self.check('scope')
    def test_edited(self):self.check('edited')
    def test_rollback(self):self.check('rollback')
    def test_race(self):self.check('race')
    def test_legacy(self):self.check('legacy')
if __name__=='__main__':unittest.main()
