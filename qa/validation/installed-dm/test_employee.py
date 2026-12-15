import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/employee'))
from employee import origin, recipient, Loopback, Gate
class EmployeeTest(unittest.TestCase):
 def setUp(self):
  self.m={'id':'m-1','company_id':'A','conversation_id':'dm-1','conversation_kind':'direct','author_id':'human-1','author_kind':'human','kind':'text','body':'请汇总。'}
 def test_single_direct_human_input(self):
  self.assertEqual(origin('A','A-sales','dm-1',[self.m],[self.m]),('m-1','human-1','请汇总。'))
 def test_never_select_history_by_recency_or_name(self):
  for ctx,hist in [([],[]),([self.m],[self.m,self.m]),([dict(self.m,company_id='B')],[self.m]),([dict(self.m,conversation_kind='group')],[self.m]),([dict(self.m,author_kind='agent')],[self.m]),([self.m],[dict(self.m,body='edited')])]:
   with self.assertRaises(Gate):origin('A','A-sales','dm-1',ctx,hist)
 def test_departed_human_or_ambiguous_assignment(self):
  h={'id':'human-1','kind':'human'};a={'id':'A-sales','kind':'agent'};args=(a['id'],h['id'],[h,a]);self.assertTrue(recipient(*args,[h,a],[a]));self.assertFalse(recipient(*args,[a],[a]));self.assertFalse(recipient(*args,[a,h],[a,a]))
 def test_device_token_cannot_be_routed_outside_local_fixture(self):
  for b in ['https://example.com','http://localhost:8080','http://127.0.0.1:42@foo','http://127.0.0.1:99999']:
   with self.assertRaises(Gate):Loopback(b,'A')
if __name__=='__main__':unittest.main()
