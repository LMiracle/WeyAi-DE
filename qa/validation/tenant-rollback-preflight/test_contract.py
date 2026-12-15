from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory
from hashlib import sha256
import json,sqlite3,sys,unittest,uuid
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/lifecycle'));import rollback_preflight as pre
W=ROOT/'de-client/group/followup-work.mjs';binding='3'*64
DDL="""CREATE TABLE followups(
    recordId TEXT PRIMARY KEY,ticket TEXT NOT NULL UNIQUE,attempt TEXT NOT NULL UNIQUE,binding TEXT NOT NULL,messageId TEXT NOT NULL,due TEXT NOT NULL,action TEXT NOT NULL CHECK(action='sales.followup.register'),status TEXT NOT NULL CHECK(status='needs_review'))"""
def row(n):return (str(uuid.uuid4()),str(uuid.uuid4()),str(uuid.uuid4()),binding,'m-'+str(n),'2027-01-05','sales.followup.register','needs_review')
class Gate(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.p=Path(tmp.name);self.old=[row(1)];self.new=self.old+[row(2)]
    def image(self,rows,more=None,ddl=DDL):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute(ddl);db.executemany('INSERT INTO followups VALUES(?,?,?,?,?,?,?,?)',rows)
            if more:db.executescript(more)
            db.commit();return db.serialize()
    def check(self,a,b,**kw):
        w=W.read_bytes();manifest=dict(format='de-followup-preflight/1',binding=binding,reader_sha256=sha256(w).hexdigest(),before_sha256=sha256(a).hexdigest(),current_sha256=sha256(b).hexdigest())|kw
        return pre.compare(manifest,a,b,w)
    def denied(self,code,*args,**kw):
        with self.assertRaises(pre.Refused) as e:self.check(*args,**kw)
        self.assertEqual(e.exception.code,code)
    def test_current_additions_retained_not_a_restore_authorization(self):
        a,b=self.image(self.old),self.image(self.new);r=self.check(a,b);self.assertEqual((r['snapshot_rows'],r['current_rows'],r['current_only'],r['comparison']),(1,2,1,'retain_current'));self.assertFalse(r['activation_allowed']);self.assertFalse(r['restore_allowed']);self.assertNotIn(self.old[0][0],json.dumps(r))
    def test_identical_data_order_independent(self):
        r=self.check(self.image(self.new),self.image(self.new[::-1]));self.assertEqual(r['comparison'],'equivalent');self.assertEqual(r['current_only'],0)
    def test_missing_or_modified_historical_row_refused(self):
        a=self.image(self.old);self.denied('HISTORICAL_ROWS_MISSING',a,self.image([]));r=list(self.old[0]);r[5]='2027-01-06';self.denied('HISTORICAL_ROWS_CHANGED',a,self.image([r]))
    def test_wrong_binding_refused_even_if_only_one_row_foreign(self):
        r=list(self.new[-1]);r[3]='7'*64;self.denied('ROW_SCOPE',self.image(self.old),self.image(self.old+[r]))
    def test_mixed_ledger_or_schema_changes_refused(self):
        a=self.image(self.old)
        for sql in ('CREATE TABLE history_effect(ticket TEXT)','CREATE TABLE authority(gen INTEGER)','CREATE VIEW old_rows AS SELECT * FROM followups','CREATE TRIGGER replay AFTER INSERT ON followups BEGIN SELECT 1; END;','CREATE INDEX extra ON followups(due)'):
            with self.subTest(sql=sql):self.denied('DATA_SCHEMA',a,self.image(self.new,sql))
        self.denied('DATA_SCHEMA',a,self.image(self.old,ddl=DDL.replace('attempt TEXT NOT NULL UNIQUE','attempt TEXT NOT NULL')))
    def test_reader_or_image_drift_refused(self):
        a=self.image(self.old);self.denied('IMAGE_PIN',a,a,current_sha256='a'*64);self.denied('READER_PIN',a,a,reader_sha256='4'*64)
    def test_non_business_inputs_not_parsed_or_reported(self):
        a=self.image(self.old);self.denied('MANIFEST',a,a,extra='registry');self.denied('SQLITE_IMAGE',a,b'NOT A DATABASE');self.denied('MANIFEST',a,a,binding='')
    def test_invalid_row_types_and_days_refused(self):
        a=self.image(self.old)
        for i,val in ((0,None),(4,b'opaque'),(5,'2027-02-30')):
            x=list(self.old[0]);x[i]=val;self.denied('ROW_FORMAT',a,self.image([x]))
if __name__=='__main__':unittest.main()
