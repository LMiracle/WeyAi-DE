import tempfile,unittest,os,secrets
from pathlib import Path
from unittest.mock import patch
from fleet16 import Fleet
from placement20 import Placement

class Queue:
    def __init__(self):self.jobs={}
    def enqueue(self,t,n,e,a,i,op,boot,r):
        self.jobs.setdefault(r,dict(op=op,taskId=r,employeeId=e,assignmentId=a,nodeId=n,status='pending',errorCode='',containerId=''))
        return self.jobs[r]
    def restore_source(self,*args):pass
    def backup_capable(self,t,node):return True
    def upgrade_pending(self,node):
        return any(j['nodeId']==node and j['status']=='pending' and j.get('op') in ('upgradeCheck','upgradeSnapshot','upgradeApply') for j in self.jobs.values())
    def get(self,t,task):return self.jobs[task]

class TestPlacement(unittest.TestCase):
    def setUp(self):
        base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.fleet=Fleet(base/'fleet.sqlite',[]);self.tasks=Queue()
        self.n='a'*32;self.image='sha256:'+'b'*64
        self.key=self.fleet.reserve('test','owner',dict(name='QA',role='role',nodeId=self.n,requestId='c'*32,imageId=self.image))
        self.slot=self.fleet.get('test',self.key)
        self.p=Placement(self.fleet,self.tasks,self.image)
    def test_reconcile(self):
        boot=dict(assignment='assignment',token='not-stored-in-fleet')
        job=self.p.submit(self.slot,'activate',boot)
        self.assertEqual(job,self.p.submit(self.slot,'activate',boot));self.assertEqual(len(self.tasks.jobs),1)
        self.assertEqual(self.fleet.get('test',self.key)['status'],'pending')
        rec=self.tasks.jobs[job['taskId']];rec.update(containerId='d'*64,status='running')
        self.p.reconcile();self.p.reconcile()
        self.assertEqual(self.fleet.get('test',self.key)['status'],'running')
        self.assertNotIn(b'not-stored-in-fleet',self.fleet.path.read_bytes())
        self.assertEqual(self.p.state('other',self.key),None)
        second=self.p.submit(self.fleet.get('test',self.key),'pause',{})
        rec=self.tasks.jobs[second['taskId']];rec.update(containerId='d'*64,status='paused')
        self.p.reconcile();self.assertEqual(self.fleet.get('test',self.key)['status'],'paused')
    def test_node_revoke(self):
        job=self.p.submit(self.slot,'activate',dict(assignment='assignment'))
        self.tasks.jobs[job['taskId']].update(containerId='d'*64,status='running');self.p.reconcile()
        slot=self.fleet.get('test',self.key)
        pause=self.p.revoke(slot);self.assertEqual(pause,self.p.revoke(slot))
        self.assertEqual(self.fleet.get('test',self.key)['modelGrant'],'pending')
        self.assertEqual(len(self.tasks.jobs),2)
        self.tasks.jobs[pause['taskId']].update(containerId='d'*64,status='paused')
        Placement(self.fleet,self.tasks,self.image).reconcile()
        current=self.fleet.get('test',self.key)
        self.assertEqual((current['status'],current['modelGrant']),('paused','revoked'))
        self.assertEqual(self.p.revoke(current)['modelGrant'],'revoked')
        self.fleet.model('test',self.key,'granted');self.assertEqual(self.fleet.get('test',self.key)['status'],'paused')

    def test_wrong_assignment(self):
        job=self.p.submit(self.slot,'activate',dict(assignment='assignment'))
        self.tasks.jobs[job['taskId']].update(assignmentId='changed',status='running',containerId='d'*64)
        with self.assertRaisesRegex(ValueError,'MISMATCH'):self.p.reconcile()
        self.assertEqual(self.fleet.get('test',self.key)['status'],'pending')
