import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/rc1'))
class Local(unittest.TestCase):
    def test_open_question_not_a_canned_answer(self):
        import model as m
        a=[{'role':'system','content':'岗位规则'},{'role':'user','content':'不是预设的问题：蓝莓茶怎么介绍？'}];sent=[]
        def http(path,body=None):sent.append((path,body));return {'model':m.MODEL,'done':True,'message':{'role':'assistant','content':'可先介绍香气。'}}
        with patch.object(m,'http',http):self.assertEqual(m.infer(a),'可先介绍香气。')
        self.assertEqual(sent[0][0],'/api/chat');self.assertEqual(sent[0][1]['messages'],a);self.assertEqual(sent[0][1]['model'],m.MODEL)
    def test_nontext_or_override_never_reaches_inference(self):
        import model as m
        for messages in [[],[{'role':'system','content':'s'},{'role':'user','content':'q','tool_calls':[1]}],[{'role':'system','content':'s'},{'role':'assistant','content':'q'}]]:
            with patch.object(m,'http') as h,self.assertRaises(ValueError):m.infer(messages)
            h.assert_not_called()
    def test_private_monitor_does_not_forward_unadmitted_text(self):
        import model as m
        b=m.Mailbox();b.admit('一句新问题');self.assertRaises(ValueError,b.publish,[{'role':'system','content':'s'},{'role':'user','content':'另一句'}]);self.assertIsNone(b.take()['work'])
if __name__=='__main__':unittest.main()
