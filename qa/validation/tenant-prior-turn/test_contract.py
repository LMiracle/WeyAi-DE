from hashlib import sha256
from pathlib import Path
import json,sqlite3,sys,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-client/service'));import prior_turn as pt,retained_turn as keep
enc=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode();H=lambda x:sha256(x).hexdigest()
class Read(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close);self.db.executescript('CREATE TABLE anchor(k INTEGER PRIMARY KEY,id TEXT,seq INTEGER);CREATE TABLE scope(k INTEGER PRIMARY KEY,binding TEXT);CREATE TABLE claims(id TEXT PRIMARY KEY)');keep.setup(self.db);self.t=dict(tenant='A',workspace='ws',employee='E',host='host',instance='inst');self.reg=dict(target=self.t,computer='dev',room='dm',digest='c'*64);self.owner='user';self.bind=enc([self.t,'dev','dm','user']).decode();self.db.execute('INSERT INTO scope VALUES(1,?)',(self.bind,));self.bases={};self.calls=[]
        for i in (1,2):
            mid=f'm{i}';reply=f'r{i}';q='same question';a=f'answer {i}';sid='de-'+H(enc(['A','E','dm']))[:24];lines=[dict(type='session',id=sid,version=4),dict(type='user/message',data=dict(role='user',source=dict(kind='user'),content=[dict(type='text',text=q)])),dict(type='system/message',data=dict(secret='NO_DISCLOSURE')),dict(type='assistant/message',data=dict(message=dict(role='assistant',content=[dict(type='text',text=a)])))];raw=b''.join(enc(e)+b'\n' for e in lines);self.db.execute('INSERT INTO claims VALUES(?)',(mid,));keep.confirm(self.db,self.bind,self.reg['digest'],mid,reply,i*2,raw);self.bases[mid]=dict(room='dm',owner='user',employee='E',computer='dev',workspace='ws',origin=mid,reply=reply,sequence=i*2,question_sha256=H(q.encode()),answer_sha256=H(a.encode()))
        self.db.commit();self.db.execute('PRAGMA query_only=ON')
    def witness(self,id):self.calls.append(id);return self.bases.get(id)
    def lookup(self,id='m1',cb=None):return pt.read_turn(self.db,self.reg,self.owner,id,cb or self.witness)
    def test_old_id_returns_only_human_and_employee_text(self):
        self.assertEqual(self.lookup(),dict(origin='m1',reply='r1',question='same question',answer='answer 1'));self.assertEqual(self.calls,['m1','m1']);self.assertNotIn('NO_DISCLOSURE',str(self.lookup('m2')))
    def test_reply_id_unknown_and_unconfirmed_are_not_origins(self):
        for k in ('r1','missing','pending'):
            self.assertRaises(pt.Unavailable,self.lookup,k)
    def test_foreign_or_changed_scope_does_not_return_content(self):
        for k in ('owner','employee','computer','room','workspace','origin','reply','sequence'):
            self.assertRaises(pt.Unavailable,self.lookup,'m1',lambda _:self.bases['m1']|{k:'other'})
        self.reg['target']=self.t|dict(tenant='other');self.assertRaises(pt.Unavailable,self.lookup)
    def test_absent_grant_blocks_blob_read(self):
        sql=[];self.db.set_trace_callback(sql.append);self.assertRaises(pt.Unavailable,self.lookup,'m1',lambda _:None);self.assertFalse(any('kept_turns' in v for v in sql))
    def test_final_check_lost_or_changed_never_releases(self):
        for last in (None,self.bases['m1']|dict(reply='r2')):
            seq=iter([self.bases['m1'],last]);self.assertRaises(pt.Unavailable,self.lookup,'m1',lambda _:next(seq))
    def test_edited_native_text_or_wrong_profile_denied(self):
        for k in ('question_sha256','answer_sha256'):self.assertRaises(pt.Unavailable,self.lookup,'m1',lambda _:self.bases['m1']|{k:'a'*64})
        self.reg['digest']='d'*64;self.assertRaises(pt.Unavailable,self.lookup)
    def test_corrupt_blob_and_missing_local_confirmation_denied(self):
        self.db.execute('PRAGMA query_only=OFF');self.db.execute("UPDATE kept_turns SET body=X'00' WHERE origin='m1'");self.db.execute("DELETE FROM claims WHERE id='m2'");self.db.commit();self.db.execute('PRAGMA query_only=ON');self.assertRaises(pt.Unavailable,self.lookup);self.assertRaises(pt.Unavailable,self.lookup,'m2')
if __name__=='__main__':unittest.main()
