"""Untrusted parent cannot choose a DM or leak extra text into the reply."""
from pathlib import Path
import runpy, unittest
H=Path(__file__).resolve().parent
T='本周销售230元，退款30元，净额200元。'
R='华东：销售150元，退款20元，净额130元；华南：销售80元，退款10元，净额70元。'
class Gate(unittest.TestCase):
    def test_only_disclosed_fields_in_chosen_format(self):
        ok=runpy.run_path(str(H/'driver.py'))['answer_ok']
        self.assertTrue(ok('A-requester',T));self.assertTrue(ok('A-peer',R))
        self.assertTrue(ok('A-requester',T.replace('230元',' 230 元')))
        for author,text in [('A-manager',T),('A-peer',T),('A-requester',R),('A-peer',R.replace('华南','华东')),('A-requester',T+'A-manager'),('A-requester',T+'\n'),('A-requester','--quote')]:
            self.assertFalse(ok(author,text))
if __name__=='__main__':unittest.main()
