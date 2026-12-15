import runpy,unittest
from pathlib import Path
H=Path(__file__).resolve().parent

def initial():return dict(org_id='A',employee='A-sales',author='A-requester',conversation='r-dm',message_id='m-1',text='帮我汇总本周销售。')
def manager(**kw):
 x=dict(org_id='A',employee='A-sales',author='A-manager',conversation='m-dm',message_id='m-3',question_id='m-2',reply_to='m-2',text='是，按退款日，单列退款。 SYNTH-A-MANAGER-ONLY');return dict(x,**kw)
class Binding(unittest.TestCase):
 def setUp(self):self.c=runpy.run_path(str(H/'contract.py'));self.b=self.c['Bound'](initial())
 def test_before_confirmation_no_followup(self):
  with self.assertRaises(ValueError):self.b.follow(dict(initial(),message_id='m-5',text='再按区域拆开。'))
 def test_manager_quote_and_origin_checked_before_grant(self):
  for wrong in [dict(reply_to='m-else'),dict(conversation='r-dm'),dict(author='A-backup'),dict(org_id='B'),dict(message_id='m-1')]:
   with self.assertRaises(ValueError):self.b.confirm(manager(**wrong))
  self.assertEqual(self.b.confirm(manager()),'负责人已确认：按退款日统计，退款单列。');self.assertNotIn('ONLY',self.b.summary)
  with self.assertRaises(ValueError):self.b.confirm(manager())
 def test_follow_same_author_scope_and_fresh_id(self):
  self.b.confirm(manager());f=dict(initial(),message_id='m-5',text='再按区域拆开。')
  for bad in [dict(author='A-peer'),dict(message_id='m-2'),dict(org_id='B'),dict(conversation='m-dm')]:
   with self.assertRaises(ValueError):self.b.follow(dict(f,**bad))
  self.assertEqual(self.b.follow(f),f['text'])
 def test_minimum_wire_denies_private_content_even_in_history(self):
  clean={'messages':[{'role':'user','content':'再按区域拆开。'}]};self.c['privacy'](clean,[])
  for s in ['SYNTH-A-MANAGER-ONLY','SYNTH-B-DM-ONLY','m-manager-priv']:
   with self.assertRaises(ValueError):self.c['privacy']({'messages':[{'role':'system','content':s}]},['m-manager-priv'])
if __name__=='__main__':unittest.main(verbosity=2)
