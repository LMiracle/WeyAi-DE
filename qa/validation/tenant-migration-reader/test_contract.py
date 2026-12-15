from contextlib import closing
from hashlib import sha256
from pathlib import Path
import json,sqlite3,sys,unittest,uuid
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/lifecycle'));import rollback_preflight as pre,migration_readback as gate
R=(ROOT/'de-client/group/followup-work.mjs').read_bytes();H=lambda b:sha256(b).hexdigest();binding='2'*64
class Contract(unittest.TestCase):
    def setUp(self):
        self.calls=[];self.rows=[(str(uuid.uuid4()),str(uuid.uuid4()),str(uuid.uuid4()),binding,'m-'+str(i),'2027-01-04','sales.followup.register','needs_review') for i in (1,2)];self.a=self.image(self.rows[:1]);self.b=self.image(self.rows)
    def image(self,rows,sql=None):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute(pre.DDL);db.executemany('INSERT INTO followups VALUES(?,?,?,?,?,?,?,?)',rows);db.commit()
            if sql:db.executescript(sql)
            return db.serialize()
    def witness(self,a,b,r):
        self.calls.append((H(a),H(b),H(r)));return dict(format='de-lookup-pair/1',before_sha256=H(a),current_sha256=H(b),reader_sha256=H(r),before_matched=1,current_matched=2,before_absent=1)
    def check(self,b=None,run=None,**overrides):
        b=self.b if b is None else b;m=dict(format='de-followup-preflight/1',binding=binding,before_sha256=H(self.a),current_sha256=H(b),reader_sha256=H(R))|overrides;return gate.assess(m,self.a,b,R,run or self.witness)
    def test_compatible_requires_actual_reader(self):
        r=self.check();self.assertEqual(self.calls,[(H(self.a),H(self.b),H(R))]);self.assertEqual((r['status'],r['before_matched'],r['current_matched'],r['before_absent']),('v1_readable',1,2,1));self.assertFalse(r['restore_allowed'] or r['activation_allowed'])
    def test_compatible_projection_with_future_version_denied(self):
        r=self.check(self.image(self.rows,'PRAGMA user_version=2'));self.assertEqual((r['error'],self.calls),('DATA_SCHEMA',[]));self.assertFalse(r['compatible']);self.assertNotIn('recordId',json.dumps(r))
    def test_column_rename_does_not_fall_back(self):
        r=self.check(self.image(self.rows,'ALTER TABLE followups RENAME COLUMN due TO due_on'));self.assertEqual((r['error'],self.calls),('DATA_SCHEMA',[]));self.assertFalse(r['restore_allowed'] or r['activation_allowed'])
    def test_wrong_receipt_or_missing_rows_never_promoted(self):
        for delta in [dict(current_matched=1),dict(before_sha256='f'*64),dict(before_matched=True),dict(before_absent=-1),dict(extra='bad')]:
            with self.subTest(delta=delta):self.assertEqual(self.check(run=lambda a,b,r:self.witness(a,b,r)|delta)['error'],'READER_UNCONFIRMED')
    def test_failure_does_not_disclose_or_retry(self):
        def failed(*args):self.calls.append(1);raise RuntimeError('private-record-content')
        r=self.check(run=failed);self.assertEqual((r['error'],self.calls),('READER_UNCONFIRMED',[1]));self.assertNotIn('private-record',json.dumps(r))
    def test_bounded_readback_refuses_before_launch(self):
        rows=self.rows+[(str(uuid.uuid4()),str(uuid.uuid4()),str(uuid.uuid4()),*self.rows[0][3:]) for _ in range(64)];r=self.check(self.image(rows));self.assertEqual((r['error'],self.calls),('READBACK_LIMIT',[]))
    def test_reader_not_launched_on_pin_or_binding_mismatch(self):
        for overrides,code in [(dict(current_sha256='a'*64),'IMAGE_PIN'),(dict(binding='7'*64),'ROW_SCOPE')]:self.assertEqual(self.check(**overrides)['error'],code)
        self.assertEqual(self.calls,[])
if __name__=='__main__':unittest.main()
