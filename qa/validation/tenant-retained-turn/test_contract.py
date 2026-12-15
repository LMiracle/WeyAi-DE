from pathlib import Path
import hashlib,json,re,sqlite3,sys,unittest
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-client/service'));import retained_turn as rt
H=lambda x:hashlib.sha256(x.encode()).hexdigest()
class Turn(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.home=Path(tmp.name);self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close);self.db.executescript('CREATE TABLE anchor(k INTEGER PRIMARY KEY,id TEXT,seq INTEGER);CREATE TABLE scope(k INTEGER PRIMARY KEY,binding TEXT);CREATE TABLE claims(id TEXT PRIMARY KEY);INSERT INTO claims VALUES("orig")');self.bind=json.dumps([{'tenant':'A','workspace':'A','employee':'E','host':'host','instance':'I'},'device','room','owner'],sort_keys=True,separators=(',',':'));self.db.execute('INSERT INTO scope VALUES(1,?)',(self.bind,));self.db.commit();rt.setup(self.db);self.sid='de-'+H('["A","E","room"]')[:24];self.proof=dict(session=self.sid,message_id='sdk-msg',finish='completed',sdk_exit=0,model_requests=1);self.header={'type':'session','version':4,'id':self.sid,'cwd':self.home.as_posix(),'isSeeded':False,'delegationDepth':0};self.rows=[self.header,{'type':'turn/start','data':{'turn':1}},{'type':'user/message','data':{'source':{'kind':'user'},'id':'sdk-msg','role':'user','content':[{'type':'text','text':'ask'}]}},{'type':'assistant/message','data':{'turn':1,'message':{'role':'assistant','content':[{'type':'text','text':'answer'}]}}},{'type':'turn/end','data':{'turn':1,'reason':{'kind':'completed'}}}];self.pin='c'*64
    def capture(self):
        slug=re.sub(r'[/\\:]+','-',self.home.as_posix()).lstrip('-');folder=self.home/'dsh'/'sessions'/('--'+slug+'--')/self.sid;folder.mkdir(parents=True,exist_ok=True);(folder/'session.lock').touch();(folder/'session.v4.jsonl').write_bytes(b''.join((json.dumps(e)+'\n').encode() for e in self.rows));(self.home/'sdk-profile.json').write_text('must not be copied');return rt.capture(self.home,self.bind,self.proof,'ask','answer',('test-sensitive-value',))
    def save(self):
        raw=self.capture()
        with self.db:rt.confirm(self.db,self.bind,self.pin,'orig','reply',2,raw)
        return raw
    def test_completed_reply_roundtrip_excludes_siblings(self):
        raw=self.save();r=rt.latest(self.db,self.bind,self.pin);self.assertEqual((r['origin'],r['reply'],r['bytes']),("orig","reply",len(raw)));self.assertNotIn('ask',json.dumps(r));self.assertNotIn(b'must not be copied',raw);self.assertEqual(r['sha256'],__import__('hashlib').sha256(raw).hexdigest())
    def test_wrong_scope_profile_or_origin_denied(self):
        self.save();self.assertRaises(rt.Refused,rt.latest,self.db,self.bind+' ',self.pin);self.assertRaises(rt.Refused,rt.latest,self.db,self.bind,'f'*64);self.assertRaises(rt.Refused,rt.confirm,self.db,self.bind,self.pin,'no-claim','another',3,b'x')
    def test_bad_finish_or_foreign_session_denied(self):
        self.proof['finish']='unknown';self.assertRaises(rt.Refused,self.capture);self.proof['finish']='completed';self.proof['session']='de-'+'f'*24;self.assertRaises(rt.Refused,self.capture)
    def test_unsettled_or_wrong_reply_refused(self):
        self.rows.pop();self.assertRaises(rt.Refused,self.capture);self.rows.append({'type':'turn/end','data':{'turn':1,'reason':{'kind':'completed'}}});self.rows[-2]['data']['message']['content'][0]['text']='wrong';self.assertRaises(rt.Refused,self.capture)
    def test_private_material_or_unknown_event_never_archived(self):
        self.rows.insert(2,{'type':'new/plugin','data':{}});self.assertRaises(rt.Refused,self.capture);self.rows[2]={'type':'session/title','data':{'title':'test-sensitive-value'}};self.assertRaises(rt.Refused,self.capture)
    def test_rollback_and_duplicate_cannot_replace_original(self):
        raw=self.save();self.assertRaises(rt.Refused,rt.confirm,self.db,self.bind,self.pin,'orig','other',4,raw);self.db.execute("CREATE TRIGGER fail_anchor BEFORE INSERT ON anchor BEGIN SELECT RAISE(ABORT,'fault'); END");self.db.execute("INSERT INTO claims VALUES('next')");self.db.commit()
        with self.assertRaises(sqlite3.Error),self.db:rt.confirm(self.db,self.bind,self.pin,'next','reply2',5,raw)
        self.assertEqual(self.db.execute('SELECT count(*) FROM kept_turns').fetchone(),(1,));self.assertEqual(rt.latest(self.db,self.bind,self.pin)['reply'],'reply')
    def test_full_store_keeps_confirmed_anchor_not_false_history(self):
        raw=self.save();self.db.execute("INSERT INTO claims VALUES('next')");self.db.commit();from unittest.mock import patch
        with patch.object(rt,'MAX_COUNT',1),self.db:result=rt.confirm(self.db,self.bind,self.pin,'next','later',4,raw)
        self.assertEqual(result,'RETENTION_LIMIT');self.assertIsNone(rt.latest(self.db,self.bind,self.pin));self.assertEqual(self.db.execute('SELECT count(*) FROM kept_turns').fetchone(),(1,));self.assertEqual(self.db.execute('SELECT id FROM anchor').fetchone(),('later',))
    def test_unknown_session_sibling_fails_without_copy(self):
        self.capture();next(self.home.rglob('session.lock')).with_name('session.v5.jsonl').write_text('future');self.assertRaises(rt.Refused,self.capture)
    def test_changed_bytes_rejected_on_cold_read(self):
        self.save();self.db.execute("UPDATE kept_turns SET body=X'00'");self.assertRaises(rt.Refused,rt.latest,self.db,self.bind,self.pin)
if __name__=='__main__':unittest.main()
