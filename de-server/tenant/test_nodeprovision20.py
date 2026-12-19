import tempfile,unittest,os
from pathlib import Path
from unittest.mock import patch
from provision16 import Provision

class NodeProvision(unittest.TestCase):
    def setUp(self):
        p=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,{'DE_DSH16':'1','DE_SLOTS':'http://worker1:8080','DE_IM_URL':'http://im'},clear=True))
        self.control=Provision(Path(p));self.node='a'*32
        self.control.fleet.reserve('a','owner',dict(name='occupied',role='demo'))
        self.actor=dict(tenant='a',role='admin');self.directory=dict(members=[dict(id='owner',active=True)])
        self.request=dict(nodeId=self.node,requestId='1'*32,name='接待',role='销售',owner='owner',modelName='qwen2.5:1.5b')
        self.calls=[]
        self.control.allocate_node=self.allocate
        self.control.submit_node=self.submit
    def allocate(self,t,n):
        if n!=self.node:raise ValueError('NODE_OFFLINE')
        return 'sha256:'+'a'*64
    def submit(self,slot,op,boot):
        self.calls.append((slot,op,boot));return dict(id=slot['id'],status='pending',taskId='qa')
    def onboard(self,**kw):return self.control.dispatch(self.actor,'onboard',dict(self.request,**kw),self.directory)
    def test_full(self):
        with patch('provision16.post',return_value=dict(workspace='a',assignment='qa',renewalKey='0'*64)) as send:
            result=self.onboard();self.assertEqual(result['status'],'pending')
            self.assertEqual(self.onboard()['id'],result['id']);self.assertEqual(send.call_count,1)
            with self.assertRaisesRegex(ValueError,'CONFLICT'):self.onboard(name='变更')
        slot,op,boot=self.calls[0];self.assertEqual(op,'activate');self.assertNotIn('nodeId',boot['profile'])
        self.assertEqual(slot['profile']['nodeId'],self.node);self.assertEqual(boot['employee'],result['id'])
        self.assertEqual(len(self.control.fleet.list('a')),2)
    def test_offline(self):
        with self.assertRaisesRegex(ValueError,'NODE_OFFLINE'):self.onboard(nodeId='b'*32)
        self.assertEqual(len(self.control.fleet.list('a')),1)
