"""Host contract. No live transport. Real DB scope tests have an independent one-shot receipt."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'de-server/tenant'))
import docker_history_pg as m
class Contract(unittest.TestCase):
    def setUp(self):
        self.scope=dict(tenant='alpha',workspace='ws',employee='sales',room='orig',owner='ordinary',grant_id='a'*32,request_id='b'*32,snapshot_sha256='c'*64)
        self.origin=dict(realm='d'*64,role='qa_reader',database='private_db',database_oid='10001')
        self.tags=dict(lease_id='e'*32,native_fence_sha256='f'*64)
        self.calls=[];self.modify=lambda r:r
        def transport(n):
            self.calls.append(n);return self.modify(dict(self.scope,**self.origin,challenge=n,rows=[]))
        self.reader=m.HistoryReader(self.scope,self.origin,transport)
    def test_fresh_before_read_and_exact_post_context(self):
        expected={k:self.scope[k] for k in ('workspace','employee','room','owner')};self.assertEqual(self.reader.before(),dict(expected,rows=[]));ctx=self.scope|self.tags
        self.assertEqual(self.reader.for_lease(**self.tags)('sql',ctx),dict(ctx,source='sql',rows=[]));self.assertEqual(len(set(self.calls)),2)
    def test_different_owner_request_or_lease_never_opens_db(self):
        read=self.reader.for_lease(**self.tags);ctx=self.scope|self.tags
        for name in ctx:
            with self.assertRaises(m.Problem):read('sql',ctx|{name:'different'})
        with self.assertRaises(m.Problem):read('member',ctx)
        self.assertEqual(self.calls,[])
    def test_reject_wrong_authority_replay_and_abnormal_projection(self):
        self.reader.before();old=self.calls[0]
        for vals in ({'realm':'0'*64},{'role':'other'},{'database':'copy'},{'database_oid':'10002'},{'workspace':'other'},{'challenge':old},{'rows':None},{'rows':[['x',True,'a','text','0'*64,None]]},{'extra':'x'}):
            self.modify=lambda r:r|vals
            with self.assertRaises(m.Problem):self.reader.before()
    def test_raw_transport_errors_do_not_escape(self):
        def broken(_):raise RuntimeError('synthetic-private-value')
        obj=m.HistoryReader(self.scope,self.origin,broken)
        with self.assertRaisesRegex(m.Problem,'^DOCKER_HISTORY_DB_READ$'):obj.before()
    def test_pinned_scope_not_mutable_through_enrollment_argument(self):
        self.scope['tenant']='other';self.origin['role']='other'
        with self.assertRaises(m.Problem):self.reader.before()
if __name__=='__main__':unittest.main()
