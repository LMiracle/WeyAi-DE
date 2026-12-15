import json,re,subprocess,sys,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'qa/verification'));import ledger
class Native(unittest.TestCase):
    def test_browser_cancel_confirm_refresh_and_later_placement(self):
        k='tenant.handoff-console-native.v1';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp;self.assertTrue((dest/'start.json').exists() and not (dest/'result.json').exists());proc=subprocess.run([sys.executable,'-IB',str(HERE/'run.py'),'accept'],cwd=ROOT,capture_output=True,timeout=412);m=re.search(rb'qa/validation/tenant-handoff-console/evidence/([a-f0-9]{16})',proc.stdout);self.assertIsNotNone(m);p=HERE/'evidence'/m[1].decode()/'receipt.json';v=ledger.load(p);ledger.dump(dest/'scene.json',dict(path=p.relative_to(ROOT).as_posix(),sha256=ledger.digest(p),exit_code=proc.returncode,phase=v['phases'],error=v.get('error'),cleanup=v['cleanup_verified']));self.assertEqual((proc.returncode,v['scope_exit'],v['sources_unchanged'],v['cleanup_verified']),(0,0,True,True));self.assertEqual(v['result']['im_guarded_posts'],1);self.assertEqual(v['result']['explicit_checks'],2)
if __name__=='__main__':unittest.main()
