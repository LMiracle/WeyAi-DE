import runpy,unittest
from pathlib import Path
H=Path(__file__).resolve().parent

def src(s):return {'org_id':'A','employee':'A-sales','conversation':'dm-'+s,'message_id':'src-'+s,'author':s,'text':'帮我汇总本周销售。' if s=='A-requester' else '帮我按区域汇总本周销售。'}
def midpoint():return {'origins':[src('A-requester'),src('A-peer')],'questions':['q-one','q-two'],'managerDm':'dm-m','ambiguousId':'m-a','clarifyId':'m-c','sqlVerified':True,'decision':'clarify'}
def choice():return {'action':'resume','originDm':'dm-A-peer','originId':'src-A-peer','requesterId':'A-peer','questionId':'q-two','decisionId':'m-d'}
class Binding(unittest.TestCase):
 def setUp(self):self.module=runpy.run_path(str(H/'binding.py'))
 def test_requires_verified_ambiguity_checkpoint_before_enabling_tools(self):
  for bad in [dict(decision='resume'),dict(sqlVerified=False),dict(questions=['q-one','q-one']),dict(origins=[src('A-peer'),src('A-peer')])]:
   with self.assertRaises(ValueError):self.module['bind'](dict(midpoint(),**bad),choice())
 def test_wrong_origin_owner_quote_or_replayed_confirmation_never_dispatches(self):
  for bad in [dict(originDm='dm-A-requester'),dict(originId='src-A-requester'),dict(questionId='q-one'),dict(requesterId='A-requester'),dict(action='clarify'),dict(decisionId='m-a')]:
   with self.assertRaises(ValueError):self.module['bind'](midpoint(),dict(choice(),**bad))
 def test_right_quote_selects_only_that_conversation(self):
  x=self.module['bind'](midpoint(),choice());self.assertEqual(x['origin'],src('A-peer'));self.assertEqual(x['other'],src('A-requester'));self.assertTrue(x['sid'].startswith('de-'))
if __name__=='__main__':unittest.main(verbosity=2)
