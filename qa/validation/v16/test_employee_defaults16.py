"""Offline v16 onboarding, DSH preset and legacy usage regression tests."""
import json, os, sqlite3, sys, tempfile, time, unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / d) for d in ('de-server/tenant','de-client/runtime16','de-client/enterprise16')]
from provision16 import Provision
from runtime16 import preset
from worker16 import encode
from model_bridge import ModelBridge
import test_worker16

BASE = ['tool-fs','tool-fs-search','tool-todo']


class Defaults(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, dict(DE_IM_URL='im',DE_SLOTS='one,two',DE_DSH16='1',
            DE_MODEL_REMOTE_TENANT='a',DE_MODEL_REMOTE_NAME='gpt-6.2-sol',DE_MODEL_DELIVERY='sealed',
            DE_MODEL_REMOTE_URL='https://qa.invalid/v1'),clear=True))
        self.p = Provision(self.path)
        self.grant = self.enterContext(patch('provision16.grant16',return_value={'data':'fixture'}))
        self.peer = self.enterContext(patch('provision16.post',side_effect=self.reply))

    def reply(self,url,op,data):
        if op=='enroll':return {'workspace':'a'}
        if op=='activate':self.boot=data
        if op=='state':
            m=self.boot['modelName']
            return dict(status='running',employee=self.boot['employee'],unitFen=0,budgetFen=0,
                plugins=self.boot['plugins'],dshWorkspace=self.boot.get('dshWorkspace',False),
                modelName=m.removeprefix('openai/'),provider='openai' if m.startswith('openai/') else 'ollama',
                sealed='sealedGrant' in self.boot)
        return {}

    def submit(self,tenant='a',**extra):
        return self.p.dispatch(dict(role='admin',tenant=tenant),'onboard',
            dict(name='Lee',role='QA',owner='m',**extra),dict(members=[dict(id='m',active=True)]))['id']

    def test_default(self):
        key=self.submit(dshWorkspace=True)
        self.grant.assert_called_once_with('a',key,'openai/gpt-6.2-sol')
        self.assertEqual(self.boot['plugins'],BASE)
        self.assertNotIn('limit',self.boot['profile'])
        self.assertNotIn('limit',Provision(self.path).fleet.list('a')[0])

    def test_default_text_only(self):
        self.submit()
        self.assertEqual(self.boot['modelName'],'openai/gpt-6.2-sol')
        self.assertEqual(self.boot['plugins'],BASE)
        self.assertNotIn('dshWorkspace',self.boot)

    def test_local_optional(self):
        skill='skill:sales-handoff@1.1.0'
        key=self.submit(modelName='qwen2.5:1.5b',plugins=[skill],limit=1,memory='fact')
        self.assertEqual(self.boot['plugins'],[skill,*BASE])
        self.assertEqual(self.boot['profile']['memory'],'fact')
        self.assertNotIn('limit',self.p.fleet.get('a',key)['profile'])
        self.grant.assert_not_called()

    def test_bash_scope(self):
        with patch.dict(os.environ,DE_LOCAL_MODELS='qwen3:4b'):
            self.p=Provision(self.path)
            with self.assertRaisesRegex(ValueError,'PLUGIN_DENIED'):
                self.submit(modelName='qwen3:4b',plugins=['tool-bash','skill:sales-handoff@1.1.0'])
            self.submit(modelName='qwen3:4b',plugins=['tool-bash'])
            self.assertEqual(self.boot['plugins'],['tool-bash',*BASE])

    def test_fleet_upgrade(self):
        key=self.p.fleet.reserve('a','m',dict(name='Lee',role='QA',limit=1,unitFen=2,budgetFen=4))
        restored=Provision(self.path).fleet.get('a',key)
        self.assertEqual(restored['profile'],dict(name='Lee',role='QA',unitFen=2,budgetFen=4))

    def test_denials(self):
        for opts in [{'tenant':'b'},{'tenant':'b','dshWorkspace':True},{'plugins':['tool-bash'],'dshWorkspace':True},
                     {'plugins':['skill:sales-handoff@1.0.0'],'dshWorkspace':True}]:
            with self.subTest(opts=opts),self.assertRaises(ValueError):self.submit(**opts)
        self.peer.assert_not_called()
        self.assertFalse(self.p.fleet.list('a'))

    def test_preset(self):
        items={p['id']:p for p in preset('worker',BASE)['config']['plugins']}
        self.assertIs(items['tool-todo']['config']['allowParallelInProgress'],False)
        self.assertIs(items['tool-fs-search']['config']['sampleOverCapGlobResults'],False)

    def test_ledger(self):
        b=ModelBridge(self.path,'a'*64,'local',1)
        b.bind_cost(2,206,False);b.activate(time.time()+60)
        for step in range(103):b.receipt(b.reserve_dsh('m-x',step,b.generation),3,2)
        b.close()
        b=ModelBridge(self.path,'a'*64,'local');b.bind_cost(2,206,True);b.activate(time.time()+60)
        self.assertEqual(b.usage16(),(103,dict(input=309,output=206,missing=0)))
        with self.assertRaisesRegex(ValueError,'COST_LIMIT'):b.reserve_dsh('m-y',0,b.generation)
        b.close()


class Legacy(unittest.TestCase):
    setUp=test_worker16.Tests.setUp
    open=test_worker16.Tests.open
    close=test_worker16.Tests.close
    cmd=test_worker16.Tests.cmd

    def test_restart(self):
        import hashlib
        self.cmd('activate',**self.boot)
        b=self.w.host.bridge
        b.receipt(b.reserve_dsh('m-x',0,b.generation),5,2)
        folder=self.w.folder;control=self.w.control;old=dict(self.w.host.profile,limit=1)
        self.close()
        meta=json.loads(control.read_bytes());meta['boot']['profile']['limit']=1
        control.write_bytes(encode(meta))
        info=folder/'profile/employee.json'
        info.write_bytes(encode(dict(json.loads(info.read_bytes()),limit=1)))

        with closing(sqlite3.connect(folder/'requests.sqlite')) as db,db:
            db.execute('DROP TABLE binding');db.execute('CREATE TABLE binding(digest TEXT PRIMARY KEY,model TEXT,cap INTEGER)')
            db.execute('INSERT INTO binding VALUES(?,?,?)',(hashlib.sha256(encode(old)).hexdigest(),'local',1))
        self.open();b=self.w.host.bridge
        b.reserve_dsh('m-y',0,b.generation)
        self.close();self.open()
        self.assertEqual(self.cmd('state')['used'],2)
        self.assertNotIn('limit',self.cmd('state'))
        self.assertNotIn('limit',json.loads(info.read_bytes()))
        self.assertNotIn('limit',json.loads(control.read_bytes())['boot']['profile'])
        self.assertEqual((folder/'profile/MEMORY.md').read_text(),'dm-private')

if __name__=='__main__':unittest.main()
