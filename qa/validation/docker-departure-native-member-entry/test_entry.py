from pathlib import Path
import subprocess,sys,unittest
HERE=Path(__file__).resolve().parent
class Gate(unittest.TestCase):
    def case(self,name):
        r=subprocess.run(['node',str(HERE/'policy.test.mjs'),name],capture_output=True,timeout=12);self.assertEqual(r.returncode,0)
    def test_exact(self):self.case('exact')
    def test_routes(self):self.case('routes')
    def test_principals(self):self.case('principals')
    def test_methods(self):self.case('methods')
    def test_scope(self):self.case('scope')
    def test_invalid(self):self.case('invalid')
if __name__=='__main__':unittest.main()
