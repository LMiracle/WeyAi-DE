import json, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from live_relay import sse, Mailbox
from live_release import compose
class Bridge(unittest.TestCase):
    def test_sse(self):
        raw=sse({'choices':[{'message':{'role':'assistant','content':'真实文本'},'finish_reason':'stop'}]})
        frames=[l[6:] for l in raw.splitlines() if l.startswith(b'data: ')]
        self.assertEqual(frames[-1],b'[DONE]');self.assertEqual(json.loads(frames[0])['choices'][0]['delta']['content'],'真实文本')
    def test_tool(self):
        m={'role':'assistant','content':None,'tool_calls':[{'type':'function','id':'call_x','function':{'name':'read_weekly_sales','arguments':'{}'}}]}
        frame=json.loads(sse({'choices':[{'message':m,'finish_reason':'tool_calls'}]}).splitlines()[0][6:]);self.assertEqual(frame['choices'][0]['delta']['tool_calls'][0]['index'],0)
    def test_no_redelivery(self):
        q=Mailbox(); t=q.submit({'model':'deployment-chat'}); d=q.take();self.assertEqual(d['id'],t);self.assertIsNone(q.take());self.assertFalse(q.finish('unrelated',{}));self.assertTrue(q.finish(t,{'x':1}));self.assertEqual(q.wait(t,1),{'x':1});self.assertFalse(q.finish(t,{}))
    def test_approval_pins_base_and_entry(self):
        def build(base,entry):return compose(base,{'live_employee.py': entry,'live_worker.py':'f'*64})
        a=build('b'*64,'a'*64);self.assertNotEqual(a,build('0'*64,'a'*64));self.assertNotEqual(a,build('b'*64,'1'*64));self.assertEqual(a['owner'],'A-backup');self.assertEqual(a['model'],'gpt-6.2-sol')
if __name__=='__main__':unittest.main()
