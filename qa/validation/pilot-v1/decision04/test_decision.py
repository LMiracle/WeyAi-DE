"""A-04: verify two concurrent questions against the exact local trial installer."""
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from frozen_trial import ROOT, attempt, extraction, ledger


class Decision04(unittest.TestCase):
    def test_only_second_request_is_confirmed(self):
        run, archive, spec = attempt('pilot.decision04.v1')
        proof = dict(archive=spec['archive_sha256'], stage='draft_prerequisite')
        try:
            prior = ROOT / spec['prerequisite']
            self.assertEqual(ledger.inspect_run(prior), 'PASS')
            draft = ledger.load(prior/'scene.json')
            self.assertEqual((draft['archive'], draft['manifest'], draft['stage'], draft['exit']),
                             (proof['archive'], spec['manifest_sha256'], 'done', 0))
            proof['stage'] = 'extract'
            with extraction(archive, spec, proof) as (root, doc):
                cmd = [sys.executable, '-IB', '-X', 'utf8']
                proof['stage'] = 'verify'
                check = sp.run([*cmd, 'verify.py', proof['manifest']], cwd=root,
                               capture_output=True, timeout=35, check=True)
                self.assertIn(b'Pilot files verified', check.stdout)
                proof['stage'] = 'business'
                p = sp.run([*cmd, str(HERE/'decision.py')], cwd=root, capture_output=True,
                           stdin=sp.DEVNULL, timeout=465)
                proof['exit'] = p.returncode
                match = re.search(rb'pilot evidence: (qa/validation/pilot-v1/evidence/[a-f0-9]{16})', p.stdout)
                self.assertIsNotNone(match, 'LAUNCH_FAILED')
                shutil.copyfile(root / match[1].decode() / 'receipt.json', run/'receipt.json')
                data = ledger.load(run/'receipt.json')
                b = data.get('browser', {})
                proof.update(receipt=ledger.digest(run/'receipt.json'), cleanup=data['cleanup'],
                             private_exit=data.get('private_exit'), error=data.get('error'),
                             ui=b.get('stage'), browser_error=b.get('error'),
                             accepted=len(b.get('ids', [])), model=data.get('local_model'))
                self.assertEqual(p.returncode, 0, str(proof.get('error')))
                self.assertTrue(data['pilot_verified'] and data['closed'])
                self.assertEqual(data['private_result']['im_source'], doc['pins']['cumora'])
                self.assertEqual(data['private']['package']['runtime_sha256'], doc['pins']['runtime'])
                self.assertEqual(data['private']['package']['service_sha256'], spec['employee'])
                self.assertIn(spec['employee'], doc['pins']['employees'].values())
                self.assertEqual(data['local_model']['digest'], spec['model_digest'])
                self.assertTrue(all(ledger.digest(root/k) == h for k, h in doc['files'].items()))
                proof['stage'] = 'readback'
                # Re-evaluate the saved record, never send another question on an audit failure.
                import decision
                proof.update(decision.audit(data))
            self.assertTrue(proof['tree_removed'])
            proof['stage'] = 'done'
        finally:
            ledger.dump(run/'scene.json', proof)


if __name__ == '__main__':
    unittest.main()
