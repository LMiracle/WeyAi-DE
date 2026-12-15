"""New target trust check, independently of a locally consistent install and completed pairing."""
import sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import test_preflight as f

class Signer(unittest.TestCase):
    def setUp(self):self.t=f.DockerTarget(f.B);self.d=f.DesktopRecords(self.t)
    def snap(self,public):
        with patch('docker_target.Desktop',side_effect=self.d.desktop),patch('docker_target.gate',self.d.gate),patch('subprocess.run',side_effect=AssertionError('no engine')):
            return self.t.departure_snapshot(f.T,1,f.B['digest'],computer=f.COMPUTER,room=f.ROOM,expected_public=public)
    def test_registered_key_accepts_fixed_unchanged_inventory(self):self.assertEqual(self.snap('1'*64)['resources_sha256'],f.Snapshot.expected_digest())
    def test_different_valid_target_key_is_rejected(self):
        with self.assertRaisesRegex(f.Problem,'^DOCKER_DEPARTURE_SIGNER_CHANGED$'): self.snap('f'*64)
        self.assertIn('boot_check',self.d.probes)
    def test_missing_expected_signer_never_reads_engine(self):
        with self.assertRaisesRegex(f.Problem,'^DEPARTURE_BINDING$'):self.snap(None)
        self.assertEqual(self.d.calls,[])
if __name__=='__main__':unittest.main(verbosity=2)
