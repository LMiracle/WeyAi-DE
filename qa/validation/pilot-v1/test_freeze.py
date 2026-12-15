"""Local packaging boundary. Do not start WSL or send messages in this gate."""
from pathlib import Path
import importlib.util, json, sys, tempfile, unittest, zipfile
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'deploy/pilot-v1'))

class Frozen(unittest.TestCase):
    def test_release_inventory_and_hashes(self):
        self.assertIsNotNone(importlib.util.find_spec('freeze'),'missing pilot freezer')
        import freeze
        files=freeze.inventory()
        for path in ('Start.cmd','verify.py','试用操作卡.md','de-server/start-pilot.cmd',
                     'de-server/pilot/maintenance.py','de-server/tenant/app.css','de-client/service/resident.py',
                     'de-im/.t02-cache/runtime/LICENSE','de-im/.t02-cache/tree.index',
                     'dist/pilot-v1-ed18924df7727e7a.zip','dist/pilot-v1-e80ff45216d188a3.zip'):
            self.assertIn(path,files)
        # The native host embeds shell commands that operate on the staged IM tree.
        import re
        script=files['qa/validation/g01/g_im.py'].decode('utf-8')
        embedded=set(re.findall(r'\$project/(de-im/[a-zA-Z0-9_./-]+)',script))
        self.assertTrue(set(('de-im/patches/employee-conditional-send.patch',
                             'de-im/migrations/group-clock.sql')) <= embedded)
        self.assertFalse(embedded-set(files),sorted(embedded-set(files)))
        for name in embedded:
            self.assertEqual(freeze.sha(files[name]),freeze.PINS[name])
        for path in files:
            self.assertNotRegex(path.lower(),r'(^|/)(?:\.env[^/]*|\.git|profile-signers|receipt\.json|runs|[^/]*\.(?:log|pk8|sqlite|pem|key))($|/)')
        self.assertEqual(len(files),len({s.casefold() for s in files}))
        self.assertNotIn(b'git-dir',files['qa/spikes/t03-im-bridge/materialize.py'])
        self.assertEqual(freeze.summary(files)['runtime'],'46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b')

    def test_changed_or_missing_input_fails_before_launch(self):
        self.assertIsNotNone(importlib.util.find_spec('verify'),'missing verifier')
        import verify
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as folder:
            root=Path(folder);doc=root/'entry.py';doc.write_bytes(b'approved')
            verified={'entry.py':verify.digest(doc)}
            verify.check(root,verified)
            doc.write_bytes(b'changed')
            with self.assertRaises(ValueError):verify.check(root,verified)
            with self.assertRaises(ValueError):verify.check(root,{'missing.py':verified['entry.py']})
            with self.assertRaises(ValueError):verify.check(root,{'../entry.py':verified['entry.py']})
            with self.assertRaises(ValueError):verify.check(root,{})

if __name__=='__main__':unittest.main()
