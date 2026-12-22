import json,unittest,tempfile
from pathlib import Path
from test_placement20 import Queue
from fleet16 import Fleet
from placement20 import Placement
from upgrade20 import UpgradeChecks

class OneClick(unittest.TestCase):
    def setUp(self):
        self.f=Fleet(Path(self.enterContext(tempfile.TemporaryDirectory()))/'fleet.sqlite',[])
        self.q=Queue();self.image='sha256:'+'b'*64;self.target='sha256:'+'c'*64
        self.e=self.f.reserve('test','owner',dict(name='QA',role='role',nodeId='a'*32,requestId='d'*32,imageId=self.image))
        self.p=Placement(self.f,self.q,self.image);self.p.submit(self.f.get('test',self.e),'activate',dict(assignment='a'))
        self.q.jobs['d'*32].update(status='running',containerId='e'*64);self.p.reconcile()
        self.req=dict(tenantId='test',id=self.e,version='target',requestId='1'*32)
        self.allowed=True;self.boot()
    def boot(self):
        self.u=UpgradeChecks(self.p,json.dumps({'target':self.target}));self.u.authorized=lambda t,e:self.allowed
    def ack(self,status,cid='e',error=''):
        pending,=[x for x in self.q.jobs.values() if x['status']=='pending']
        pending.update(status=status,containerId=cid*64,errorCode=error)
        self.p.reconcile();self.u.reconcile()
    def test_restart_and_resume(self):
        a=self.u.start('test',self.req);self.assertEqual(a,self.u.start('test',self.req))
        with self.assertRaises(ValueError):self.u.start('test',dict(self.req,requestId='2'*32))
        self.ack('ready');self.boot();self.u.reconcile();self.ack('paused');self.ack('snapshotted');self.ack('upgraded','a');self.ack('running','a')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'done');self.assertEqual(self.f.get('test',self.e)['profile']['imageId'],self.target)
        self.assertIsNone(self.u.latest('other',self.e));self.assertEqual(len(self.q.jobs),6)
    def test_expired_authority(self):
        self.u.start('test',self.req);self.ack('ready');self.ack('paused');self.allowed=False;self.ack('snapshotted')
        self.assertFalse(any(j['status']=='pending' for j in self.q.jobs.values()));self.assertEqual(self.f.get('test',self.e)['status'],'paused')
    def test_low_space_returns_to_source(self):
        self.u.start('test',self.req);self.ack('ready');self.ack('paused');self.ack('failed',cid='',error='SNAPSHOT_SPACE')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'resuming')
        self.boot();self.u.reconcile();self.ack('running')
        job=self.u.latest('test',self.e);self.assertEqual((job['stage'],job['error']),('rolledBack','SNAPSHOT_SPACE'))
        self.assertEqual(self.f.get('test',self.e)['profile']['imageId'],self.image)
    def test_snapshot_failure_keeps_manual_pause(self):
        self.p.submit(self.f.get('test',self.e),'pause',{});self.ack('paused')
        self.u.start('test',self.req);self.ack('ready');self.ack('failed',cid='',error='SNAPSHOT_SPACE')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'failed')
        self.assertFalse(any(j['status']=='pending' for j in self.q.jobs.values()))
    def test_unconfirmed_source_not_resumed(self):
        self.u.start('test',self.req);self.ack('ready');self.ack('paused');self.ack('failed',error='RESTORE_FAILED')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'blocked')
        self.assertFalse(any(j['status']=='pending' for j in self.q.jobs.values()))
    def test_revoke_wins_over_rollback(self):
        self.u.start('test',self.req);self.ack('ready');self.ack('paused');self.allowed=False;self.ack('failed',cid='',error='SNAPSHOT_SPACE')
        self.assertEqual(self.u.latest('test',self.e)['error'],'AUTH_CHANGED')
        self.assertFalse(any(j['status']=='pending' for j in self.q.jobs.values()))
    def test_blocked_requires_signed_original(self):
        self.u.start('test',self.req);self.ack('ready');self.ack('paused');self.ack('failed',error='RESTORE_FAILED')
        request={k:v for k,v in self.req.items() if k!='version'}
        with self.assertRaises(ValueError):self.u.verify_source('other',request)
        self.u.verify_source('test',request);self.ack('paused','c')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'blocked')
        self.u.verify_source('test',request);self.ack('paused');self.ack('running')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'rolledBack')
        with self.assertRaises(ValueError):self.u.verify_source('test',request)
    def test_pause_timeout_observes_before_deciding(self):
        self.u.start('test',self.req);self.ack('ready');self.ack('failed',error='TASK_TIMEOUT')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'checkingPause')
        self.boot();self.u.reconcile();self.ack('running')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'failed')
        self.assertEqual(self.p.state('test',self.e)['stage'],'running')
        self.assertFalse(any(j['status']=='pending' for j in self.q.jobs.values()))
    def test_late_pause_recovers_without_switch(self):
        self.u.start('test',self.req);self.ack('ready');self.ack('failed',error='TASK_TIMEOUT');self.ack('paused')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'resuming');self.ack('running')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'rolledBack')
        self.assertTrue(all(not k.startswith('snapshot:') for k in self.q.jobs))
    def test_manual_backup_without_catalog(self):
        self.u.catalog={};self.q.backup_capable=lambda t,node:True
        body={k:v for k,v in self.req.items() if k!='version'}
        self.u.backup('test',body);self.ack('paused');self.boot();self.u.catalog={};self.u.reconcile()
        self.ack('snapshotted');self.ack('running')
        self.u.backup('test',body)
        self.assertEqual(self.u.latest('test',self.e)['stage'],'done')
        self.assertEqual([j['op'] for j in self.q.jobs.values()],['activate','pause','manualBackup','resumeUpgrade'])
        self.assertEqual(self.f.get('test',self.e)['profile']['imageId'],self.image)

    def test_backup_incompatible_node_no_pause(self):
        self.q.backup_capable=lambda t,node:False
        with self.assertRaisesRegex(ValueError,'NODE_UPGRADE_REQUIRED'):
            self.u.backup('test',{k:v for k,v in self.req.items() if k!='version'})
        self.assertIsNone(self.u.latest('test',self.e));self.assertEqual(len(self.q.jobs),1)

    def test_protect_restart_and_replay(self):
        req=dict(tenantId='test',id=self.e,requestId='3'*32,snapshot='b'*32)
        self.u.protect('test',req);self.boot();self.u.reconcile()
        with self.assertRaises(ValueError):self.u.protect('test',dict(req,snapshot='f'*32))
        with self.assertRaises(ValueError):self.u.backup('test',{k:v for k,v in req.items() if k!='snapshot'})
        self.ack('verified','c');self.ack('paused');self.ack('snapshotted');self.ack('running')
        self.u.protect('test',req);job=self.u.latest('test',self.e)
        self.assertEqual(job['stage'],'done');self.assertEqual(job['restoreSource'],req['snapshot'])
        self.assertTrue(job['protection']);self.assertNotEqual(job['protection'],req['snapshot'])
        self.assertEqual([x['op'] for x in self.q.jobs.values()],['activate','snapshotVerify','pause','manualBackup','resumeUpgrade'])

    def test_protect_failure_before_pause(self):
        self.u.protect('test',dict(tenantId='test',id=self.e,requestId='3'*32,snapshot='b'*32))
        self.ack('failed','c',error='SNAPSHOT_INVALID')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'failed');self.assertEqual(len(self.q.jobs),2)

    def test_protect_revoke_while_verifying(self):
        self.u.protect('test',dict(tenantId='test',id=self.e,requestId='3'*32,snapshot='b'*32))
        self.allowed=False;self.ack('verified','c')
        self.assertEqual(self.u.latest('test',self.e)['error'],'AUTH_CHANGED');self.assertEqual(len(self.q.jobs),2)

    def test_switch_crash_before_enqueue(self):
        from unittest.mock import patch
        with self.f.transaction() as db:
            db.execute("INSERT INTO switches53 VALUES(?,?,?,?,?,?,?,'pending')",('test',self.e,'guard','e'*64,'f'*64,'a','a'*32))
        self.boot()
        with patch.object(self.q,'staged_history',create=True,return_value={'switch':None}):
            self.u.reconcile_switches()
        self.assertFalse(self.u.busy('test',self.e))
        self.assertEqual(len(self.q.jobs),1)

    def test_rollback(self):
        self.u.start('test',self.req);self.ack('ready');self.ack('paused');self.ack('snapshotted');self.ack('failed',error='ROLLED_BACK');self.ack('running')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'rolledBack');self.assertEqual(self.f.get('test',self.e)['profile']['imageId'],self.image)
    def test_keep_paused(self):
        self.p.submit(self.f.get('test',self.e),'pause',{});self.ack('paused');self.u.start('test',self.req);self.ack('ready');self.ack('snapshotted');self.ack('upgraded','a')
        self.assertEqual(self.u.latest('test',self.e)['stage'],'done');self.assertEqual(self.f.get('test',self.e)['status'],'paused')
