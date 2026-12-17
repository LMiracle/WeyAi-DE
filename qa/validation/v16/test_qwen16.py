import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/runtime16'))
from local_provider import qwen_stream

def packet(delta):return b'data: '+json.dumps({'choices':[{'delta':delta}]}).encode()+b'\n'
class Stream(unittest.TestCase):
    def test_tool_turn_budget(self):
        from local_provider import local_limit
        body={'tools':[{'type':'function'}], 'messages':[{'role':'user'}]}
        self.assertEqual(local_limit('qwen3:4b',body),4096)
        body['messages'].append({'role':'tool'})
        self.assertEqual(local_limit('qwen3:4b',body),4096)
        self.assertEqual(local_limit('qwen2.5:1.5b',body),512)
        self.assertEqual(local_limit('qwen3:4b',{'messages':body['messages']}),512)
        body['messages'].append({'role':'user'})
        self.assertEqual(local_limit('qwen3:4b',body),4096)
    def test_split(self):
        tail=[b'data: {"choices":[],"usage":{"prompt_tokens":2,"completion_tokens":3}}\n',b'data: [DONE]\n']
        lines=[packet(dict(content=s)) for s in ['PRIVATE','</th','ink>','JUNI','PER']]+tail
        out=list(qwen_stream(lines));self.assertNotIn(b'PRIVATE',b''.join(out));self.assertEqual(out[-2:],tail)
        self.assertEqual(''.join(json.loads(row[6:])['choices'][0]['delta'].get('content','') for row in out[:-2]),'JUNIPER')
    def test_truncated(self):
        out=list(qwen_stream([packet(dict(content='PRIVATE')),b'data: [DONE]\n']))
        self.assertNotIn(b'PRIVATE',b''.join(out))
    def test_tools(self):
        x=packet(dict(tool_calls=[{'index':0}]))
        self.assertIn(x,list(qwen_stream([x])))
if __name__=='__main__':unittest.main()
