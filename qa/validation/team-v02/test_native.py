from pathlib import Path
import json,re,sys,subprocess as sp,unittest
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'qa/verification'));import ledger
class Native(unittest.TestCase):
    def test_two_installed_employees_native_group(self):
        k='team.workbench-native.v2';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());p=sp.run([__import__('os').environ['COMSPEC'],'/d','/c',r'de-server\start-team.cmd','--smoke'],capture_output=True,cwd=ROOT,timeout=545);m=re.search(rb'team evidence: (qa/validation/team-v02/evidence/[a-f0-9]{16})',p.stdout);self.assertIsNotNone(m);f=ROOT/m[1].decode()/'receipt.json';v=ledger.load(f);ledger.dump(dest/'scene.json',dict(path=f.relative_to(ROOT).as_posix(),sha256=ledger.digest(f),exit=p.returncode,stage=v.get('error'),cleanup=v['cleanup']));self.assertEqual(p.returncode,0);self.assertIs(v.get('team_verified'),True)
if __name__=='__main__':unittest.main()