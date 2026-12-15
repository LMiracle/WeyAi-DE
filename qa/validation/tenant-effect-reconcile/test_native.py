import json,re,subprocess,sys,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'qa/verification'));import ledger
class Native(unittest.TestCase):
    def test_read_only_work_database_settles_only_the_matching_unknown(self):
        k='tenant.effect-reconcile-native.v1';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp;self.assertTrue((dest/'start.json').exists() and not (dest/'result.json').exists());proc=subprocess.run([sys.executable,'-IB',str(HERE/'run.py'),'accept'],cwd=ROOT,capture_output=True,timeout=412);m=re.search(rb'qa/validation/tenant-effect-reconcile/evidence/([a-f0-9]{16})',proc.stdout);self.assertIsNotNone(m);p=HERE/'evidence'/m[1].decode()/'receipt.json';v=ledger.load(p);ledger.dump(dest/'scene.json',dict(path=p.relative_to(ROOT).as_posix(),sha256=ledger.digest(p),exit_code=proc.returncode,phase=v['phases'],error=v.get('error'),cleanup=v['cleanup_verified']));self.assertEqual((proc.returncode,v['scope_exit'],v['sources_unchanged'],v['cleanup_verified']),(0,0,True,True));self.assertEqual(v['result']['reconciled'],1);self.assertEqual(v['result']['missing_unknown'],1);self.assertEqual(v['result']['business_rows'],1)
if __name__=='__main__':unittest.main()
