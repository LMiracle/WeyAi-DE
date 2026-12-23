import json,os,shutil,tempfile,subprocess,unittest
from pathlib import Path
from unittest.mock import patch
from provision16 import Provision

class Grant(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.node='a'*32;self.url='https://api.invalid/v1';self.secret='synthetic-local-qa-key'
        self.enterContext(patch.dict(os.environ,dict(DE_NODE_PUBLIC_KEYS=str(self.home),DE_IM_URL='http://im',DE_SLOTS='fixed',DE_WEYTOKEN_URL=self.url,DE_DSH16='1'),clear=False))
        self.cmd={}
        for name in ['server','agent','other']:
            key=self.home/(name+'.key');key.write_bytes(os.urandom(32))
            script=self.home/(name+'.mjs');script.write_text(Path(__file__).with_name('grant16.mjs').read_text().replace('/run/secrets/de_slot_wrap',key.as_posix()))
            self.cmd[name]=[shutil.which('node'),str(script)]
        self.enterContext(patch('provider16.COMMAND',self.cmd['server']))
        self.p=Provision(self.home);self.p.fleet.reserve('t','owner',dict(name='busy',role='QA'))
        self.p.allocate_node=lambda t,n:'sha256:'+'a'*64
        self.sent=[]
        def submit(slot,op,boot):
            self.sent.append(boot);return dict(id=slot['id'],status='pending')
        self.p.submit_node=submit
        self.enterContext(patch('provision16.post',return_value=dict(workspace='t',assignment='assignment',renewalKey='b'*64)))
    def onboard(self,**extra):
        req=dict(nodeId=self.node,requestId='f'*32,owner='owner',name='QA',role='Test',apiKey=self.secret,modelName='openai/gpt-6.2-sol',dshWorkspace=True)
        req.update(extra)
        return self.p.dispatch(dict(role='admin',tenant='t'),'onboard',req,dict(members=[dict(id='owner',active=True)]))
    def test_rotation_reservation(self):
        from governance24 import Governance
        from placement20 import Placement
        from unittest.mock import Mock
        path=self.home/(self.node+'.pub')
        path.write_bytes(subprocess.check_output([*self.cmd['agent'],'public'],input=b'{}'))
        emp=self.onboard()['id'];fleet=self.p.fleet;tasks=Mock();tasks.enqueue.return_value={'taskId':'rotate1'}
        deploy=Placement(fleet,tasks,'sha256:'+'a'*64)
        with fleet.transaction() as db:
            db.execute("UPDATE slots SET status='paused',modelGrant='revoked' WHERE id=?",(emp,))
            db.execute("INSERT INTO placements20(tenant,employee,node,assignment,task,operation,stage,container) VALUES(?,?,?,?,?,?,?,?)",('t',emp,self.node,'assignment','previous','pause','paused','d'*64))
        gov=Governance(deploy,self.p.provider)
        body=dict(id=emp,revision=0,apiKey='synthetic-replacement-24')
        with self.assertRaisesRegex(ValueError,'KEY_UNCHANGED'):gov.begin('t','replaceKey',dict(body,apiKey=self.secret))
        gov.begin('t','replaceKey',body);gov.begin('t','replaceKey',body)
        self.assertNotIn(body['apiKey'],str(tasks.enqueue.call_args));self.assertNotIn(body['apiKey'].encode(),fleet.path.read_bytes())
        with self.assertRaisesRegex(ValueError,'KEY_IN_USE'):self.onboard(name='Other',requestId='c'*32,apiKey=body['apiKey'])
        self.assertTrue(self.p.provider.match_key('t',emp,self.url,self.secret))
        tasks.get.return_value=dict(taskId='rotate1',employeeId=emp,nodeId=self.node,assignmentId='assignment',status='paused',containerId='d'*64,errorCode='')
        Governance(deploy,self.p.provider).reconcile()
        self.assertTrue(self.p.provider.match_key('t',emp,self.url,body['apiKey']))
        self.assertFalse(gov.busy('t',emp))
        with self.assertRaisesRegex(ValueError,'STALE'):gov.begin('t','replaceKey',body)

    def test_kb_policy_receipt(self):
        from governance24 import Governance
        from placement20 import Placement
        from unittest.mock import Mock
        path=self.home/(self.node+'.pub')
        path.write_bytes(subprocess.check_output([*self.cmd['agent'],'public'],input=b'{}'))
        emp=self.onboard()['id'];fleet=self.p.fleet;tasks=Mock();tasks.enqueue.return_value={'taskId':'rotate1'}
        deploy=Placement(fleet,tasks,'sha256:'+'a'*64)
        with fleet.transaction() as db:
            db.execute("UPDATE slots SET status='paused',modelGrant='revoked' WHERE id=?",(emp,))
            db.execute("INSERT INTO placements20(tenant,employee,node,assignment,task,operation,stage,container) VALUES(?,?,?,?,?,?,?,?)",('t',emp,self.node,'assignment','previous','pause','paused','d'*64))
        gov=Governance(deploy,self.p.provider)
        body=dict(id=emp,revision=0,user='qa-user',libraries=['kb1'])
        for bad in [dict(body,org='spoof'),dict(body,libraries=['kb1','kb1']),dict(body,libraries=['*']),dict(body,apiKey='unsafe')]:
            with self.assertRaises(ValueError):gov.knowledge('t',bad,'org1')
        gov.knowledge('t',body,'org1');gov.knowledge('t',body,'org1')
        self.assertEqual(tasks.enqueue.call_count,1)
        self.assertEqual(gov.public('t',emp)['kbRevision'],0)
        tasks.get.return_value=dict(taskId='rotate1',employeeId=emp,nodeId=self.node,assignmentId='assignment',status='paused',containerId='d'*64,errorCode='')
        Governance(deploy,self.p.provider).reconcile()
        self.assertEqual(gov.public('t',emp)['kbLibraries'],['kb1'])
        self.assertTrue(self.p.provider.match_key('t',emp,self.url,self.secret))
        with self.assertRaisesRegex(ValueError,'STALE'):gov.knowledge('t',body,'org1')
        self.assertEqual(gov.public('other',emp),{})
        tasks.enqueue.return_value={'taskId':'remove1'}
        gov.knowledge('t',dict(id=emp,revision=1,user='',libraries=[]),None)
        tasks.get.return_value['taskId']='remove1';gov.reconcile()
        self.assertEqual(gov.public('t',emp)['kbLibraries'],[])
        self.assertEqual(gov.public('t',emp)['kbRevision'],2)

    def test_kb_retry_after_failure(self):
        from governance24 import Governance
        from placement20 import Placement
        from unittest.mock import Mock
        path=self.home/(self.node+'.pub')
        path.write_bytes(subprocess.check_output([*self.cmd['agent'],'public'],input=b'{}'))
        emp=self.onboard()['id'];fleet=self.p.fleet;tasks=Mock();tasks.enqueue.return_value={'taskId':'rotate1'}
        deploy=Placement(fleet,tasks,'sha256:'+'a'*64)
        with fleet.transaction() as db:
            db.execute("UPDATE slots SET status='paused',modelGrant='revoked' WHERE id=?",(emp,))
            db.execute("INSERT INTO placements20(tenant,employee,node,assignment,task,operation,stage,container) VALUES(?,?,?,?,?,?,?,?)",('t',emp,self.node,'assignment','previous','pause','paused','d'*64))
        gov=Governance(deploy,self.p.provider)
        body=dict(id=emp,revision=0,user='qa-user',libraries=['kb1'])
        gov.knowledge('t',body,'org1')
        ack=dict(taskId='rotate1',employeeId=emp,nodeId=self.node,assignmentId='assignment',status='failed',containerId='d'*64,errorCode='WORKER_FAILED')
        tasks.get.return_value=ack;gov.reconcile()
        job=dict(id=emp,taskId='rotate1',revision=0)
        self.assertEqual(gov.public('t',emp)['kbRetryTask'],'rotate1')
        for bad in [dict(job,revision=1),dict(job,taskId='different'),dict(job,libraries=['another'])]:
            with self.assertRaises(ValueError):gov.retry_knowledge('t',bad,'org1')
        with self.assertRaises(ValueError):gov.retry_knowledge('other',job,'org1')
        with self.assertRaises(ValueError):gov.retry_knowledge('t',job,'wrong')
        tasks.get.return_value=dict(ack,containerId='f'*64)
        with self.assertRaises(ValueError):gov.retry_knowledge('t',job,'org1')
        tasks.get.return_value=ack;tasks.enqueue.return_value={'taskId':'next'}
        gov.retry_knowledge('t',job,'org1')
        with self.assertRaises(ValueError):gov.retry_knowledge('t',job,'org1')
        self.assertEqual(tasks.enqueue.call_count,2)
        self.assertEqual(tasks.enqueue.call_args_list[0].args[:-1],tasks.enqueue.call_args_list[1].args[:-1])
        self.assertNotEqual(tasks.enqueue.call_args_list[0].args[-1],tasks.enqueue.call_args_list[1].args[-1])
        tasks.get.return_value=dict(ack,status='paused',errorCode='',taskId='next')
        Governance(deploy,self.p.provider).reconcile()
        self.assertEqual(gov.public('t',emp)['kbRevision'],1)
        self.assertFalse(gov.busy('t',emp))

    def test_migration_reseal(self):
        target='b'*32
        for node,role in [(self.node,'agent'),(target,'other')]:
            (self.home/(node+'.pub')).write_bytes(subprocess.check_output([*self.cmd[role],'public'],input=b'{}'))
        emp=self.onboard()['id'];provider=self.p.provider
        with self.p.fleet.transaction() as db:db.execute("UPDATE slots SET status='running' WHERE tenant='t' AND id=?",(emp,))
        slot=self.p.fleet.get('t',emp);original=slot['profile'].copy()
        dest,packet=provider.migration_packet('t',emp,target)
        self.assertNotEqual(packet,self.sent[0]['sealedGrant']);self.assertNotIn(self.secret,json.dumps(packet))
        self.assertEqual(self.p.fleet.get('t',emp)['profile'],original)
        self.assertEqual(dest,(self.home/(target+'.pub')).read_text().strip())
        for role in ('other','agent','server'):
            result=subprocess.run([*self.cmd[role],'open'],input=json.dumps(dict(scope=['t',emp,'gpt-6.2-sol',self.url],packet=packet)).encode(),capture_output=True)
            if role=='other':self.assertTrue(result.stdout.decode()==self.secret)
            else:self.assertNotEqual(result.returncode,0);self.assertFalse(result.stdout)
        with self.assertRaises(ValueError):provider.migration_packet('foreign',emp,target)
        with self.assertRaises(ValueError):provider.migration_packet('t',emp,self.node)
        (self.home/(target+'.pub')).write_bytes((self.home/(self.node+'.pub')).read_bytes())
        with self.assertRaisesRegex(ValueError,'NODE_KEY_REUSE'):provider.migration_packet('t',emp,target)
        with self.p.fleet.transaction() as db:db.execute("UPDATE slots SET modelGrant='revoked' WHERE id=?",(emp,))
        with self.assertRaisesRegex(ValueError,'FORBIDDEN'):provider.migration_packet('t',emp,target)

    def test_delivery(self):
        path=self.home/(self.node+'.pub')
        path.write_bytes(subprocess.check_output([*self.cmd['agent'],'public'],input=b'{}'))
        emp=self.onboard()['id'];boot=self.sent[0]
        self.assertNotIn(self.secret,json.dumps(boot));self.assertNotIn(self.secret.encode(),self.p.fleet.path.read_bytes())
        self.assertTrue(boot['dshWorkspace']);self.assertEqual(self.onboard()['id'],emp)
        with self.assertRaisesRegex(ValueError,'CONFLICT'):self.onboard(apiKey='other-key-value')
        with self.assertRaisesRegex(ValueError,'KEY_IN_USE'):self.onboard(name='Another',requestId='e'*32)
        self.assertEqual(len(self.sent),1)
        scope=['t',emp,'gpt-6.2-sol',self.url]
        for name,bound in [('agent',scope),('server',scope),('other',scope),('agent',['t','other',*scope[2:]]),('agent',[*scope[:3],'https://other.invalid/v1'])]:
            p=subprocess.run([*self.cmd[name],'open'],input=json.dumps(dict(scope=bound,packet=boot['sealedGrant'])).encode(),capture_output=True)
            if name=='agent' and bound==scope:self.assertEqual(p.stdout.decode(),self.secret)
            else:self.assertNotEqual(p.returncode,0);self.assertFalse(p.stdout)
    def test_missing(self):
        with self.assertRaisesRegex(ValueError,'NODE_KEY'):self.onboard()
        self.assertEqual(len(self.p.fleet.list('t')),1)
