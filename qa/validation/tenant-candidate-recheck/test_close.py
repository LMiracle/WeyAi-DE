import subprocess as sp,unittest
from pathlib import Path
class Close(unittest.TestCase):
    def check(self,name):
        p=sp.run(['node',str(Path(__file__).with_name('closed.mjs')),name],capture_output=True,timeout=8);self.assertEqual(p.returncode,0,p.stderr.decode(errors='replace'))
    def test_no_work_after_candidate_invalidated(self):self.check('lost')
    def test_missing_basis_never_exposes_work_result(self):self.check('missing')
if __name__=='__main__':unittest.main()
