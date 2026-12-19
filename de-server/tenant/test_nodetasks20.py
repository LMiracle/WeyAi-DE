"""Isolated, signed queue tests against the actual directory and registry."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import nodes20
import test_nodes20
from nodetasks20 import Tasks
from org16 import Org

IMAGE = 'sha256:' + 'd' * 64
BOOT = {'binding': {'token': 'private-marker-not-for-sqlite'}, 'name': '测试'}


class Queue(unittest.TestCase):
    sign = test_nodes20.Nodes.sign

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = self.folder / 'key'
        self.key.write_bytes(os.urandom(32))
        self.enterContext(patch.dict(os.environ, DE_NODE_TASK_KEY_FILE=str(self.key)))
        self.db = self.folder / 'org.sqlite'
        self.org = Org(self.db, 'root')
        self.registry = nodes20.Registry(self.org)
        self.tasks = Tasks(self.org)
        self.a, self.b = [self.org.dispatch('root', 'createTenant', dict(name=n))['id'] for n in 'AB']
        invite = self.registry.admin('root', 'nodeInvite', dict(tenantId=self.a, name='qa'))
        self.node = invite['nodeId']
        self.scope = dict(tenantId=self.a, nodeId=self.node)
        reg = dict(self.scope, publicKey=self.sign(None), requestId='a'*32, token=invite['token'])
        self.registry.receive('/node/register', reg, b'', None)
        self.report = dict(hostname='qa', ip='', os='Linux', kernel='6', arch='amd64', version='test',
                           dockerStatus='running', dockerVersion='1', cpuCount=2, cpuPercent=10,
                           memoryTotal=100, memoryAvailable=50, diskTotal=100, diskAvailable=90, uptime=3)
        self.send(1, '/node/report', report=self.report)

    def enqueue(self, **changes):
        args = dict(tenant=self.a, node=self.node, employee='e', assignment='a', image=IMAGE,
                    op='activate', boot=BOOT, request_id='request-1')
        args.update(changes)
        return self.tasks.enqueue(**args)

    def send(self, seq, path='/node/poll', **fields):
        body = dict(self.scope, seq=seq, **fields)
        raw = json.dumps(body).encode()
        service = self.registry if path == '/node/report' else self.tasks
        return service.receive(path, body, raw, self.sign(raw))

    def ack(self, seq, tid, **changes):
        fields = dict(taskId=tid, employeeId='e', assignmentId='a', containerId='f'*64,
                      status='running', errorCode='')
        fields.update(changes)
        return self.send(seq, '/node/receipt', **fields)

    def test_restart_replay_and_readback(self):
        task = self.enqueue()
        tid = task['taskId']
        self.assertEqual(task, dict(taskId=tid, status='pending'))
        self.assertNotIn(b'private-marker', self.db.read_bytes())
        self.assertEqual(self.enqueue(), task)
        with self.assertRaises(ValueError): self.enqueue(boot={'new': True})
        with self.assertRaises(ValueError): self.tasks.get(self.b, tid)
        expected = dict(taskId=tid, employeeId='e', assignmentId='a', imageId=IMAGE, op='activate', boot=BOOT)
        self.assertEqual(self.send(2), dict(ok=True, nodeId=self.node, task=expected))
        self.tasks = Tasks(Org(self.db, 'root'))
        self.assertEqual(self.send(3)['task'], expected)
        self.assertEqual(self.tasks.get(self.a, tid)['status'], 'pending')
        self.assertTrue(self.ack(4, tid)['ok'])
        self.assertTrue(self.ack(5, tid)['ok'])
        with self.assertRaises(ValueError): self.ack(6, tid, status='paused')
        self.assertEqual(self.send(6)['task'], None)
        self.assertEqual(self.tasks.get(self.a, tid), dict(taskId=tid, nodeId=self.node, employeeId='e',
                         assignmentId='a', status='running', containerId='f'*64, errorCode=''))
        self.assertEqual(self.enqueue(), dict(taskId=tid, status='running'))
        self.assertIsNone(self.send(7)['task'])

    def test_signature_sequence_revocation(self):
        self.enqueue()
        with self.assertRaisesRegex(ValueError, 'STALE_REPORT'): self.send(1)
        raw = json.dumps(dict(self.scope, seq=2)).encode()
        for body, sig in [(dict(self.scope, seq=3), self.sign(raw)), (json.loads(raw), self.sign(raw+b' '))]:
            with self.assertRaises(ValueError): self.tasks.receive('/node/poll', body, raw, sig)
        with self.assertRaises(ValueError): self.send(2, tenantId=self.b)
        self.assertIsNotNone(self.send(2)['task'])
        with self.assertRaisesRegex(ValueError, 'STALE_REPORT'): self.send(2, '/node/report', report=self.report)
        self.registry.admin('root', 'nodeRevoke', self.scope)
        with self.assertRaises(ValueError): self.send(3)
        with self.assertRaises(ValueError): self.enqueue(request_id='next')

    def test_admission_and_pins(self):
        with patch('nodes20.now', return_value=nodes20.now()+45):
            with self.assertRaisesRegex(ValueError, 'NODE_OFFLINE'): self.enqueue()
        with self.assertRaises(ValueError): self.enqueue(tenant=self.b)
        with self.assertRaises(ValueError): self.enqueue(op='pause', boot={})
        self.enqueue()
        for change in [dict(assignment='other'), dict(employee='other'), dict(image='sha256:'+'a'*64),
                       dict(op='state'), dict(op='shell')]:
            with self.assertRaises(ValueError): self.enqueue(request_id='next', **change)
        self.org.dispatch('root', 'deleteTenant', {'id': self.a})
        with self.assertRaises(ValueError): self.send(2)
        with self.assertRaises(ValueError): self.enqueue(request_id='next')

    def test_key_failure_is_closed_and_recoverable(self):
        key = self.key.read_bytes()
        self.key.unlink()
        with self.assertRaisesRegex(ValueError, '^STORAGE_ERROR$'): self.enqueue()
        self.key.write_bytes(b'short')
        with self.assertRaisesRegex(ValueError, '^STORAGE_ERROR$'): self.enqueue()
        self.key.write_bytes(key)
        self.assertIsNone(self.send(2)['task'])
        self.enqueue()
        self.key.write_bytes(os.urandom(32))
        with self.assertRaisesRegex(ValueError, '^STORAGE_ERROR$'): self.send(3)
        self.key.write_bytes(key)
        self.assertEqual(self.send(3)['task']['boot'], BOOT)

    def test_receipt_scope_validation_and_fifo(self):
        tid = self.enqueue()['taskId']
        with self.assertRaises(ValueError): self.ack(2, tid)
        self.enqueue(op='state', boot={}, request_id='next')
        self.assertEqual(self.send(2)['task']['taskId'], tid)
        for bad in [dict(employeeId='x'), dict(assignmentId='x'), dict(containerId=''), dict(status='unknown'),
                    dict(errorCode='unsafe: text'), dict(extra='x'), dict(containerId='g'*64)]:
            with self.assertRaises(ValueError): self.ack(3, tid, **bad)
        self.ack(3, tid, containerId='', status='failed', errorCode='NOT_READY')
        self.assertEqual(self.tasks.get(self.a, tid)['errorCode'], 'NOT_READY')
        state = self.send(4)['task']
        self.assertEqual(state['op'], 'state')
        self.assertFalse(state.get('boot'))
        self.ack(5, state['taskId'], status='idle')
        self.assertIsNone(self.send(6)['task'])
