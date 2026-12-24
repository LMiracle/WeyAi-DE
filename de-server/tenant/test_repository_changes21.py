import json,os,sqlite3,unittest
from unittest.mock import patch
from types import SimpleNamespace
from governance24 import Governance
from placement20 import Placement


class Changes(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE slots(id,tenant,profile,status,modelGrant);CREATE TABLE employee_grants16(fingerprint);')
        self.image='sha256:'+'d'*64
        self.enterContext(patch.dict(os.environ,DE_REPOSITORY_WORKER_IMAGE=self.image))
        self.profile=dict(imageId=self.image,plugins=['tool-fs'],modelName='qwen2.5:1.5b')
        self.db.execute("INSERT INTO slots VALUES('e','t',?,'paused','granted')",(json.dumps(self.profile),))
        fleet=SimpleNamespace(transaction=lambda:self.db,get=lambda *_:dict(profile=self.current()))
        self.ack=dict(status='paused',taskId='job',nodeId='n',employeeId='e',assignmentId='a',containerId='container',errorCode='')
        tasks=SimpleNamespace(enqueue=lambda *a:self.ack,get=lambda *_:self.ack)
        placement=Placement(fleet,tasks,self.image)
        self.db.execute("INSERT INTO placements20(tenant,employee,node,assignment,task,operation,stage,container) VALUES('t','e','n','a','pause','pause','paused','container')")
        self.gov=Governance(placement,None)
        self.items=[dict(kind='skill',name='daily',version='1.0.0',sha256='a'*64,document='private')]
    def current(self):return json.loads(self.db.execute('SELECT profile FROM slots').fetchone()[0])
    def test_repo_probe_receipt_scope(self):
        self.gov.capabilities('t','e',0,self.items);self.gov.reconcile()
        self.ack.update(taskId='probe',status='pending',containerId='')
        self.assertEqual(self.gov.probe('t','e',1)['status'],'pending')
        self.ack.update(status='verified',containerId='container')
        self.assertEqual(self.gov.probe('t','e',1,'probe')['status'],'loaded')
        self.ack['status']='ready'
        self.assertEqual(self.gov.probe('t','e',1,'probe')['status'],'active')
        self.ack.update(status='failed',errorCode='REPO_DRIFT')
        self.assertEqual(self.gov.probe('t','e',1,'probe')['status'],'drift')
        self.ack.update(status='ready',errorCode='',containerId='other')
        with self.assertRaises(ValueError):self.gov.probe('t','e',1,'probe')
        with self.assertRaises(ValueError):self.gov.probe('t','e',1,'wrong')
        with self.assertRaises(ValueError):self.gov.probe('t','e',0,'probe')
        with self.assertRaises(ValueError):self.gov.probe('other','e',1,'probe')

    def test_change_and_rollback(self):
        self.gov.capabilities('t','e',0,self.items)
        self.assertEqual(self.current(),self.profile)
        self.gov.reconcile();self.assertEqual(self.current()['repository'],self.items)
        self.assertNotIn('private',json.dumps(self.gov.public('t','e')))
        with self.assertRaisesRegex(ValueError,'STALE'):self.gov.capabilities('t','e',0,[])
        self.gov.capabilities('t','e',1,[]);self.gov.reconcile()
        self.assertEqual(self.current(),self.profile)
        self.assertEqual(self.gov.public('t','e')['repoRevision'],2)
    def test_verified_rejection_preserves_version_and_unlocks(self):
        self.gov.capabilities('t','e',0,self.items)
        self.ack.update(status='failed',errorCode='REPO_ROLLED_BACK')
        self.gov.reconcile();self.gov.reconcile()
        self.assertFalse(self.gov.busy('t','e'))
        info=self.gov.public('t','e');self.assertEqual(info['repoRevision'],0)
        self.assertEqual(info['repoFailure'],'REPO_ROLLED_BACK')
        self.assertEqual(self.current(),self.profile)
        self.ack.update(status='paused',errorCode='',taskId='second')
        self.gov.capabilities('t','e',0,self.items);self.gov.reconcile()
        info=self.gov.public('t','e');self.assertEqual(info['repoRevision'],1)
        self.assertFalse(info['repoFailure'])

    def test_missing_or_foreign_receipt_stays_fenced(self):
        self.gov.capabilities('t','e',0,self.items)
        for status,error,cid in [('pending','',''),('failed','WORKER_FAILED','container'),('failed','REPO_ROLLED_BACK','foreign')]:
            self.ack.update(status=status,errorCode=error,containerId=cid);self.gov.reconcile()
            self.assertTrue(self.gov.busy('t','e'));self.assertEqual(self.current(),self.profile)

    def test_receipt_and_scope(self):
        with self.assertRaises(ValueError):self.gov.capabilities('other','e',0,self.items)
        self.db.execute("UPDATE slots SET status='running'")
        with self.assertRaises(ValueError):self.gov.capabilities('t','e',0,self.items)
        self.db.execute("UPDATE slots SET status='paused'")
        self.gov.capabilities('t','e',0,self.items);self.ack['containerId']='wrong';self.gov.reconcile()
        self.assertTrue(self.gov.busy('t','e'));self.assertEqual(self.current(),self.profile)
