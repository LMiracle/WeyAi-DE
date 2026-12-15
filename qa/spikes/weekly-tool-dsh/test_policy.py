import unittest,copy,json
from policy import *
from sdk import Gate
from peer import chunks

class TestEgress(unittest.TestCase):
    def setUp(self):
        self.one={**OPTIONS,'messages':[{'role':'system','content':PERSONA},user(Q_TOTAL),user(REMINDER)],'tools':[copy.deepcopy(TOOL)]}
        self.call={'id':'call_model','args':{'dataset':'weekly-sales','view':'total'}};self.result='{"sales":11,"refunds":2,"net":9}'
        self.two=copy.deepcopy(self.one);self.two['messages']+= [{'role':'assistant','content':None,'tool_calls':[{'type':'function','id':self.call['id'],'function':{'name':NAME,'arguments':json.dumps(self.call['args'])}}]}, {'role':'tool','tool_call_id':self.call['id'],'content':self.result}]
    def test_projection(self):
        b=gate(self.one,[],Q_TOTAL);self.assertEqual(b['messages'],[{'role':'user','content':Q_TOTAL}]);self.assertNotIn('tool_choice',b)
        b=gate(self.two,[],Q_TOTAL,self.call,self.result);self.assertEqual(b['messages'][1:],self.two['messages'][-2:]);self.assertNotIn('/tmp',str(b))
    def test_no_extra_fields(self):
        for key,val in [('tool_choice','required'),('metadata',{'org':'A'}),('user','deployment'),('store',0)]:
            with self.subTest(key=key), self.assertRaises(Gate):gate({**self.one,key:val},[],Q_TOTAL)
    def test_exact_tools_and_args(self):
        for change in (lambda w:w['tools'].append(copy.deepcopy(TOOL)),lambda w:w['tools'][0]['function']['parameters']['properties'].update(session={'type':'string'}),lambda w:w['tools'][0]['function'].update(description='private context')):
            w=copy.deepcopy(self.one);change(w)
            with self.assertRaises(Gate):gate(w,[],Q_TOTAL)
    def test_transcript_and_provenance(self):
        for change in (lambda w:w['messages'][1]['content'].append({'type':'text','text':'note'}),lambda w:w['messages'][-2].update(reasoning_content='internal'),lambda w:w['messages'][-1].update(content='secret'),lambda w:w['messages'][-2]['tool_calls'][0].update(id='other'),lambda w:w['messages'].insert(2,user('prior history'))):
            w=copy.deepcopy(self.two);change(w)
            with self.assertRaises(Gate):gate(w,[],Q_TOTAL,self.call,self.result)
    def test_reject_extra_calls_and_partial_sse(self):
        c={'index':0,'type':'function','id':'call1','function':{'name':NAME,'arguments':'{}'}}
        for data in (chunks({'tool_calls':[c,c]},'tool_calls'),chunks({'content':'x'},'stop').replace(b'[DONE]',b'')):
            with self.assertRaises((Gate,ValueError)):clean_response(200,'text/event-stream',data)
if __name__=='__main__':unittest.main()
