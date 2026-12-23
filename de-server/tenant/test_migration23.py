"""Use the real signed queue; no customer credentials or Docker host changes."""
import json,secrets,unittest
from unittest.mock import Mock
import test_nodetasks20 as fixtures
from fleet16 import Fleet
from placement20 import Placement
from migration23 import Migrations

class Transfers(unittest.TestCase):
    def setUp(self):
        self.q=fixtures.Queue('test_restart_replay_and_readback')
        self.addCleanup(self.q.doCleanups);self.q.setUp();q=self.q
        self.f=Fleet(q.folder/'fleet.sqlite',[]);self.p=Placement(self.f,q.tasks,fixtures.IMAGE)
        self.employee=self.f.reserve(q.a,'owner',dict(nodeId=q.node,requestId='a'*32,imageId=fixtures.IMAGE,name='QA',role='QA',modelName='qwen2.5:1.5b'))
        slot=self.f.get(q.a,self.employee)
        tid=self.p.submit(slot,'activate',dict(assignment='a',computer='qa-device'))['taskId']
        q.send(2);q.ack(3,tid,employeeId=self.employee);self.p.reconcile()
        self.target='c'*32
        self.req=dict(tenantId=q.a,id=self.employee,requestId='b'*32,targetNode=self.target)
        self.allocate=Mock(return_value=fixtures.IMAGE)
        self.m=Migrations(self.p,self.allocate)
    def test_timeout_survives_restart_then_clears(self):
        from unittest.mock import patch
        from nodes20 import now
        q=self.q;stamp=now()
        with patch('migration23.now',return_value=stamp):self.m.begin(q.a,self.req)
        task=q.send(4)['task']
        with patch('migration23.now',return_value=stamp+179):
            self.assertFalse(self.m.state(q.a,self.employee).get('stalled'))
        with patch('migration23.now',return_value=stamp+180):
            fresh=Migrations(self.p,self.allocate);s=fresh.state(q.a,self.employee)
            self.assertTrue(s.get('stalled'));self.assertEqual(s['stage'],'pausing')
            self.assertEqual(s['errorCode'],'PAUSE_TIMEOUT');self.assertTrue(fresh.busy(q.a,self.employee))
            self.assertIsNone(fresh.state(q.b,self.employee))
        self.assertEqual(q.send(5)['task'],task)
        q.ack(6,task['taskId'],employeeId=self.employee,status='paused');self.p.reconcile();fresh.reconcile()
        self.assertEqual(fresh.state(q.a,self.employee)['errorCode'],'')

    def test_signed_pause(self):
        q=self.q
        info=self.m.begin(q.a,self.req);self.assertEqual(info['stage'],'pausing')
        self.assertEqual(self.m.begin(q.a,self.req),info)
        with self.assertRaisesRegex(ValueError,'NODE_BUSY'):self.m.begin(q.a,dict(self.req,requestId='d'*32))
        with self.assertRaisesRegex(ValueError,'REQUEST_CONFLICT'):self.m.begin(q.a,dict(self.req,targetNode='f'*32))
        self.assertTrue(self.m.busy(q.a,self.employee));self.assertFalse(self.m.busy(q.b,self.employee))
        task=q.send(4)['task'];self.assertEqual(task['op'],'pause');self.assertEqual(task['assignmentId'],'a')
        fresh=Migrations(self.p,self.allocate);fresh.reconcile();self.assertEqual(q.send(5)['task'],task)
        with self.assertRaises(ValueError):q.ack(6,task['taskId'],employeeId=self.employee,assignmentId='wrong',status='paused')
        self.assertEqual(self.f.get(q.a,self.employee)['status'],'running')
        q.ack(7,task['taskId'],employeeId=self.employee,status='paused')
        self.p.reconcile();fresh.reconcile()
        self.assertEqual(fresh.state(q.a,self.employee)['stage'],'paused');self.assertEqual(self.f.get(q.a,self.employee)['status'],'paused')
        self.assertIsNone(q.send(8)['task']);self.assertEqual(fresh.begin(q.a,self.req)['stage'],'paused')
        self.assertEqual(self.p.state(q.a,self.employee)['node'],q.node)
    def test_abort_before_import(self):
        q=self.q;self.m.freeze_enabled=True
        mid=self.m.begin(q.a,self.req)['migrationId'];body=dict(id=self.employee,tenantId=q.a,migrationId=mid)
        with self.assertRaises(ValueError):self.m.abort(q.a,body)
        pause=q.send(4)['task'];q.ack(5,pause['taskId'],employeeId=self.employee,status='paused');self.p.reconcile();self.m.reconcile()
        freeze=q.send(6)['task'];q.ack(7,freeze['taskId'],employeeId=self.employee,status='stopped');self.m.reconcile()
        with self.assertRaises(ValueError):self.m.abort(q.b,body)
        self.assertEqual(self.m.abort(q.a,body)['stage'],'restoring')
        job=q.send(8)['task'];self.assertEqual(job['op'],'restore')
        with self.assertRaises(ValueError):q.ack(9,job['taskId'],employeeId=self.employee,containerId='b'*64)
        self.assertEqual(q.send(10)['task'],job)
        q.ack(11,job['taskId'],employeeId=self.employee);fresh=Migrations(self.p,self.allocate);fresh.reconcile()
        self.assertEqual(fresh.abort(q.a,body)['stage'],'cancelled');self.assertFalse(fresh.busy(q.a,self.employee))
        self.assertEqual(self.f.get(q.a,self.employee)['status'],'running');self.assertIsNone(q.send(12)['task'])

    def test_abort_denied_after_claim(self):
        q=self.q;self.m.freeze_enabled=True
        mid=self.m.begin(q.a,self.req)['migrationId'];pause=q.send(4)['task']
        q.ack(5,pause['taskId'],employeeId=self.employee,status='paused');self.p.reconcile();self.m.reconcile()
        freeze=q.send(6)['task'];q.ack(7,freeze['taskId'],employeeId=self.employee,status='stopped');self.m.reconcile()
        with q.tasks.org._tx(True) as db:
            db.execute("""INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint,delivered)
                VALUES(?,?,?,?,?,?,?,?,?,1)""",(secrets.token_hex(16),q.a,self.target,self.employee,'a',fixtures.IMAGE,'import','import:'+mid,b'fixture'))
        with self.assertRaisesRegex(ValueError,'TOO_LATE'):
            self.m.abort(q.a,dict(tenantId=q.a,id=self.employee,migrationId=mid))
        self.assertIsNone(q.send(8)['task']);self.assertEqual(self.f.get(q.a,self.employee)['status'],'paused')

    def test_signed_freeze(self):
        q=self.q
        manager=Migrations(self.p,self.allocate)
        manager.freeze_enabled=True
        mid=manager.begin(q.a,self.req)['migrationId']
        pause=q.send(4)['task'];self.assertEqual(pause['op'],'pause')
        q.ack(5,pause['taskId'],employeeId=self.employee,status='paused')
        self.p.reconcile();manager.reconcile();manager.reconcile()
        self.assertEqual(manager.state(q.a,self.employee)['stage'],'stopping')
        task=q.send(6)['task'];self.assertEqual(task['op'],'freeze')
        self.assertEqual(task['boot'],dict(containerId='f'*64,migrationId=mid))
        fresh=Migrations(self.p,self.allocate);fresh.freeze_enabled=True;fresh.reconcile()
        self.assertEqual(q.send(7)['task'],task)
        with self.assertRaises(ValueError):q.ack(8,task['taskId'],employeeId=self.employee,status='stopped',containerId='a'*64)
        self.assertEqual(fresh.state(q.a,self.employee)['stage'],'stopping')
        q.ack(9,task['taskId'],employeeId=self.employee,status='stopped');fresh.reconcile()
        self.assertEqual(fresh.state(q.a,self.employee)['stage'],'stopped')
        self.assertEqual(self.p.state(q.a,self.employee)['node'],q.node)
        self.assertIsNone(q.send(10)['task'])

    def test_copy_requires_registered_target(self):
        q=self.q;self.m.freeze_enabled=True;self.m.copy_enabled=True
        self.m.begin(q.a,self.req);pause=q.send(4)['task']
        q.ack(5,pause['taskId'],employeeId=self.employee,status='paused');self.p.reconcile();self.m.reconcile()
        freeze=q.send(6)['task'];q.ack(7,freeze['taskId'],employeeId=self.employee,status='stopped')
        self.m.reconcile();self.m.reconcile()
        self.assertEqual(self.m.state(q.a,self.employee)['stage'],'unknown')
        self.assertIsNone(q.send(8)['task'])

    def test_external_preflight_does_not_authorize_migration(self):
        q=self.q;body={k:v for k,v in self.req.items() if k!='requestId'}
        with self.f.transaction() as db:
            profile=json.loads(db.execute('SELECT profile FROM slots WHERE id=?',(self.employee,)).fetchone()[0])
            profile.update(modelName='openai/gpt-6.2-sol',weyEndpoint='https://fixture.invalid/v1',nodeRecipient='1'*64)
            db.execute('UPDATE slots SET profile=? WHERE id=?',(json.dumps(profile),self.employee))
        self.m.grant_probe=Mock(return_value=('2'*64,{'data':'hidden'}))
        result=self.m.preflight(q.a,body)
        self.assertTrue(result['resealed']);self.assertFalse(result['canMove'])
        self.assertNotIn('hidden',json.dumps(result));self.assertNotIn('2'*64,json.dumps(result))
        self.m.grant_probe.assert_called_once_with(q.a,self.employee,self.target)
        q.tasks.prepare_recipient=Mock(return_value='3'*32)
        probe=self.m.preflight(q.a,dict(body,verifyRecipient=True))
        self.assertEqual(probe,{'probeId':'3'*32,'canMove':False})
        self.assertEqual(q.tasks.prepare_recipient.call_args.args[-1]['scope'],[q.a,self.employee,'gpt-6.2-sol','https://fixture.invalid/v1'])
        with self.assertRaisesRegex(ValueError,'NODE_MODEL_UNAVAILABLE'):self.m.begin(q.a,self.req)
        self.assertIsNone(q.send(4)['task']);self.assertIsNone(self.m.state(q.a,self.employee))

    def test_preflight_does_not_enqueue_and_rechecks(self):
        q=self.q;body={k:v for k,v in self.req.items() if k!='requestId'}
        with self.assertRaises(ValueError):self.m.preflight(q.b,body)
        with self.assertRaises(ValueError):self.m.preflight(q.a,dict(body,targetNode=q.node))
        result=self.m.preflight(q.a,body)
        self.assertEqual((result['sourceNode'],result['targetNode'],result['imageId']),(q.node,self.target,fixtures.IMAGE))
        self.assertIsNone(q.send(4)['task']);self.assertIsNone(self.m.state(q.a,self.employee))
        self.allocate.side_effect=ValueError('NO_CAPACITY')
        with self.assertRaisesRegex(ValueError,'NO_CAPACITY'):self.m.begin(q.a,self.req)
        self.assertIsNone(q.send(5)['task']);self.assertEqual(self.p.state(q.a,self.employee)['stage'],'running')

    def test_image_prepare_blocks_pause(self):
        q=self.q;self.m.require_image=True
        q.tasks.prepare_migration_image=Mock(return_value='image-task')
        move=self.m.begin(q.a,self.req);self.assertEqual(move['stage'],'preparing')
        self.assertIsNone(q.send(4)['task']);self.assertEqual(self.p.state(q.a,self.employee)['stage'],'running')
        with unittest.mock.patch.object(q.tasks,'get',return_value=dict(status='failed',errorCode='IMAGE_DIGEST',nodeId=self.target,assignmentId='a',employeeId=self.employee)):
            self.m.reconcile()
        self.assertEqual(self.m.state(q.a,self.employee)['errorCode'],'IMAGE_DIGEST')
        self.assertFalse(self.m.busy(q.a,self.employee));self.assertIsNone(q.send(5)['task'])

    def test_bad_target(self):
        q=self.q
        for data in [dict(self.req,targetNode=q.node),dict(self.req,tenantId=q.b),dict(self.req,extra=True)]:
            with self.assertRaises(ValueError):self.m.begin(q.a,data)
        self.allocate.side_effect=ValueError('NODE_OFFLINE')
        with self.assertRaisesRegex(ValueError,'NODE_OFFLINE'):self.m.begin(q.a,self.req)
        self.assertIsNone(q.send(4)['task']);self.assertIsNone(self.m.state(q.a,self.employee))
    def test_wrong_container(self):
        q=self.q;self.m.begin(q.a,self.req);t=q.send(4)['task']
        q.ack(5,t['taskId'],employeeId=self.employee,containerId='a'*64,status='paused')
        with self.assertRaisesRegex(ValueError,'STATE_MISMATCH'):self.p.reconcile()
        self.m.reconcile();self.assertEqual(self.m.state(q.a,self.employee)['stage'],'unknown')
        self.assertEqual(self.f.get(q.a,self.employee)['status'],'running')
