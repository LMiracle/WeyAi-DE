"""No model, credentials or network; guard the input before forwarding any request."""
import json, runpy, unittest
from pathlib import Path
F=Path(__file__).with_name('bounds.py')
class Bounds(unittest.TestCase):
 def setUp(self):
  self.a={'org_id':'A','employee':'A-sales','author':'A-requester','conversation':'dm-a','message_id':'m-a','text':'Reply with only DE-1111111111111111.'};self.b={**self.a,'author':'A-manager','conversation':'dm-b','message_id':'m-b','text':'Reply with only DE-2222222222222222.'};self.x=runpy.run_path(str(F));self.table=self.x['bind']([self.a,self.b]);self.sa=next(k for k,v in self.table.items() if v['author']=='A-requester');self.body={'model':'deployment-chat','stream':True,'messages':[{'role':'system','content':'QA'},{'role':'user','content':self.a['text']}]}
 def test_positive(self):self.assertEqual(self.x['inspect'](self.table,self.sa,self.body),self.a['text'])
 def test_hidden_foreign_marker_before_projection(self):
  self.body['messages'][0]['content']=self.b['text'];self.assertRaises(ValueError,self.x['inspect'],self.table,self.sa,self.body)
 def test_misrouted_frame(self):self.body['messages'][1]['content']=self.b['text'];self.assertRaises(ValueError,self.x['inspect'],self.table,self.sa,self.body)
 def test_wrong_org_and_duplicate(self):
  for b in [{**self.b,'org_id':'B'},{**self.b,'message_id':'m-a'},{**self.b,'conversation':'dm-a'},{**self.b,'text':self.a['text']}]:self.assertRaises(ValueError,self.x['bind'],[self.a,b])
if __name__=='__main__':unittest.main()
