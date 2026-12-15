"""Offline preflight; a new digest alone never grants additional online calls."""
from pathlib import Path
import os,sys,tempfile,unittest
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from scene import ROOT,ledger
import repair_gate as gate

class Gate(unittest.TestCase):
    def test_reject_missing_opt_in_and_wrong_artifact(self):
        with patch.dict(os.environ,{'WEY_DE_APPROVED_ONLINE_QA':''}):
            with self.assertRaisesRegex(AssertionError,'OPT_IN'):gate.validate('3',gate.ARCHIVE,gate.MANIFEST)
        with self.assertRaisesRegex(AssertionError,'ARTIFACT'):gate.validate('3','0'*64,gate.MANIFEST)
    def test_missing_or_partial_prior_fails_closed(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as tmp:
            base=Path(tmp)
            with self.assertRaisesRegex(AssertionError,'PRIOR'):gate.previous(base)
            (base/'unexpected/3-live-unknown').mkdir(parents=True)
            with self.assertRaisesRegex(AssertionError,'PRIOR'):gate.previous(base)
    def test_draft_parent_exact(self):
        for model in ('1','3'):
            d=gate.draft(model);self.assertEqual(ledger.inspect_run(d),'PASS')
            self.assertEqual(ledger.load(d/'scene.json')['remote_reservations'],0)
    def test_exclusive_single_successor(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as tmp:
            path=gate.claim(Path(tmp),'3')
            self.assertTrue(path.is_dir())
            with self.assertRaises(FileExistsError):gate.claim(Path(tmp),'3')

if __name__=='__main__':unittest.main(verbosity=2)
