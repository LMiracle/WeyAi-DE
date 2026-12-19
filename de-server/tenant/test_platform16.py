"""Isolated platform-only HTTP matrix; real directory and fleet, no live peers."""
import hashlib
import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from console16 import serve
from fleet16 import Fleet
from org16 import Org

ROOT = 'synthetic-platform'


class PlatformConsole(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {'DE_IM_URL': 'im', 'DE_SLOTS': 'worker','DE_DSH16':'1'}, clear=True))
        self.peer = self.enterContext(patch('provision16.post', side_effect=AssertionError('unexpected peer')))
        self.sent = []
        self.server = serve(('127.0.0.1', 0), self.data, ROOT, self.sent.append)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.org = Org(self.data/'org.sqlite', 'not-a-second-root')

    def api(self, op, token=ROOT, status=200, raw=None, **body):
        client = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            client.request('POST', '/api/'+op, raw or json.dumps(body), {
                'Content-Type': 'application/json', 'Authorization': 'Bearer '+token})
            response = client.getresponse()
            result = json.load(response)
            self.assertEqual(response.status, status, (op, result))
            return result
        finally:
            client.close()

    def team(self):
        tenant = self.api('createTenant', name='甲')['id']
        dept = self.api('createDepartment', tenantId=tenant, name='研发')['id']
        member = self.api('createMember', tenantId=tenant, name='陈', department=dept)
        return tenant, dept, member

    def test_wey_binding(self):
        a,d,p=self.team();b,_,q=self.team()
        args=dict(tenantId=a,id=p['id'],orgId='200',userId='42')
        self.api('bindWey',p['token'],403,**args)
        self.api('bindWey',status=404,**dict(args,id=q['id']))
        self.api('bindWey',**args)
        self.api('bindWey',status=400,**dict(args,id=q['id'],tenantId=b))
        self.assertEqual(self.api('state',tenantId=a)['members'][0]['weyUser'],'42')
        self.assertIn('weySubject',self.sent[-1]['members'][0])
        self.api('bindWey',**dict(args,userId='',orgId=''))
        self.assertNotIn('weySubject',self.sent[-1]['members'][0])

    def test_platform_only_and_member_identity(self):
        self.api('createTenant', name='甲', adminName='主管', status=400)
        tenant, dept, member = self.team()
        self.assertEqual(self.api('state')['tenants'], [{'id': tenant, 'name': '甲'}])
        with self.org._tx(True) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM roles').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM org16_people').fetchone()[0], 2)
            db.execute("INSERT INTO org16_people(id,org,name,role) VALUES('old',?,'旧','admin')", (tenant,))
            db.execute("INSERT INTO roles VALUES(?,'old','admin')", (tenant,))
            db.execute("INSERT INTO org16_credentials VALUES('local',?,'old')", (hashlib.sha256(b'legacy').hexdigest(),))
        self.assertEqual(self.org.auth(member['token'])['role'], 'member')
        self.assertEqual(self.sent[-1]['members'][0]['credentialHash'], hashlib.sha256(member['token'].encode()).hexdigest())
        for token in ('legacy', member['token'], 'not-a-second-root'):
            self.api('state', token, 403)
            self.api('state', token, 403, tenantId=tenant)
            self.api('createDepartment', token, 403, tenantId=tenant, name='非法')
            self.api('inspect', token, 403, tenantId=tenant, id='x')
            self.api('deleteTenant', token, 403, id=tenant)
        self.assertEqual(self.api('state', tenantId=tenant)['members'][0]['department'], dept)

    def test_explicit_scope_and_isolation(self):
        a, dept, member = self.team()
        result = self.api('createTenant', name='乙')
        self.assertEqual(set(result), {'id'})
        b = result['id']
        self.api('state', status=400, raw='{"tenantId":"%s","tenantId":"%s"}' % (a, b))
        self.api('state', status=400, tenantId=None)
        self.api('createDepartment', status=400, name='缺范围')
        self.api('sync', status=400, id=a)
        self.api('deleteTenant', status=400, id=a, tenantId=b)
        self.api('createDepartment', tenantId=b, parent=dept, name='跨企业', status=404)
        self.api('setMember', tenantId=b, id=member['id'], active=False, status=404)
        self.api('onboard', tenantId=b, owner=member['id'], name='助手', role='测试', modelName='qwen2.5:1.5b', status=404)
        self.assertEqual(self.api('state', tenantId=b)['members'], [])
        child = self.api('createDepartment', tenantId=a, name='子', parent=dept)['id']
        self.api('moveMember', tenantId=a, id=member['id'], department=child)
        state = self.api('state', tenantId=a)
        self.assertEqual(state['members'][0]['department'], child)
        self.assertEqual(state['actor']['tenant'], a)
        self.assertEqual(state['actor']['role'], 'platform')
        self.assertEqual(state['employees'], [])
        self.assertEqual(self.api('sync', tenantId=a)['sync'], 'synced')
        self.peer.assert_not_called()

    def test_employee_lifecycle_with_simulated_peers(self):
        tenant, _, member = self.team()
        live = dict(plugins=['tool-fs','tool-fs-search','tool-todo'],provider='ollama', modelName='qwen2.5:1.5b', unitFen=0, budgetFen=0)

        def respond(url, op, body):
            if op == 'enroll':
                self.assertTrue(body['resident'])
                return dict(workspace=body['tenant'],renewalKey='a'*64)
            if op == 'activate':
                live.update(employee=body['employee'], status='running')
            if op == 'state':
                return live.copy()
            if op == 'retire':
                return dict(status='retired')
            return {}

        self.peer.side_effect = respond
        result = self.api('onboard', tenantId=tenant, owner=member['id'], name='助手', role='测试', modelName='qwen2.5:1.5b')
        self.assertEqual(result['status'], 'running')
        self.api('deleteTenant', id=tenant, status=409)
        self.assertEqual(self.api('retire', tenantId=tenant, id=result['id'])['status'], 'retired')
        self.assertEqual(self.api('deleteTenant', id=tenant)['sync'], 'synced')

    def test_guard_and_soft_delete(self):
        a, _, member = self.team()
        b = self.api('createTenant', name='乙')['id']
        fleet = Fleet(self.data/'fleet.sqlite', ['worker'])
        key = fleet.reserve(a, member['id'], dict(name='助手', role='测试'))
        self.api('inspect', tenantId=b, id=key, status=404)
        self.assertEqual(self.api('state', tenantId=a)['employees'][0]['id'], key)
        for before, after in [('pending','running'), ('running','paused'), ('paused','retired')]:
            self.assertEqual(self.api('deleteTenant', id=a, status=409)['error'], 'ACTIVE_EMPLOYEES')
            self.assertEqual(self.org.auth(member['token'])['tenant'], a)
            fleet.change(a, key, before, after)
        self.assertEqual(self.api('deleteTenant', id=a)['id'], a)
        self.assertEqual(self.sent[-1]['members'][0]['active'], False)
        self.assertNotIn('credentialHash', self.sent[-1]['members'][0])
        self.assertEqual(self.api('state')['tenants'], [{'id': b, 'name': '乙'}])
        self.api('deleteTenant', id=a, status=404)
        self.api('setTenant', id=a, active=True, status=400)
        for op in ('state', 'sync', 'inspect', 'onboard', 'createDepartment'):
            self.api(op, tenantId=a, status=404, **({'name':'x'} if op=='createDepartment' else {}))
        with self.assertRaisesRegex(ValueError, 'FORBIDDEN'):
            self.org.auth(member['token'])
        with self.org._tx() as db:
            self.assertEqual(db.execute('SELECT enabled FROM tenants WHERE org=?', (a,)).fetchone()[0], 0)
        self.peer.assert_not_called()
