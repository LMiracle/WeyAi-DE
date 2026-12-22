"""Batch admission: one canary first, no new work after failure or cancellation."""
import test_oneclick51
from batch52 import Batches


class Batch(test_oneclick51.OneClick):

    def prepare(self):
        self.ids=[self.e]
        for n in ('2','3'):
            employee=self.f.reserve('test','owner',dict(name='QA'+n,role='role',nodeId='a'*32,requestId=n*32,imageId=self.image))
            self.p.submit(self.f.get('test',employee),'activate',dict(assignment='a'))
            self.ack('running',n);self.ids.append(employee)
        self.batch=Batches(self.u);self.key='a'*32
        self.batch.create('test',self.key,'target',self.ids)
        self.batch.advance()

    def finish_first(self):
        for state in ['ready','paused','snapshotted','upgraded','running']:
            self.ack(state,'a' if state in ('upgraded','running') else 'e');self.batch.advance()

    def test_second_failed_third_untouched(self):
        self.prepare();self.finish_first()
        self.boot();self.batch=Batches(self.u);self.batch.advance()
        self.ack('failed','',error='IMAGE_SPACE');self.batch.advance()
        self.assertEqual(self.batch.get('test',self.key)['stage'],'failed')
        self.assertIsNone(self.u.latest('test',self.ids[2]))
        self.assertEqual(self.f.get('test',self.e)['profile']['imageId'],self.target)
        with self.assertRaises(ValueError):self.batch.get('other',self.key)

    def test_resume_rechecks_grant(self):
        self.prepare();self.batch.control('test',self.key,'pause');self.finish_first()
        self.allowed=False;self.batch.control('test',self.key,'resume');self.batch.advance()
        self.assertEqual(self.batch.get('test',self.key)['stage'],'failed')
        self.assertIsNone(self.u.latest('test',self.ids[1]))
        self.assertIsNone(self.u.latest('test',self.ids[2]))

    def test_changed_target_stops_pending_work(self):
        self.prepare();self.u.catalog['target']='sha256:'+'f'*64
        self.assertEqual(self.batch.get('test',self.key)['pos'],0)
        self.ack('ready');self.batch.advance()
        self.assertEqual(self.batch.get('test',self.key)['stage'],'failed')
        self.assertIsNone(self.u.latest('test',self.ids[1]))

    def test_manual_first_blocks_batch_until_receipt(self):
        self.u.begin('test',self.req)
        self.batch=Batches(self.u);self.batch.create('test','b'*32,'target',[self.e]);self.batch.advance()
        self.assertTrue(self.batch.latest('test')['waiting'])
        self.assertIsNone(self.u.latest('test',self.e))
        self.ack('ready');self.batch.advance()
        self.assertEqual(self.batch.latest('test')['current'],'checking')

    def test_shared_node_wait_and_release(self):
        e=self.f.reserve('other','owner',dict(name='other',role='role',nodeId='a'*32,requestId='9'*32,imageId=self.image))
        self.p.submit(self.f.get('other',e),'activate',dict(assignment='b'));self.ack('running','9')
        self.prepare();self.batch.create('other','b'*32,'target',[e]);self.batch.advance()
        self.assertIsNone(self.u.latest('other',e))
        self.assertTrue(self.batch.latest('other')['waiting'])
        with self.assertRaisesRegex(ValueError,'NODE_BUSY'):
            self.u.start('other',dict(tenantId='other',id=e,version='target',requestId='4'*32))
        self.boot();self.batch=Batches(self.u);self.batch.advance()
        self.assertTrue(self.batch.latest('other')['waiting'])
        self.batch.control('test',self.key,'cancel');self.finish_first()
        self.assertEqual(self.batch.latest('test')['stage'],'cancelled')
        self.assertEqual(self.u.latest('other',e)['stage'],'checking')
        self.assertFalse(self.batch.latest('other')['waiting'])
        self.assertIsNone(self.u.latest('test',self.ids[1]))

    def test_retry_only_unfinished_and_no_duplicate(self):
        self.prepare();self.finish_first();self.ack('failed','',error='IMAGE_SPACE');self.batch.advance()
        key='5'*32
        with self.assertRaises(ValueError):self.batch.retry('other',self.key,key)
        self.batch.retry('test',self.key,key);self.batch.advance()
        self.batch.retry('test',self.key,key)
        with self.assertRaises(ValueError):self.batch.retry('test',self.key,'7'*32)
        fresh,prior=self.batch.history('test')
        self.assertEqual(fresh['ids'],self.ids[1:]);self.assertEqual(fresh['retryOf'],self.key)
        self.assertEqual(prior['completed'],1);self.assertEqual(prior['stage'],'failed')
        self.assertEqual(self.batch.history('other'),[])
        self.assertEqual(self.u.latest('test',self.e)['stage'],'done')

    def test_public_progress(self):
        self.prepare();self.assertIsNone(self.batch.latest('other'))
        self.batch.control('test',self.key,'pause');self.finish_first()
        result=self.batch.latest('test')
        self.assertEqual(result['completed'],1);self.assertEqual(result['ids'],self.ids)
        self.assertNotIn('jobs',result);self.assertEqual(result['stage'],'paused')

    def test_pause_cancel_and_replay(self):
        self.prepare();self.batch.control('test',self.key,'pause');self.finish_first()
        self.assertIsNone(self.u.latest('test',self.ids[1]))
        self.batch.control('test',self.key,'cancel');self.batch.create('test',self.key,'target',self.ids);self.batch.advance()
        self.assertEqual(self.batch.get('test',self.key)['stage'],'cancelled')
        self.assertIsNone(self.u.latest('test',self.ids[1]))
        with self.assertRaises(ValueError):self.batch.create('test',self.key,'target',self.ids[::-1])
