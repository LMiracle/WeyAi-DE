import json,os,unittest
from unittest.mock import patch
import test_nodes20

class InstallAPI(test_nodes20.NodeFixture):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,DE_NODE_INSTALL='1',DE_NODE_PUBLIC_ORIGIN='https://server.test',DE_NODE_TARGETS='fixture'))
        super().setUp()
        self.body=dict(tenantId=self.a,name='部署节点01',target='linux-demo',requestId='a'*32)
        self.invites=[]
    def submit(self):return self.api('nodeInstall',self.body)
    def jobs(self,t=None):return self.api('nodeInstallList',dict(tenantId=t or self.a))['jobs']
    def cycle(self,mode='ok'):
        def stage(t,target,invite,guard):
            self.invites.append(invite);guard('uploading');guard('staged')
            if mode=='revoke':self.api('nodeRevoke',dict(tenantId=t,nodeId=invite['nodeId']))
            guard('installing')
            if mode=='lost':raise TimeoutError()
        with patch('nodeinstall20.probe',return_value=dict(report=dict(os='Linux',arch='x86_64',systemd=True,python39=True,serviceUser=True,freeKiB=9999999,installed=False))),patch('nodeinstall20.transfer',side_effect=stage):
            self.s.installations.tick()
    def test_scope_and_receipt(self):
        first=self.submit();self.assertEqual(first,self.submit());self.assertEqual(self.jobs(self.b),[])
        self.api('nodeInstall',dict(self.body,name='other'),409)
        self.api('nodeInstall',dict(self.body,command='ignored'),400)
        self.api('nodeInstallRetry',dict(tenantId=self.b,id=first['id']),404)
        self.cycle();j=self.jobs()[0];self.assertEqual(j['stage'],'waiting')
        invite=self.invites[0];self.assertNotIn(invite['token'],json.dumps(j))
        self.api('node/register',dict(invite,requestId='b'*32,publicKey=self.reg['publicKey']))
        self.assertEqual(self.jobs()[0]['stage'],'waiting')
        self.api('node/report',dict(self.msg,nodeId=j['nodeId']))
        self.assertEqual(self.jobs()[0]['stage'],'online')
        self.stop();self.boot();self.assertEqual(self.jobs()[0]['stage'],'online')
    def test_retry_before_install(self):
        first=self.submit()
        with patch('nodeinstall20.probe',side_effect=ValueError('SSH_HOST_KEY_MISMATCH')):self.s.installations.tick()
        self.assertEqual(self.jobs()[0]['error'],'SSH_HOST_KEY_MISMATCH')
        self.api('nodeInstallRetry',dict(tenantId=self.a,id=first['id']));self.cycle();self.assertEqual(self.jobs()[0]['attempt'],2)
    def test_lost_ack_no_repeat(self):
        first=self.submit();self.cycle('lost');self.stop();self.boot();self.cycle()
        self.assertEqual(len(self.invites),1);self.assertEqual(self.jobs()[0]['stage'],'unknown')
        self.api('nodeInstallRetry',dict(tenantId=self.a,id=first['id']),409)
    def test_revoke_before_activation(self):
        self.submit();self.cycle('revoke');self.assertEqual(self.jobs()[0]['stage'],'revoked')
