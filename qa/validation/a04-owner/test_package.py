import io,sys,unittest,zipfile,tempfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'))
import decision_delivery as dd
class Release(unittest.TestCase):
    def test_same_bytes_all_four(self):
        blob=dd.package(ROOT/'de-client/conversation');files=dd.unpack(blob,hashlib.sha256(blob).hexdigest());self.assertEqual(blob,dd.package(ROOT/'de-client/conversation'));self.assertEqual(set(files),set(dd.NAMES));self.assertTrue(all(v==(ROOT/'de-client/conversation'/k).read_bytes() for k,v in files.items()))
    def test_wrong_pin_and_extra_members(self):
        blob=dd.package(ROOT/'de-client/conversation');changed=io.BytesIO(blob)
        with zipfile.ZipFile(changed,'a') as z:z.writestr('unreviewed.txt','x')
        for body,pin in [(blob,'0'*64),(changed.getvalue(),hashlib.sha256(changed.getvalue()).hexdigest())]:
            with self.assertRaises(ValueError):dd.unpack(body,pin)
if __name__=='__main__':unittest.main()
