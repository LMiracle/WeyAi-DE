import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/runtime16'))
from local_provider import qwen_stream

def packet(delta):return b'data: '+json.dumps({'choices':[{'delta':delta}]}).encode()+b'\n'
class Stream(unittest.TestCase):
    def test_read_envelope(self):
        from local_provider import clean_read_windows
        def model(text,tool='read'):
            msgs=[dict(role='assistant',tool_calls=[dict(id='t',function={'name':tool})]),dict(role='tool',tool_call_id='t',content=text)]
            clean_read_windows(msgs);return msgs[-1]['content']
        def wrap(lines,n):return f'<path>report.txt</path>\n<type>file</type>\n<content>\n{lines}\n\n(End of file - total {n} lines)\n</content>'
        self.assertEqual(model(wrap('1: QA123456',1)),'QA123456')
        self.assertEqual(model(wrap('1: 1: real\n2:   B\n3: ',3)),'1: real\n  B\n')
        for text in (wrap('2: x',2),wrap('1: x\n3: y',2),wrap('1: x',2),'1: real',wrap('1: x',1).replace('End of file','Output capped')):
            self.assertEqual(model(text),text)
        self.assertEqual(model(wrap('1: A',1),'bash'),wrap('1: A',1))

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
