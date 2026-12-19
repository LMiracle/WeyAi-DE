"""Offline enterprise workspace authorization tests. No provider, IM or live slot."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from provision16 import Provision


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        env = dict(DE_SLOTS='slot1,slot2', DE_IM_URL='im', DE_DSH16='1', DE_MODEL_DELIVERY='sealed',
                   DE_MODEL_REMOTE_TENANT='a', DE_MODEL_REMOTE_NAME='qa', DE_MODEL_REMOTE_URL='https://qa.invalid/v1',
                   DE_MODEL_REMOTE_TENANT_2='b', DE_MODEL_REMOTE_NAME_2='qa')
        self.enterContext(patch.dict(os.environ, env))
        self.control = Provision(self.path)
        self.actor = dict(role='admin', tenant='a')
        self.directory = dict(members=[dict(id='owner', active=True)])
        self.body = dict(name='Test', role='QA', owner='owner', limit=4, modelName='openai/qa',
                         dshWorkspace=True, plugins=['tool-todo','tool-fs'])
        self.grant = self.enterContext(patch('provision16.grant16', return_value={'data':'synthetic'}))
        self.peer = self.enterContext(patch('provision16.post', side_effect=self.respond))
        self.status = 'running'

    def respond(self, url, op, data):
        if op == 'enroll':return dict(workspace=data['tenant'],renewalKey='a'*64)
        if op == 'activate':self.boot = data
        if op == 'pause':self.status = 'paused'
        if op == 'state':
            return dict(status=self.status, employee=self.boot['employee'], provider='openai', modelName='qa',
                        unitFen=0, budgetFen=0, sealed='sealedGrant' in self.boot,
                        plugins=self.boot['plugins'], dshWorkspace=self.boot.get('dshWorkspace',False))
        return {}

    def submit(self, **changes):
        return self.control.dispatch(self.actor,'onboard',dict(self.body,**changes),self.directory)

    def test_workspace(self):
        key = self.submit()['id']
        self.grant.assert_called_once_with('a',key,'openai/qa')
        self.assertIs(self.boot['dshWorkspace'],True)
        self.assertNotIn('dshWorkspace',self.boot['profile'])
        self.assertEqual(self.boot['plugins'],['tool-fs','tool-fs-search','tool-todo'])
        self.assertEqual(self.boot['sealedGrant'],self.grant.return_value)
        rows = Provision(self.path).fleet.list('a')
        self.assertIs(rows[0]['dshWorkspace'],True)
        self.assertNotIn('synthetic',str(rows))
        self.assertEqual(self.control.workspace_models('a'),['openai/qa'])
        self.assertEqual(self.control.workspace_models('b'),[])

    def test_no_optional_plugins(self):
        self.submit(plugins=[])
        self.assertEqual(self.boot['plugins'],['tool-fs','tool-fs-search','tool-todo'])

    def test_legacy(self):
        self.body.pop('dshWorkspace')
        self.submit(plugins=[])
        self.assertNotIn('dshWorkspace',self.boot)
        self.assertIs(self.control.fleet.list('a')[0]['dshWorkspace'],False)

    def test_denied_before_reservation(self):
        for changes in [dict(dshWorkspace=x) for x in (None,1,'true',False)] + [
                dict(plugins=None),dict(plugins=['unknown']),dict(plugins=['tool-fs']*2),
                dict(modelName='qwen2.5:1.5b'),dict(modelName=None),dict(sealedGrant={})]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):self.submit(**changes)
        for actor in [dict(role='member',tenant='a'),dict(role='admin',tenant='b')]:
            with patch.object(self,'actor',actor), self.assertRaises(ValueError):self.submit()
        for changes in [dict(DE_DSH16='0'),dict(DE_MODEL_DELIVERY='file'),dict(DE_MODEL_REMOTE_URL='http://qa.invalid')]:
            with patch.dict(os.environ,changes), patch.object(self,'control',Provision(self.path)), self.assertRaises(ValueError):self.submit()
        self.grant.assert_not_called()
        self.peer.assert_not_called()
        self.assertEqual(self.control.fleet.list('a')+self.control.fleet.list('b'),[])

    def test_missing_key_and_retry_after_endpoint_change(self):
        self.grant.side_effect = ValueError('KEY_UNAVAILABLE')
        with self.assertRaisesRegex(ValueError,'KEY_UNAVAILABLE'):self.submit()
        key = self.control.fleet.list('a')[0]['id']
        with patch.dict(os.environ,DE_MODEL_REMOTE_URL='https://other.invalid/v1'), self.assertRaisesRegex(ValueError,'WORKSPACE_DENIED'):
            Provision(self.path).dispatch(self.actor,'retry',dict(id=key),self.directory)
        self.peer.assert_not_called()

    def test_resume_rechecks_authority_and_state(self):
        body = dict(id=self.submit()['id'])
        self.control.dispatch(self.actor,'pause',body,self.directory)
        with patch.dict(os.environ,DE_MODEL_DELIVERY='file'), self.assertRaisesRegex(ValueError,'WORKSPACE_DENIED'):
            Provision(self.path).dispatch(self.actor,'resume',body,self.directory)
        self.boot.pop('dshWorkspace')
        with self.assertRaisesRegex(ValueError,'WORKSPACE_DRIFT'):
            self.control.dispatch(self.actor,'resume',body,self.directory)
        self.assertNotIn('resume',[c.args[1] for c in self.peer.call_args_list])


if __name__ == '__main__':unittest.main()
