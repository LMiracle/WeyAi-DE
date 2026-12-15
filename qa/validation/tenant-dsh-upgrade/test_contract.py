from pathlib import Path
import unittest,subprocess
HERE=Path(__file__).resolve().parent
class Projection(unittest.TestCase):
    def verify(self,case):
        p=subprocess.run(['node',str(HERE/'contract.mjs'),case],capture_output=True,timeout=10);self.assertEqual(p.returncode,0,p.stderr.decode()[:400])
    def test_exact(self):self.verify('exact')
    def test_wrong_generation(self):self.verify('wrong_generation')
    def test_wrong_message(self):self.verify('wrong_message')
    def test_wrong_file(self):self.verify('wrong_file')
    def test_wrong_reply(self):self.verify('wrong_reply')
    def test_unfinished(self):self.verify('unfinished')
    def test_discontinuous(self):self.verify('discontinuous')
    def test_read_failure(self):self.verify('read_failure')
    def test_unapproved_effect(self):self.verify('unapproved_effect')
if __name__=='__main__':unittest.main()
