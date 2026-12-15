"""Pin the exact legacy employee program bytes; fail if any original product file drifts."""
import hashlib, json, sys, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/'qa/verification'),str(ROOT/'deploy/pilot-suite')]
import ledger


class Package(unittest.TestCase):
    def test_dual_delivery_preserves_single(self):
        spec = ledger.load(ledger.HERE/'gates.json')['pilot.suite-build.v1']
        fp, identity = ledger.fingerprint(spec)
        run = ledger.RUNS/'pilot.suite-build.v1'/fp
        self.assertEqual(ledger.load(run/'start.json')['identity'],identity)
        self.assertFalse((run/'result.json').exists())
        source = ledger.repo_file(spec['base'])
        self.assertEqual(ledger.digest(source),spec['base_sha256'])
        if (ROOT/'deploy/pilot-suite/build.py').is_file():
            import build
            pack = build.build()
        else:
            pack = source
        with zipfile.ZipFile(source) as before, zipfile.ZipFile(pack) as after:
            names = after.namelist()
            self.assertIn('de-server/start-team.cmd',names,'TEAM_NOT_SHIPPED')
            self.assertEqual(len(names),len(set(i.casefold() for i in names)))
            raw = after.read('manifest.json')
            manifest = json.loads(raw)
            self.assertEqual(set(names),set(manifest['files'])|{'Start.cmd','manifest.json'})
            digest=hashlib.sha256(raw).hexdigest()
            self.assertIn(digest.encode(),after.read('Start.cmd'))
            self.assertEqual(manifest['base'],spec['base_sha256'])
            for name in set(before.namelist())-{'Start.cmd','manifest.json','verify.py','试用操作卡.md'}:
                self.assertEqual(after.read(name),before.read(name),name)
            for name,h in manifest['files'].items():
                self.assertEqual(hashlib.sha256(after.read(name)).hexdigest(),h,name)
            for name,h in spec['roles'].items():
                self.assertEqual(manifest['files'][name],h)
            self.assertEqual(manifest['pins']['team'],spec['roles'])
            self.assertEqual({k:v for k,v in manifest['pins'].items() if k!='team'},json.loads(before.read('manifest.json'))['pins'])
            self.assertEqual(set(manifest['modes']),{'sales','team'})
            ledger.dump(run/'package.json',dict(archive=pack.relative_to(ROOT).as_posix(),archive_sha256=ledger.digest(pack),
                manifest_sha256=digest,pins=manifest['pins'],files=len(names),base=manifest['base']))

if __name__=='__main__':unittest.main()
