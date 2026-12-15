"""Exercise the product's IM-to-model history boundary; no test users or secrets required."""
from pathlib import Path
import hashlib, sys, unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-client/weekly-addon'))
from weekly_resident import history_for

def row(i,author,body,quote=None,kind='text'):
    return dict(id='m'+str(i),sequence=i,author_id=author,kind=kind,body=body,quoted_message_id=quote)

class History(unittest.TestCase):
    def setUp(self):
        self.rows=[row(1,'owner','你好'),row(2,'emp','你好！','m1'),row(3,'owner','汇总本周销售')];self.receipts={'m2':('m1',*(hashlib.sha256(x.encode()).hexdigest() for x in ('你好','你好！')))}
    def history(self):return history_for(self.rows,'m3','owner','emp',self.receipts)
    def test_origin_only(self):self.assertEqual(history_for(self.rows[:1],'m1','owner','emp',{}),[])
    def test_pair(self):self.assertEqual(self.history(),[{'user':'你好','assistant':'你好！'}])
    def test_untrusted(self):
        for key,val in [('author_id','other'),('body','changed'),('quoted_message_id','m0'),('kind','file'),('sequence',9)]:
            with self.subTest(key=key):
                before=self.rows[1][key];self.rows[1][key]=val
                with self.assertRaises(ValueError):self.history()
                self.rows[1][key]=before
    def test_missing_receipt(self):
        self.receipts.clear()
        with self.assertRaises(ValueError):self.history()
    def test_anchor_not_last(self):
        self.rows.append(row(4,'owner','later'))
        with self.assertRaises(ValueError):self.history()

if __name__=='__main__':unittest.main()
