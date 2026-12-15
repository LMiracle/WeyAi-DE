from pathlib import Path
import json,re,sys,subprocess as sp,unittest
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'qa/verification'));import ledger
class Native(unittest.TestCase):
    def test_local_model_from_real_workbench_and_member_composer(self):
        k='rc1.workbench-native-first-chat.v1';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp;self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists());p=sp.run([sys.executable,'-IB','-X','utf8','de-server/rc1/launch.py','--smoke'],capture_output=True,cwd=ROOT,timeout=390);m=re.search(rb'rc1 evidence: (qa/validation/rc1-first-chat/evidence/[a-f0-9]{16})',p.stdout);self.assertIsNotNone(m);f=ROOT/m[1].decode()/'receipt.json';v=ledger.load(f);ledger.dump(dest/'scene.json',dict(path=f.relative_to(ROOT).as_posix(),sha256=ledger.digest(f),exit=p.returncode,stage=v.get('error'),cleanup=v['cleanup']));self.assertEqual(p.returncode,0);self.assertIs(v.get('first_chat_verified'),True)
if __name__=='__main__':unittest.main()
