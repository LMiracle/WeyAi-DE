"""A real empty mailbox returns a non-empty envelope. Do not starve finance."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/team'))
import launch,control

class Mail(unittest.TestCase):
    def test_empty_sales_does_not_mask_finance(self):
        boxes={e:launch.model.Mailbox() for e in ('A-sales','A-finance')}
        self.assertEqual(control.take_model(boxes),{'work':None})
        box=boxes['A-finance'];box.job=dict(id='probe',messages=[],taken=False,done=False)
        self.assertEqual(control.take_model(boxes),{'work':dict(employee='A-finance',id='probe',messages=[])})
        self.assertEqual(control.take_model(boxes),{'work':None})

if __name__=='__main__':unittest.main()
