import json,re,subprocess,sys,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'qa/verification'));import ledger
class Native(unittest.TestCase):
    def test_authorized_preview_download_switch_and_revoke_in_one_tab(self):
        k='tenant.attachment-web-browser.v1';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp;self.assertTrue((dest/'start.json').exists() and not (dest/'result.json').exists());proc=subprocess.run([sys.executable,'-IB',str(HERE/'run.py'),'accept'],cwd=ROOT,capture_output=True,timeout=412);m=re.search(rb'qa/validation/tenant-attachment-web/evidence/([a-f0-9]{16})',proc.stdout);self.assertIsNotNone(m);p=HERE/'evidence'/m[1].decode()/'receipt.json';v=ledger.load(p);ledger.dump(dest/'scene.json',dict(path=p.relative_to(ROOT).as_posix(),sha256=ledger.digest(p),exit_code=proc.returncode,phase=v['phases'],error=v.get('error'),cleanup=v['cleanup_verified']));self.assertEqual((proc.returncode,v['scope_exit'],v['sources_unchanged'],v['cleanup_verified']),(0,0,True,True));self.assertEqual(v['result']['successful_downloads'],1);self.assertTrue(v['observations']['browser_final']['preview_removed'])
if __name__=='__main__':unittest.main()
