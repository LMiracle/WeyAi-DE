from hashlib import sha256
from pathlib import Path
import copy,json,sys,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-client/service'));import member_image as mi
H=lambda x:sha256(x).hexdigest();enc=lambda x:json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
class ImageOwner(unittest.TestCase):
    def setUp(self):
        self.body=b'norm';self.scope=dict(tenant='T',workspace='ws',employee='E',instance='I',room='room');self.ctx=dict(scope=self.scope,profile='c'*64,owner='owner',computer='computer');self.sid='de-'+'a'*24;self.image=dict(attachmentId='sha256:'+H(self.body),width=16,height=8,originalDimensions=dict(width=32,height=16),bytes=4,name='fixture.png',mediaType='image/jpeg');self.intent=dict(format='de-member-image-intent/1',**self.ctx,origin='m1',session=self.sid,source_sha256=H(b'png'),question_sha256=H(b'q'),representation='normalized');self.im=dict(room='room',workspace='ws',origin='m1',reply='r2',sequence=2,question_sha256=H(b'q'),answer_sha256=H(b'a'),owner='owner',employee='E',computer='computer');self.witness=dict(intent_sha256=H(enc(self.intent)),source_sha256=H(b'png'),image=self.image);rows=[dict(type='session',version=4,id=self.sid,isSeeded=False,cwd='/work',delegationDepth=0),dict(type='turn/start',data=dict(turn=1)),dict(type='user/message',data=dict(id='msg',role='user',source=dict(kind='user'),content=[dict(type='text',text='q'),dict(type='image',attachment=self.image)])),dict(type='assistant/message',data=dict(turn=1,message=dict(role='assistant',content=[dict(type='text',text='a')]))),dict(type='turn/end',data=dict(turn=1,reason=dict(kind='completed')))];self.log=b''.join(enc(x)+b'\n' for x in rows);self.g=dict(format='de-normalized-image-read/1',scope=self.scope,grant_id='G',session=self.sid,message='msg',source_sha256=H(b'png'),log_sha256=H(self.log),image=self.image,active=True,issued=100,expires=200);self.req=dict(room='room',origin='m1',attachmentId=self.image['attachmentId'],representation='normalized');self.ops=[]
    def bind(self):return mi.bind_confirmed(self.intent,self.witness,self.im,self.g,self.log,120)
    def get(self,request=None,observe=None,opener=None):
        link=self.bind();return mi.release(request or self.req,lambda:(self.ctx,link,self.g),observe or (lambda k:self.ops.append('im') or self.im),opener or (lambda a:self.ops.append('open') or self.body),lambda:120)
    def test_normalized_only(self):self.assertEqual(self.get(),self.body);self.assertEqual(self.ops,['im','open','im'])
    def test_wrong_representation_even_with_same_digest(self):
        for rep in ('original','model_variant','file'):
            with self.assertRaises(mi.Unavailable):self.get(self.req|dict(representation=rep))
        self.assertEqual(self.ops,[])
    def test_source_and_other_object_digests_rejected(self):
        for h in (H(b'png'),H(b'smaller')):
            with self.assertRaises(mi.Unavailable):self.get(self.req|dict(attachmentId='sha256:'+h))
        self.assertFalse(self.ops)
    def test_other_room_message_unavailable(self):
        for k in ('room','origin'):
            with self.assertRaises(mi.Unavailable):self.get(self.req|{k:'other'})
        self.assertFalse(self.ops)
    def test_receipt_from_different_input_or_intent_not_bound(self):
        for k in ('source_sha256','intent_sha256'):
            old=self.witness[k];self.witness[k]='f'*64
            with self.assertRaises(mi.Unavailable):self.bind()
            self.witness[k]=old
    def test_reference_swapped_in_receipt(self):
        self.witness['image']=self.image|dict(width=8)
        with self.assertRaises(mi.Unavailable):self.bind()
    def test_incorrect_quote_or_prompt(self):
        self.im['answer_sha256']=H(b'changed')
        with self.assertRaises(mi.Unavailable):self.bind()
    def test_final_member_revocation(self):
        it=iter([self.im,None]);
        with self.assertRaises(mi.Unavailable):self.get(observe=lambda _:next(it))
        self.assertEqual(self.ops,['open'])
    def test_expired_or_rotated_after_open(self):
        def opened(a):self.g['active']=False;return self.body
        with self.assertRaises(mi.Unavailable):self.get(opener=opened)
    def test_wrong_output_not_forwarded(self):
        with self.assertRaises(mi.Unavailable):self.get(opener=lambda _:b'png')
if __name__=='__main__':unittest.main()
