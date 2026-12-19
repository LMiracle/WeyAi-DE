import json,os,shutil,tempfile,subprocess,unittest
from pathlib import Path
from unittest.mock import patch
from provision16 import Provision

class Grant(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.node='a'*32;self.url='https://api.invalid/v1';self.secret='synthetic-local-qa-key'
        self.enterContext(patch.dict(os.environ,dict(DE_NODE_PUBLIC_KEYS=str(self.home),DE_IM_URL='http://im',DE_SLOTS='fixed',DE_WEYTOKEN_URL=self.url,DE_DSH16='1'),clear=False))
        self.cmd={}
        for name in ['server','agent','other']:
            key=self.home/(name+'.key');key.write_bytes(os.urandom(32))
            script=self.home/(name+'.mjs');script.write_text(Path(__file__).with_name('grant16.mjs').read_text().replace('/run/secrets/de_slot_wrap',key.as_posix()))
            self.cmd[name]=[shutil.which('node'),str(script)]
        self.enterContext(patch('provider16.COMMAND',self.cmd['server']))
        self.p=Provision(self.home);self.p.fleet.reserve('t','owner',dict(name='busy',role='QA'))
        self.p.allocate_node=lambda t,n:'sha256:'+'a'*64
        self.sent=[]
        def submit(slot,op,boot):
            self.sent.append(boot);return dict(id=slot['id'],status='pending')
        self.p.submit_node=submit
        self.enterContext(patch('provision16.post',return_value=dict(workspace='t',assignment='assignment',renewalKey='b'*64)))
    def onboard(self,**extra):
        req=dict(nodeId=self.node,requestId='f'*32,owner='owner',name='QA',role='Test',apiKey=self.secret,modelName='openai/gpt-6.2-sol',dshWorkspace=True)
        req.update(extra)
        return self.p.dispatch(dict(role='admin',tenant='t'),'onboard',req,dict(members=[dict(id='owner',active=True)]))
    def test_delivery(self):
        path=self.home/(self.node+'.pub')
        path.write_bytes(subprocess.check_output([*self.cmd['agent'],'public'],input=b'{}'))
        emp=self.onboard()['id'];boot=self.sent[0]
        self.assertNotIn(self.secret,json.dumps(boot));self.assertNotIn(self.secret.encode(),self.p.fleet.path.read_bytes())
        self.assertTrue(boot['dshWorkspace']);self.assertEqual(self.onboard()['id'],emp)
        with self.assertRaisesRegex(ValueError,'CONFLICT'):self.onboard(apiKey='other-key-value')
        with self.assertRaisesRegex(ValueError,'KEY_IN_USE'):self.onboard(name='Another',requestId='e'*32)
        self.assertEqual(len(self.sent),1)
        scope=['t',emp,'gpt-6.2-sol',self.url]
        for name,bound in [('agent',scope),('server',scope),('other',scope),('agent',['t','other',*scope[2:]]),('agent',[*scope[:3],'https://other.invalid/v1'])]:
            p=subprocess.run([*self.cmd[name],'open'],input=json.dumps(dict(scope=bound,packet=boot['sealedGrant'])).encode(),capture_output=True)
            if name=='agent' and bound==scope:self.assertEqual(p.stdout.decode(),self.secret)
            else:self.assertNotEqual(p.returncode,0);self.assertFalse(p.stdout)
    def test_missing(self):
        with self.assertRaisesRegex(ValueError,'NODE_KEY'):self.onboard()
        self.assertEqual(len(self.p.fleet.list('t')),1)
