import json,runpy,unittest
from pathlib import Path
from unittest.mock import Mock
H=Path(__file__).resolve().parent

def event(author='A-requester',dm='dm-r',mid='m-r',text='帮我汇总本周销售。',**kw):
 d=dict(org_id='A',employee='A-sales',author=author,conversation=dm,message_id=mid,text=text);d.update(kw);return d

def mgr(**kw):
 d=event('A-manager','dm-o','m-o','是，按退款日，单列退款。 SYNTH-A-MANAGER-ONLY',question_id='q-1',reply_to='q-1');d.update(kw);return d

def follow(**kw):
 d=event(dm='dm-r',mid='m-f',text='再按区域拆开。');d.update(kw);return d

class Policy(unittest.TestCase):
 def setUp(self):
  self.p=runpy.run_path(str(H/'policy.py'));self.reader=Mock(return_value=({'sales':19,'refunds':3,'net':16},{'audit':'ok'}));self.start=self.p['Discussion'];self.t=self.start(event(),self.reader)
 def test_invalid_initial_never_selects_scope(self):
  for changes in [dict(org_id='B'),dict(employee='A-finance'),dict(author='A-peer'),dict(conversation='../outside')]:
   with self.assertRaises(ValueError):self.start(event(**changes),self.reader)
  self.reader.assert_not_called()
 def test_before_manager_no_reads(self):
  for turn in [event(),follow()]:
   with self.assertRaises(ValueError):self.t.facts(turn,'total')
  self.reader.assert_not_called()
 def test_unverified_manager_or_ambiguous_never_unlocks(self):
  for changes in [dict(org_id='B'),dict(author='A-backup'),dict(author='A-peer'),dict(reply_to=None),dict(reply_to='q-else'),dict(conversation='dm-r'),dict(text='扣除'),dict(question_id='m-o',reply_to='m-o')]:
   with self.assertRaises(ValueError):self.t.confirm(mgr(**changes))
  self.reader.assert_not_called()
 def test_only_summary_crosses_dm_and_facts_from_reader(self):
  decision=self.t.confirm(mgr());self.assertEqual(decision,'负责人已确认：按退款日统计，退款单列。');self.assertNotIn('SYNTH',decision);self.assertEqual(self.t.facts(event(),'total'),dict(stage='total',sales=19,refunds=3,net=16));self.reader.assert_called_once_with('total');self.assertEqual(len(self.t.audits),1)
 def test_recipient_recheck_does_not_read_wrong_scope(self):
  self.t.confirm(mgr())
  for changes in [dict(author='A-peer'),dict(org_id='B'),dict(conversation='dm-other'),dict(message_id='other'),dict(employee='A-finance')]:
   with self.assertRaises(ValueError):self.t.facts(event(**changes),'total')
  with self.assertRaises(ValueError):self.t.facts(event(),'../expected.json')
  self.reader.assert_not_called()
 def test_region_only_on_same_followup_after_total(self):
  self.t.confirm(mgr());self.t.facts(event(),'total');self.reader.reset_mock()
  for ev in [follow(conversation='A-group'),follow(author='A-manager'),follow(message_id='m-r'),follow(text='还有呢')]:
   with self.assertRaises(ValueError):self.t.facts(ev,'region')
  self.reader.assert_not_called();self.reader.return_value=({'华东':{'sales':19,'refunds':3,'net':16}},{'audit':'ok'});self.assertEqual(self.t.facts(follow(),'region')['byRegion']['华东']['net'],16)
 def test_egress_not_substring(self):
  facts={'stage':'total','sales':19,'refunds':3,'net':16}; valid='本周销售19元，退款3元，净额16元。';check=self.p['check_answer'];self.assertEqual(check(valid,facts),valid)
  for invalid in [valid+'附：内部备注',valid.replace('16','15'),valid.replace('19','3')]:
   with self.assertRaises(ValueError):check(invalid,facts)

if __name__=='__main__':unittest.main(verbosity=2)
