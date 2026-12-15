"""Member history consumer contract. No native server or existing credential involved."""
from pathlib import Path
from hashlib import sha256
import sys,unittest
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'de-server/tenant'))
import docker_history_member as m
scope=dict(tenant='t',workspace='ws',owner='owner',employee='employee',room='original-dm',grant_id='1'*32,request_id='2'*32,snapshot_sha256='3'*64)
tags=dict(lease_id='4'*32,native_fence_sha256='5'*64);ctx=scope|tags

def principal():return dict(user=dict(id='owner',isAdmin=False),activeCompanyId='ws',companies=[dict(id='ws',role='member')])
def msg(n):return dict(id='m'+str(n),conversationId='original-dm',authorId='owner',kind='text',body='原问😀'*90 if n==1 else '消息'+str(n),sequence=n,quotedMessageId=None,quoted=None)
class Cases(unittest.TestCase):
    def setUp(self):
        self.me=principal();self.rows=[msg(i) for i in range(1,102)];q=self.rows[0];self.rows[-1].update(authorId='employee',quotedMessageId=q['id'],quoted=dict(id=q['id'],kind='text',authorId='owner',sequence=1,body=q['body'][:240]));self.log=[]
        def get(room,workspace,resource,before,deadline):
            self.log.append((room,workspace,resource,before));self.assertEqual((room,workspace),('original-dm','ws'))
            if resource=='principal':return self.me
            self.assertEqual(resource,'history');return [r for r in self.rows if before is None or r['sequence']<before][-100:]
        self.reader=m.MemberHistoryReader(scope,get);self.read=self.reader.for_lease(**tags)
    def test_hidden_room_uses_original_id_and_cursor_hashes_unicode_preview(self):
        r=self.read('member',ctx);self.assertEqual(r['source'],'member');self.assertEqual([v[0] for v in r['rows']],['m'+str(i) for i in range(1,102)])
        self.assertEqual(r['rows'][0][4],sha256(self.rows[0]['body'].encode()).hexdigest());self.assertEqual(r['rows'][-1][-1][4],sha256(self.rows[0]['body'][:240].encode()).hexdigest())
        self.assertEqual(self.log,[('original-dm','ws','principal',None),('original-dm','ws','history',None),('original-dm','ws','history',2),('original-dm','ws','principal',None)])
    def test_no_request_for_changed_context_or_wrong_source(self):
        for k in ctx:
            with self.assertRaises(m.Problem):self.read('member',ctx|{k:'different'})
        with self.assertRaises(m.Problem):self.read('sql',ctx)
        self.assertEqual(self.log,[])
    def test_no_history_for_admin_foreign_membership_or_wrong_owner(self):
        for change in [dict(user=dict(isAdmin=True,id='owner')),dict(user=dict(isAdmin=False,id='other')),dict(companies=[dict(id='ws',role='owner')]),dict(companies=[dict(id='ws',role='member'),dict(id='B',role='member')]),dict(activeCompanyId='B')]:
            self.me=principal()|change;self.log.clear()
            with self.assertRaises(m.Problem):self.read('member',ctx)
            self.assertEqual([r[2] for r in self.log],['principal'])
    def test_refuse_cross_room_duplicates_or_missing_quote(self):
        for change in [dict(conversationId='other'),dict(id='m2'),dict(quotedMessageId='gone',quoted=None),dict(sequence=True)]:
            self.rows=[msg(1),msg(2)|change] if 'id' not in change else [msg(1)|change,msg(2)]
            with self.assertRaises(m.Problem):self.read('member',ctx)
    def test_member_identity_must_hold_until_read_finishes(self):
        def wire(room,workspace,resource,cursor,deadline):
            if resource=='history':return []
            self.log.append(resource);return principal() if len(self.log)==1 else principal()|dict(user=dict(isAdmin=False,id='other'))
        with self.assertRaises(m.Problem):m.MemberHistoryReader(scope,wire).for_lease(**tags)('member',ctx)
    def test_bounded_empty_history_and_nonempty_page_cap(self):
        self.rows=[];self.assertEqual(self.read('member',ctx)['rows'],[]);self.rows=[msg(n) for n in range(1,2001)];self.log.clear()
        with self.assertRaises(m.Problem):self.read('member',ctx)
        self.assertEqual(sum(x[2]=='history' for x in self.log),20)
    def test_no_fallback_or_raw_error_disclosure(self):
        calls=[]
        def broken(*args):calls.append(1);raise OSError('SYNTHETIC-PRIVATE-BODY')
        with self.assertRaisesRegex(m.Problem,'^DOCKER_HISTORY_MEMBER_READ$'):m.MemberHistoryReader(scope,broken).for_lease(**tags)('member',ctx)
        self.assertEqual(calls,[1])
if __name__=='__main__':unittest.main()
