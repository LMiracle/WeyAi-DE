import json,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/rc1'));import payload
class Archive(unittest.TestCase):
    def test_published_candidate_leaves(self):self.assertEqual(set(payload.read()),set(payload.FILES))
    def test_one_changed_byte_rejected_before_extract(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as d:
            path=Path(d)/'changed.deb';raw=bytearray(payload.ARCHIVE.read_bytes());raw[-1]^=1;path.write_bytes(raw)
            with self.assertRaisesRegex(ValueError,'RC1_PACKAGE_MISMATCH'):payload.read(path)
if __name__=='__main__':unittest.main()
