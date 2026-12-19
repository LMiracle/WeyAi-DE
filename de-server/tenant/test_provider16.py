"""Loopback superadmin writes; synthetic wrap, real Node crypto, simulated IM/slots."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from console16 import serve
import test_platform16 as platform
ROOT = platform.ROOT
from provision16 import Provision

URL = 'https://gateway.invalid/v1'
KEY = 'synthetic-test-only-key'
MODEL = 'openai/gpt-6.2-sol'


class Provider(unittest.TestCase):
    api = platform.PlatformConsole.api
    team = platform.PlatformConsole.team

    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.wrap = self.data/'wrap'
        self.wrap.write_bytes(os.urandom(32))
        script = self.data/'grant16.mjs'
        script.write_text(Path(__file__).with_name(script.name).read_text(encoding='utf8').replace(
            '/run/secrets/de_slot_wrap', self.wrap.as_posix()), encoding='utf8')
        self.cmd = [shutil.which('node'), str(script)]
        self.enterContext(patch.dict(os.environ, DE_IM_URL='im', DE_SLOTS='a,b', DE_DSH16='1', DE_WEYTOKEN_URL=URL))
        for k in list(os.environ):
            if k.startswith('DE_MODEL_REMOTE_'):del os.environ[k]
        self.sent, self.boot = [], {}
        self.enterContext(patch('provision16.post', side_effect=self.peer))
        self.server = serve(('127.0.0.1', 0), self.data, ROOT, self.sent.append)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.t, _, self.member = self.team()
        self.args = dict(tenantId=self.t, owner=self.member['id'], role='QA', modelName=MODEL, name='test')
        self.enterContext(patch('provider16.COMMAND', self.cmd))

    def peer(self, url, op, data):
        self.assertNotIn(KEY, str(data))
        if op == 'enroll':return dict(workspace=data['tenant'],renewalKey='a'*64)
        if op == 'activate':self.boot[url] = data
        if op == 'retire':return dict(status='retired')
        if op == 'state':
            b = self.boot[url]
            return dict(status='running', employee=b['employee'], provider='openai', modelName='gpt-6.2-sol',
                        plugins=b['plugins'], sealed=True, dshWorkspace=b.get('dshWorkspace',False),unitFen=0,budgetFen=0)
        return {}

    def test_platform_route(self):
        new='https://relay.invalid/v1'
        self.api('setBaseUrl',self.member['token'],403,url=new)
        self.api('setBaseUrl',status=400,url=new,tenantId=self.t)
        for bad in ['http://host/v1',URL+'?key=x',URL+'#',URL+'/chat/completions','https://user@host/v1','https://host:65536/v1',None]:
            self.api('setBaseUrl',status=400,url=bad)
        self.assertEqual(self.api('state')['provider']['url'],URL)
        self.api('setBaseUrl',url=new+'/')
        self.assertEqual(self.api('state')['provider']['url'],new)
        self.api('onboard',status=400,expectedBaseUrl=URL,apiKey=KEY,**self.args)
        self.api('onboard',expectedBaseUrl=new,apiKey=KEY,**self.args)
        self.assertEqual(self.boot['a']['weyEndpoint'],new)
        self.api('setBaseUrl',url=URL)
        self.assertEqual(self.api('state')['provider']['url'],URL)

    def test_access(self):
        self.api('onboard', self.member['token'], 403, apiKey=KEY, **self.args)
        self.api('onboard', status=400, **self.args)
        for bad in ('', 'bad\nheader', 123, None, 'a'*4097):
            self.api('onboard', status=400, apiKey=bad, **self.args)
        for bad in (dict(modelName='qwen2.5:1.5b'),dict(weyToken=True),dict(dshWorkspace=1),dict(url=URL)):
            self.api('onboard',status=400,apiKey=KEY,**dict(self.args,**bad))
        for url in ('','http://gateway.invalid/v1',URL+'?',URL+'/bad','https://user:pw@gateway.invalid/v1'):
            with patch.dict(os.environ, DE_WEYTOKEN_URL=url):
                self.api('onboard', status=400, apiKey=KEY, **self.args)
        self.wrap.unlink()
        self.api('onboard', status=400, apiKey=KEY, **self.args)
        self.assertEqual(self.api('state',tenantId=self.t)['employees'],[])

    def test_grants(self):
        state = self.api('state', tenantId=self.t)
        self.assertEqual(self.api('state')['provider'],state['provider'])
        self.assertEqual(state['provider'],dict(name='WeyToken',url=URL))
        self.assertEqual(state['remoteModels'],[MODEL])
        self.assertEqual(state['dshWorkspaceModels'],[MODEL])
        for slot,workspace in [('a',False),('b',True)]:
            args = dict(self.args,name=slot,dshWorkspace=workspace)
            if slot=='b':self.api('onboard',status=400,apiKey=KEY+'a',**args)
            result = self.api('onboard',apiKey=KEY+slot,**args)
            boot = self.boot[slot]
            self.assertIs(boot['weyToken'],True)
            self.assertIs(boot.get('dshWorkspace',False),workspace)
            self.assertNotIn('weyToken',boot['profile'])
            scope = [self.t,result['id'],'gpt-6.2-sol',URL]
            for target in (scope,['other',*scope[1:]],[self.t,'wrong',*scope[2:]]):
                proc = subprocess.run(self.cmd+['open'],input=json.dumps(dict(scope=target,packet=boot['sealedGrant'])).encode(),capture_output=True)
                self.assertEqual(proc.stdout,(KEY+slot).encode() if target==scope else b'')
                self.assertEqual(proc.returncode==0,target==scope)
            visible = str((result,self.api('state',tenantId=self.t),self.sent,boot))
            for marker in (KEY,'fingerprint','apiKey'):self.assertNotIn(marker,visible)
        self.assertNotIn(KEY.encode(),(self.data/'fleet.sqlite').read_bytes())

    def test_pending(self):
        with patch('provision16.post',side_effect=ValueError('REMOTE_OFFLINE')):
            self.api('onboard',status=400,apiKey=KEY,**self.args)
        control = Provision(self.data)
        row, = control.fleet.list(self.t)
        self.assertEqual(row['status'],'pending')
        other = self.api('createTenant',name='乙')['id']
        dept = self.api('createDepartment',tenantId=other,name='QA')['id']
        member = self.api('createMember',tenantId=other,name='乙',department=dept)
        args = dict(self.args,tenantId=other,owner=member['id'])
        self.api('onboard',status=400,apiKey=KEY,**args)
        self.api('retry',status=404,tenantId=other,id=row['id'])
        with patch.dict(os.environ,DE_WEYTOKEN_URL='https://other.invalid/v1'):
            self.api('retry',status=400,tenantId=self.t,id=row['id'])
        wrap = self.wrap.read_bytes()
        self.wrap.write_bytes(os.urandom(32))
        self.api('retry',status=400,tenantId=self.t,id=row['id'])
        self.wrap.write_bytes(wrap)
        self.assertFalse(self.boot)
        control.dispatch(dict(role='admin',tenant=self.t),'retry',dict(id=row['id']),dict(members=[dict(id=self.member['id'],active=True)]))
        self.assertTrue(self.boot['a']['weyToken'])
        self.api('retire',tenantId=self.t,id=row['id'])
        self.api('onboard',status=400,apiKey=KEY,**args)
