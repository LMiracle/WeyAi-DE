from hashlib import sha256
from pathlib import Path
import copy,json,sys,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-client/service'));import member_file as mf
enc=lambda x:json.dumps(x,sort_keys=True,separators=(',',':')).encode();H=lambda b:sha256(b).hexdigest()
class MemberFile(unittest.TestCase):
    def setUp(self):
        self.raw=b'private-file';scope=dict(tenant='T',workspace='A',employee='E',instance='I',room='dm');ref=dict(attachmentId='sha256:'+H(self.raw),name='note.txt',bytes=len(self.raw));self.grant=dict(format='de-dsh-file-read/1',scope=scope,grant_id='G',session='de-'+'a'*24,message='sdk1',file=ref,active=True,issued=100,expires=180,log_sha256='a'*64);self.im=dict(room='dm',workspace='A',owner='owner',employee='E',computer='comp',origin='m1',reply='r1',sequence=2,question_sha256='a'*64,answer_sha256='b'*64);self.assoc=dict(format='de-member-file/1',scope=scope,profile='c'*64,im=self.im,grant_sha256=H(enc(self.grant)),session=self.grant['session'],message='sdk1',file=ref,log_sha256='a'*64);self.req=dict(room='dm',origin='m1',attachmentId=ref['attachmentId']);self.ctx=dict(scope=scope,profile='c'*64,owner='owner',computer='comp');self.calls=[]
    def auth(self):self.calls.append('auth');return copy.deepcopy((self.ctx,self.assoc,self.grant))
    def native(self,origin):self.calls.append('native');return copy.deepcopy(self.im)
    def content(self,link):self.calls.append('open');return self.raw
    def read(self):return mf.release(self.req,self.auth,self.native,self.content,lambda:120)
    def deny(self):
        with self.assertRaises(mf.Unavailable):self.read()
    def test_exact_join_only(self):self.assertEqual(self.read(),self.raw);self.assertEqual(self.calls.count('open'),1);self.assertEqual(self.calls.count('native'),2);self.assertGreaterEqual(self.calls.count('auth'),2)
    def test_bad_room_origin_file_fail_before_fetch(self):
        orig=self.req.copy()
        for k,v in orig.items():self.req=orig|{k:'wrong'};self.deny()
        self.assertNotIn('open',self.calls);self.assertNotIn('native',self.calls)
    def test_valid_text_without_separate_file_permission(self):self.grant['active']=False;self.assoc['grant_sha256']=H(enc(self.grant));self.deny();self.assertNotIn('open',self.calls)
    def test_expired_file_grant_not_replaced_by_dm(self):self.grant['expires']=119;self.assoc['grant_sha256']=H(enc(self.grant));self.deny();self.assertNotIn('open',self.calls)
    def test_same_hash_other_session_or_message_rejected(self):
        for field in ('session','message','log_sha256'):
            before=self.assoc[field];self.assoc[field]='elsewhere';self.deny();self.assoc[field]=before
        self.assertNotIn('open',self.calls)
    def test_changed_native_facts_and_other_owner_refused(self):
        for k in ('reply','sequence','question_sha256','answer_sha256','owner','computer','workspace'):
            self.native=lambda _,k=k:self.im|{k:'different'};self.deny()
        self.assertNotIn('open',self.calls)
    def test_wrong_signed_profile_and_tenant(self):
        self.ctx['profile']='f'*64;self.deny();self.ctx['profile']='c'*64;self.ctx['scope']=self.ctx['scope']|{'tenant':'B'};self.deny();self.assertNotIn('open',self.calls)
    def test_late_revocation_or_rebinding_yields_no_bytes(self):
        seen=iter([self.im,None]);self.native=lambda _:next(seen);self.deny();self.assertEqual(self.calls.count('open'),1)
        self.native=lambda _:self.im
        def opened(link):self.grant['grant_id']='replacement';return self.raw
        self.content=opened;self.deny()
    def test_opaque_denial_on_corrupt_bytes(self):
        self.content=lambda _:b'changed-file';self.deny()
    def build(self):
        self.log=b''.join(enc(v)+b'\n' for v in [dict(type='session',id=self.grant['session'],version=4,cwd='/work',isSeeded=False),dict(type='turn/start',data=dict(turn=1)),dict(type='user/message',data=dict(id='sdk1',role='user',source=dict(kind='user'),content=[dict(type='text',text='ask'),dict(type='file',attachment=self.grant['file'])])),dict(type='assistant/message',data=dict(message=dict(role='assistant',content=[dict(type='text',text='done')]))),dict(type='turn/end',data=dict(turn=1,reason=dict(kind='completed')))])
        self.grant['log_sha256']=H(self.log);self.im.update(question_sha256=H(b'ask'),answer_sha256=H(b'done'));self.intent=dict(format='de-member-file-intent/1',**self.ctx,origin='m1',question_sha256=H(b'ask'),session=self.grant['session'],file=self.grant['file']);self.make=lambda:mf.bind_confirmed(self.intent,self.im,self.grant,self.log,120)
    def test_bind_exact_sdk_log_and_native_quote_to_prior_intent(self):
        self.build();link=self.make();self.assertEqual(link['im'],self.im);self.assertEqual(link['grant_sha256'],H(enc(self.grant)))
    def test_no_registration_on_disagreement_of_prompt_or_reply(self):
        self.build();self.im['answer_sha256']=H(b'other');self.assertRaises(mf.Unavailable,self.make);self.im['answer_sha256']=H(b'done');self.intent['origin']='different';self.assertRaises(mf.Unavailable,self.make)
    def test_no_registration_from_matching_file_outside_exact_message(self):
        self.build();self.grant['message']='elsewhere';self.assertRaises(mf.Unavailable,self.make)
if __name__=='__main__':unittest.main()
