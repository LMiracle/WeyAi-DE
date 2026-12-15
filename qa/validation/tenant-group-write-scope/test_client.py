from pathlib import Path
import subprocess,unittest
class PublicFailure(unittest.TestCase):
    def probe(self,mode):
        proc=subprocess.run(['node',str(Path(__file__).with_name('denials.mjs')),mode],capture_output=True,timeout=8);self.assertEqual(proc.returncode,0,proc.stderr.decode(errors='replace'))
    def test_exact_scoped_denial_is_terminal(self):self.probe('hidden')
    def test_generic_not_found_remains_unknown(self):self.probe('generic')
    def test_unavailable_is_not_resource_denial(self):self.probe('unavailable')
    def test_extra_error_field_is_not_an_authoritative_denial(self):self.probe('polluted')
if __name__=='__main__':unittest.main()
