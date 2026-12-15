from pathlib import Path
import unittest,subprocess
HERE=Path(__file__).resolve().parent
class HistoricalProjection(unittest.TestCase):
    def check(self,k):
        p=subprocess.run(['node',str(HERE/'contract.mjs'),k],capture_output=True,timeout=8);self.assertEqual(p.returncode,0,p.stderr.decode()[:420])
    def test_prepared(self):self.check('prepared')
    def test_published(self):self.check('published')
    def test_status_is_not_artifact(self):self.check('status_is_not_artifact')
    def test_different_session(self):self.check('different_session')
    def test_no_custom_generation(self):self.check('no_custom_generation')
    def test_no_new_turn(self):self.check('no_new_turn')
    def test_wrong_origin(self):self.check('wrong_origin')
    def test_wrong_content(self):self.check('wrong_content')
    def test_no_effects(self):self.check('no_effects')
if __name__=='__main__':unittest.main()
