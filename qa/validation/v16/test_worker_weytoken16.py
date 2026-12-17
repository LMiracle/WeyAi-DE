"""Isolated worker lifecycle with the real grant codec and a synthetic slot key."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'de-client/enterprise16'))
from worker16 import Worker, NativePeer, NativeDirect

URL = 'https://gateway.test/v1'
NAME = 'gpt-6.2-sol'
RUN = subprocess.run
CODEC = '''
import {readFileSync} from 'node:fs';
import {seal,open} from './de-server/tenant/grant16.mjs';
const {scope,packet}=JSON.parse(readFileSync(0,'utf8')), key=Buffer.alloc(32,7);
process.stdout.write(packet ? open(key,scope,packet) : JSON.stringify(seal(key,scope,'fixture-secret')));
'''


def grant(args, **kwargs):
    if args != ['/usr/bin/node','/app/grant16.mjs','open']:
        return RUN(args, **kwargs)
    return RUN(['node','--input-type=module','-e',CODEC], cwd=ROOT, **kwargs)


class WeyTokenWorker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.env = dict(DE_IM_URL='http://localhost', DE_MODEL_URL='http://localhost',
                        DE_INTERNAL_TOKEN='fixture-internal-token', DE_WEYTOKEN_URL=URL)
        self.boot = dict(tenant='t1',employee='A-e',workspace='workspace',group='group',direct='direct',
                         owner='A-owner',nativeOwner='A-owner',computer='c1',assignment='a1',token='runtime-secret',
                         expires=int(time.time())+3600,profile=dict(name='小陈',role='财务',memory='private'),
                         employees=[dict(id='A-e',name='小陈',role='财务')],contact='A-e',
                         weyToken=True,modelName='openai/'+NAME,plugins=['tool-fs'])
        self.boot['sealedGrant'] = self.seal(NAME)
        self.enterContext(patch('subprocess.run', grant))
        self.enterContext(patch.object(NativePeer,'tail',return_value=0))
        self.enterContext(patch.object(NativeDirect,'skip'))

    def seal(self, name):
        data = json.dumps(dict(scope=['t1','A-e',name,URL])).encode()
        return json.loads(grant(['/usr/bin/node','/app/grant16.mjs','open'],input=data,capture_output=True,check=True).stdout)

    def worker(self):
        w = Worker(self.root,self.env)
        self.addCleanup(w.close)
        return w

    def test_activation_restart_renew_resume(self):
        w = self.worker()
        state = w.command('activate',self.boot)
        self.assertTrue(state['sealed'])
        self.assertFalse(state['dshWorkspace'])
        self.assertFalse(hasattr(w.host,'dsh_reply'))
        self.assertNotIn('fixture-secret',w.control.read_text())
        w.close()
        w = self.worker()
        self.assertTrue(w.model.wey_token and w.host.external)
        self.assertEqual(w.model.target,['openai',URL,NAME])
        self.assertEqual(w.model.headers['Authorization'],'Bearer fixture-secret')
        model = w.model
        w.command('activate',dict(self.boot,sealedGrant=self.seal(NAME)))
        with self.assertRaises(ValueError):
            w.command('activate',dict(self.boot,weyToken=False,modelName='qwen2.5:1.5b'))
        self.assertIs(w.model,model)
        w.command('pause',{})
        w.save(boot=dict(w.meta['boot'],expires=1))
        lease = {k:self.boot[k] for k in ('tenant','employee','owner','workspace','nativeOwner','group','direct','computer','assignment','token','expires')}
        self.assertEqual(w.command('renewLease',lease)['status'],'paused')
        self.assertEqual(w.command('resume',{})['status'],'running')
        with patch.object(model.endpoint,'request',return_value={'choices':[{'message':{'content':'ok'}}]}) as send:
            model.infer('m',[dict(role='system',content='private'),dict(role='user',content='current')])
            self.assertNotIn(b'private',send.call_args.args[1])
        w.close()
        self.env['DE_WEYTOKEN_URL']='https://other.test/v1'
        with self.assertRaises(ValueError): self.worker()

    def test_scope_and_url(self):
        w = self.worker()
        for changes in (dict(tenant='t2'),dict(employee='A-other'),dict(modelName='openai/other'),
                        dict(sealedGrant=None),dict(weyToken=1),dict(sealedGrant=self.seal('openai/'+NAME))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                w.select_model(dict(self.boot,**changes))
        for url in ('','http://gateway.test/v1','https://gateway.test','https://@gateway.test/v1',URL+'?x',URL+'/',URL+'#'):
            with self.subTest(url=url), patch.dict(w.model_env,DE_WEYTOKEN_URL=url), self.assertRaisesRegex(ValueError,'EXTERNAL_AUTH_REQUIRED'):
                w.select_model(self.boot)

    def test_workspace_opt_in(self):
        with patch.dict(sys.modules,employee_dsh=unittest.mock.Mock()) as modules:
            w = self.worker()
            boot = dict(self.boot,dshWorkspace=True)
            w.command('activate',boot)
            modules['employee_dsh'].attach.assert_called_once_with(w.host,w.model,boot)
            self.assertTrue(w.model.wey_token)

    def test_legacy_sealed(self):
        self.env.update(DE_MODEL_REMOTE_TENANT='t1',DE_MODEL_REMOTE_NAME=NAME,DE_MODEL_DELIVERY='sealed',
                        DE_MODEL_REMOTE_URL=URL,DE_ALLOW_EXTERNAL_MODEL=URL)
        boot = dict(self.boot,sealedGrant=self.seal('openai/'+NAME))
        del boot['weyToken']
        w = self.worker()
        w.command('activate',boot)
        self.assertIn('keyPin',w.meta)
        w.close()
        self.assertFalse(self.worker().model.wey_token)


if __name__ == '__main__': unittest.main()
