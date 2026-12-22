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

    def test_unprepared_does_not_block_other_tenant(self):
        self.report['version']='2.0.0-rc.4.2'
        ready={**self.report,'preparedTenants':[self.b]}
        self.send(2,'/node/report',report=ready)
        self.registry.admin('root','nodeAccess',dict(tenantId=self.b,nodeId=self.node,enabled=True))
        pending=self.enqueue(tenant=self.b)['taskId'];primary=self.enqueue()['taskId']
        self.send(3,'/node/report',report=self.report)
        self.assertEqual(self.send(4)['task']['taskId'],primary)
        self.ack(5,primary);self.assertIsNone(self.send(6)['task'])
        self.send(7,'/node/report',report=ready)
        self.assertEqual(self.send(8)['task']['taskId'],pending)

    def test_platform_registration_without_tenant(self):
        with self.assertRaises(ValueError):self.registry.admin('bad','nodeInvite',dict(name='global'))
        inv=self.registry.admin('root','nodeInvite',dict(name='global'))
        self.assertNotIn(inv['tenantId'],[self.a,self.b])
        rows=self.registry.admin('root','nodeList',{})['nodes']
        self.assertEqual(len(rows),2)
        self.assertEqual(len(self.registry.available(self.a)),1)
        self.assertFalse(self.registry.available(self.b))
        self.registry.admin('root','nodeRevoke',dict(nodeId=inv['nodeId']))

    def test_delete_registration_tenant_keeps_shared_worker(self):
        self.send(2,'/node/report',report=dict(self.report,version='2.0.0-rc.4.2',preparedTenants=[self.b]))
        self.registry.admin('root','nodeAccess',dict(tenantId=self.b,nodeId=self.node,enabled=True))
        tid=self.enqueue(tenant=self.b)['taskId']
        self.org.dispatch('root','deleteTenant',dict(id=self.a))
        self.send(3,'/node/report',report=dict(self.report,version='2.0.0-rc.4.2',preparedTenants=[self.b]))
        self.assertEqual(self.send(4)['task']['taskId'],tid);self.ack(5,tid)
        self.assertFalse(self.registry.available(self.a))
        self.assertEqual(self.registry.available(self.b)[0]['nodeId'],self.node)
        with self.assertRaises(ValueError):self.enqueue()

    def test_legacy_grant_removal_survives_restart(self):
        grant=dict(tenantId=self.a,nodeId=self.node,enabled=False)
        self.registry.admin('root','nodeAccess',grant)
        self.assertFalse(nodes20.Registry(self.org).available(self.a))
        with self.assertRaises(ValueError):self.enqueue()
        self.send(2,'/node/report',report=self.report)
        self.registry.admin('root','nodeAccess',dict(grant,enabled=True))
        self.assertEqual(len(self.registry.available(self.a)),1)

    def test_auto_prepare(self):
        self.report['version']='2.0.0-rc.4.2'
        self.send(2,'/node/report',report=self.report)
        request=dict(tenantId=self.b,nodeId=self.node,enabled=True,prepare=True)
        pending=self.registry.admin('root','nodeAccess',request)
        self.assertEqual(pending['stage'],'pending')
        self.assertEqual(pending,self.registry.admin('root','nodeAccess',request))
        self.assertEqual(self.registry.available(self.b),[])
        reply=self.send(3,'/node/report',report=self.report)
        self.assertEqual(reply['prepare'],dict(tenantId=self.b,requestId=pending['requestId']))
        evidence=dict(tenantId=self.b,requestId=pending['requestId'],publicKey='ab'*32,error='')
        report=dict(self.report,preparedTenants=[self.b],preparation=evidence)
        with self.assertRaises(ValueError):self.send(4,'/node/report',report=dict(report,preparation=dict(evidence,requestId='0'*32)))
        self.assertEqual(self.registry.available(self.b),[])
        self.send(4,'/node/report',report=report)
        self.assertEqual(self.registry.available(self.b)[0]['nodeId'],self.node)
        self.assertEqual(self.registry.recipient(self.b,self.node),'ab'*32)
        self.send(5,'/node/report',report=report)
        self.registry.admin('root','nodeAccess',dict(tenantId=self.b,nodeId=self.node,enabled=False))
        with self.assertRaises(ValueError):self.send(6,'/node/report',report=report)
        self.assertFalse(self.registry.available(self.b))

    def test_shared_pool(self):
        grant=dict(tenantId=self.b,nodeId=self.node,enabled=True)
        with self.assertRaises(ValueError):self.enqueue(tenant=self.b)
        with self.assertRaises(ValueError):self.registry.admin('wrong','nodeAccess',grant)
        self.report['version']='2.0.0-rc.4.2';self.send(2,'/node/report',report=self.report)
        with self.assertRaisesRegex(ValueError,'NODE_SCOPE_MISSING'):self.registry.admin('root','nodeAccess',grant)
        self.send(3,'/node/report',report={**self.report,'preparedTenants':[self.b]})
        self.registry.admin('root','nodeAccess',grant)
        self.assertEqual(self.registry.available(self.b)[0]['nodeId'],self.node)
        tid=self.enqueue(tenant=self.b)['taskId']
        with self.assertRaises(ValueError):self.registry.admin('root','nodeAccess',dict(grant,enabled=False))
        with self.assertRaises(ValueError):self.send(4,tenantId=self.b)
        work=self.send(4)['task'];self.assertEqual(work['tenantId'],self.b);self.assertEqual(work['boot'],BOOT)
        with self.assertRaises(ValueError):self.ack(5,tid,assignmentId='wrong')
        self.ack(5,tid)
        self.assertEqual(self.tasks.get(self.b,tid)['status'],'running')
        with self.assertRaises(ValueError):self.tasks.get(self.a,tid)
        own=self.enqueue()['taskId'];work=self.send(6)['task'];self.assertEqual(work['taskId'],own);self.assertNotIn('tenantId',work)
        self.ack(7,own);self.assertIsNone(self.send(8)['task'])

    def test_stage_history_requires_protection(self):
        self.switch_fixture(False)

    def test_switch_uncertain_recheck(self):
        self.switch_fixture(True)

    def switch_fixture(self,uncertain):
        tid=self.enqueue()['taskId'];self.send(2);self.ack(3,tid)
        self.send(4,'/node/report',report=dict(self.report,manualBackup=True,restoreStage=True))
        def backup(seq):
            task=self.enqueue(op='manualBackup',boot=dict(containerId='f'*64,target=IMAGE),request_id='manual-'+str(seq))['taskId']
            self.send(seq);self.ack(seq+1,task,status='snapshotted');return task
        source=backup(5);guard=backup(7)
        def submit(s,g):return self.enqueue(op='restoreStage',boot=dict(snapshot=s,protection=g,original='f'*64),request_id='stage:'+g)
        with self.assertRaises(ValueError):submit(source,source)
        with self.assertRaises(ValueError):submit(guard,source)
        task=submit(source,guard)['taskId'];self.assertEqual(submit(source,guard)['taskId'],task)
        payload=self.send(9)['task']['boot'];self.assertEqual(payload['snapshot'],source);self.assertEqual(payload['protection'],guard)
        with self.assertRaises(ValueError):self.ack(10,task,status='verified')
        self.ack(11,task,status='verified',containerId='c'*64)
        self.assertEqual(self.tasks.get(self.a,task)['containerId'],'c'*64)
        args=dict(snapshot=source,protection=guard,original='f'*64,stage=task,keyRevision=0,kbRevision=0,computer='pc',owner='owner')
        def audit(packet):return self.enqueue(op='restoreAudit',boot=packet,request_id='audit:'+guard+':'+'b'*32)
        with self.assertRaisesRegex(ValueError,'NODE_UPGRADE_REQUIRED'):audit(args)
        self.send(12,'/node/report',report=dict(self.report,restoreAudit=True))
        with self.assertRaises(ValueError):audit(dict(args,stage=guard))
        check_id=audit(args)['taskId'];self.assertEqual(self.send(13)['task']['boot']['candidate'],'c'*64)
        with self.assertRaises(ValueError):self.ack(14,check_id,status='verified')
        self.ack(15,check_id,status='verified',containerId='c'*64)
        self.assertEqual(self.tasks.staged_history(self.a,'e',guard)['audit']['status'],'verified')
        def merge():return self.enqueue(op='restoreMerge',boot=args,request_id='merge:'+guard)
        with self.assertRaisesRegex(ValueError,'NODE_UPGRADE_REQUIRED'):merge()
        self.send(16,'/node/report',report=dict(self.report,restoreAudit=True,restoreMerge=True))
        mid=merge()['taskId'];self.assertEqual(self.send(17)['task']['op'],'restoreMerge')
        for cid in ('c'*64,'f'*64):
            with self.assertRaises(ValueError):self.ack(18,mid,status='verified',containerId=cid)
        self.ack(19,mid,status='verified',containerId='d'*64)
        self.assertEqual(self.tasks.staged_history(self.a,'e',guard)['merge']['candidate'],'d'*64)
        self.assertEqual(merge()['taskId'],mid)
        def switch():return self.enqueue(op='restoreSwitch',boot=args,request_id='switch:'+guard)
        with self.assertRaisesRegex(ValueError,'NODE_UPGRADE_REQUIRED'):switch()
        self.send(20,'/node/report',report=dict(self.report,restoreSwitch=True))
        switch_id=switch()['taskId']
        with self.assertRaisesRegex(ValueError,'IM_CHECK_UNAVAILABLE'):self.send(21)
        calls=[]
        self.tasks.identity_check=lambda packet:calls.append(packet) or True
        self.assertEqual(self.send(21)['task']['boot']['merged'],'d'*64)
        self.assertEqual(calls,[dict(tenant=self.a,employee='e',assignment='a',computer='pc',owner='owner')])
        self.tasks.identity_check=None
        self.assertEqual(self.send(22)['task']['taskId'],switch_id)
        with self.assertRaises(ValueError):self.ack(23,switch_id,status='paused',containerId='c'*64)
        if not uncertain:
            self.ack(24,switch_id,status='paused',containerId='d'*64)
            self.assertEqual(self.tasks.staged_history(self.a,'e',guard)['switch']['status'],'paused');return
        self.ack(24,switch_id,status='failed',containerId='',errorCode='SWITCH_UNKNOWN')
        self.send(25,'/node/report',report=dict(self.report,restoreInspect=True))
        def inspect(key):return self.enqueue(op='restoreInspect',boot=dict(protection=guard),request_id='inspect:'+guard+':'+key*32)
        task=inspect('1')['taskId'];self.assertEqual(inspect('1')['taskId'],task)
        with self.assertRaises(ValueError):inspect('2')
        self.assertEqual(self.send(26)['task']['boot']['switchId'],switch_id)
        with self.assertRaises(ValueError):self.ack(27,task,status='paused',containerId='c'*64)
        self.ack(28,task,status='failed',containerId='',errorCode='SWITCH_UNKNOWN')
        retry=inspect('2')['taskId'];self.send(29);self.ack(30,retry,status='paused',containerId='d'*64)
        self.assertEqual(self.tasks.staged_history(self.a,'e',guard)['switch']['status'],'paused')
        with self.assertRaises(ValueError):inspect('3')




    def test_snapshot_catalog_receipts(self):
        tid=self.enqueue()['taskId'];self.send(2);self.ack(3,tid)
        data=dict(containerId='f'*64,target='sha256:'+'a'*64)
        snap=self.enqueue(op='upgradeSnapshot',boot=data,request_id='first')['taskId']
        self.send(4);self.assertEqual(self.tasks.snapshot_history(self.a,'e'),[])
        with self.assertRaises(ValueError):self.ack(5,snap,status='snapshotted',containerId='b'*64)
        self.assertEqual(self.tasks.snapshot_history(self.a,'e'),[])
        self.ack(6,snap,status='snapshotted');self.ack(7,snap,status='snapshotted')
        rejected=self.enqueue(op='upgradeSnapshot',boot=data,request_id='second')['taskId']
        self.send(8);self.ack(9,rejected,status='failed',errorCode='SNAPSHOT_SPACE')
        item,=Tasks(self.org).snapshot_history(self.a,'e')
        self.assertEqual((item['taskId'],item['source'],item['target']),(snap,IMAGE,data['target']))
        self.assertTrue(item['received']);self.assertEqual(self.tasks.snapshot_history(self.b,'e'),[])
        self.assertEqual(self.tasks.snapshot_history(self.a,'other'),[])
        req=dict(tenant=self.a,node=self.node,employee='e',assignment='a',image=IMAGE,op='snapshotVerify',boot=dict(snapshot=snap),request_id='verify-1')
        with self.assertRaisesRegex(ValueError,'NODE_UPGRADE_REQUIRED'):self.tasks.enqueue(**req)
        self.send(10,'/node/report',report=dict(self.report,snapshotVerify=True))
        with self.assertRaises(ValueError):self.tasks.enqueue(**dict(req,boot=dict(snapshot=rejected)))
        job=self.tasks.enqueue(**req);self.assertEqual(self.tasks.enqueue(**req),job)
        packet=self.send(11)['task'];self.assertEqual(packet['boot']['snapshot'],snap)
        with self.assertRaises(ValueError):self.ack(12,job['taskId'],status='verified',containerId='a'*64)
        self.ack(13,job['taskId'],status='verified')
        self.assertEqual(self.tasks.snapshot_history(self.a,'e')[0]['validation'],'verified')


    def test_recover_exact_upgrade(self):
        tid=self.enqueue()['taskId'];self.send(2);self.ack(3,tid)
        data=dict(containerId='f'*64,target='sha256:'+'a'*64)
        snap=self.enqueue(op='upgradeSnapshot',boot=data,request_id='snapshot-A')['taskId']
        self.send(4);self.ack(5,snap,status='snapshotted')
        task=self.enqueue(op='upgradeApply',boot=dict(data,snapshot=snap),request_id='apply:'+snap)['taskId']
        original=self.send(6)['task'];self.ack(7,task,status='failed',errorCode='UPGRADE_UNKNOWN',containerId='')
        args=(self.a,'e',task,snap,data['containerId'],data['target'])
        with self.assertRaises(ValueError):self.tasks.recover_upgrade(*args[:-1],'sha256:'+'c'*64)
        with self.assertRaises(ValueError):self.tasks.recover_upgrade(self.b,*args[1:])
        self.tasks.recover_upgrade(*args);self.assertEqual(self.send(8)['task'],original)
        self.ack(9,task,status='upgraded',containerId='d'*64)
        with self.assertRaises(ValueError):self.tasks.recover_upgrade(*args)

    def test_cutover_receipt(self):
        tid=self.enqueue()['taskId'];self.send(2);self.ack(3,tid)
        target='sha256:'+'a'*64
        payload=dict(containerId='f'*64,target=target)
        snap=self.enqueue(op='upgradeSnapshot',boot=payload,request_id='snapshot-A')['taskId']
        self.send(4);self.ack(5,snap,status='snapshotted')
        req=dict(op='upgradeApply',boot=dict(payload,snapshot=snap),request_id='apply:'+snap)
        with self.assertRaises(ValueError):self.enqueue(**dict(req,boot=dict(req['boot'],target='sha256:'+'e'*64)))
        job=self.enqueue(**req)['taskId'];self.send(6)
        with self.assertRaises(ValueError):self.ack(7,job,status='upgraded')
        self.ack(8,job,status='upgraded',containerId='b'*64)
        with self.assertRaises(ValueError):self.enqueue(op='state',boot={},request_id='old')
        self.enqueue(op='state',boot={},request_id='new',image=target)

    def test_snapshot_receipt(self):
        tid=self.enqueue()['taskId'];self.send(2);self.ack(3,tid)
        job=self.enqueue(op='upgradeSnapshot',boot=dict(containerId='f'*64,target='sha256:'+'a'*64),request_id='snapshot-A')
        self.assertEqual(self.send(4)['task']['op'],'upgradeSnapshot')
        with self.assertRaises(ValueError):self.ack(5,job['taskId'],status='ready')
        with self.assertRaises(ValueError):self.ack(6,job['taskId'],containerId='d'*64,status='snapshotted')
        self.ack(7,job['taskId'],status='snapshotted')
        self.assertEqual(self.tasks.get(self.a,job['taskId'])['status'],'snapshotted')

    def test_image_bound_to_delivered_upgrade(self):
        import hashlib,base64
        tid=self.enqueue()['taskId'];self.send(2);self.ack(3,tid)
        target='sha256:'+'a'*64;data=b'fixture-image';sha=hashlib.sha256(data).hexdigest()
        self.enterContext(patch.dict(os.environ,DE_WORKER_CATALOG=json.dumps({'next':target}),DE_IMAGE_STORE=str(self.folder)))
        (self.folder/(sha+'.tar.gz')).write_bytes(data)
        (self.folder/'index.json').write_text(json.dumps({target:dict(size=len(data),sha256=sha)}))
        task=self.enqueue(op='upgradeCheck',boot=dict(containerId='f'*64,target=target),request_id='image')['taskId']
        query=dict(taskId=task,index=0)
        with self.assertRaises(ValueError):self.send(4,'/node/image',**query)
        self.send(4)
        with self.assertRaises(ValueError):self.send(5,'/node/image',taskId=tid,index=0)
        with self.assertRaises(ValueError):self.send(5,'/node/image',taskId=task,index=1)
        reply=self.send(5,'/node/image',**query)
        self.assertEqual(base64.b64decode(reply['data']),data);self.assertEqual(reply['target'],target)
        self.ack(6,task,status='ready')
        with self.assertRaises(ValueError):self.send(7,'/node/image',**query)

    def test_upgrade_probe(self):
        tid=self.enqueue()['taskId'];self.send(2);self.ack(3,tid)
        target='sha256:'+'a'*64
        params=dict(op='upgradeCheck',boot=dict(containerId='f'*64,target=target),request_id='probe-A')
        with self.assertRaises(ValueError):self.enqueue(**dict(params,tenant=self.b))
        for invalid in (IMAGE,'latest','https://registry.invalid'):
            with self.assertRaises(ValueError):self.enqueue(**dict(params,boot=dict(containerId='f'*64,target=invalid)))
        job=self.enqueue(**params);self.assertEqual(job,self.enqueue(**params))
        task=self.send(4)['task'];self.assertEqual(task['boot'],params['boot'])
        with self.assertRaises(ValueError):self.ack(5,job['taskId'],status='ready',containerId='a'*64)
        with self.assertRaises(ValueError):self.ack(6,job['taskId'],status='running')
        self.ack(7,job['taskId'],status='ready')
        self.assertEqual(self.tasks.get(self.a,job['taskId'])['status'],'ready')
        self.assertIsNone(self.send(8)['task'])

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
        with self.assertRaisesRegex(ValueError,'NODE_BUSY'):
            self.org.dispatch('root', 'deleteTenant', {'id': self.a})
        job=self.send(2)['task'];self.ack(3,job['taskId'])
        self.org.dispatch('root', 'deleteTenant', {'id': self.a})
        # Node transport remains valid, but the deleted tenant can no longer schedule work.
        self.assertIsNone(self.send(4)['task'])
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
