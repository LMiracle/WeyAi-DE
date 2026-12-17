from pathlib import Path
import sys,unittest,secrets
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/resident'))
from employee_runtime import Runtime

class Provision(unittest.TestCase):
    def test_install_restore_remove(self):
        nonce=secrets.token_hex(8)
        rt=Runtime(nonce)
        self.assertFalse(rt.exists())
        try:
            versions=rt.ensure()
            print('versions',versions,flush=True)
            self.assertIn('Python 3.12',versions)
            self.assertIn('v24.',versions)
            self.assertIn('bash',versions)
            result=rt.run('python3 -c "import openpyxl; print(openpyxl.__version__)"',{})
            self.assertIn('3.1.5',result[1]);self.assertEqual(result[0],0)
            fresh=Runtime(nonce);self.assertEqual(fresh.ensure(),versions)
            self.assertIn('3.1.5',fresh.run('python3 -c "import openpyxl; print(openpyxl.__version__)"',{},repair=False)[1])
            self.assertNotEqual(fresh.run('python3 -c "import not_approved"',{})[0],0)
        finally:
            if rt.exists():rt.remove()
        self.assertFalse(rt.exists())

if __name__=='__main__':unittest.main()
