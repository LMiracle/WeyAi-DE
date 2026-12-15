from pathlib import Path
from contextlib import closing
from hashlib import sha256
from tempfile import TemporaryDirectory
from unittest.mock import patch
import io,json,os,sqlite3,sys,unittest,uuid,zipfile
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/lifecycle'));import rollback_preflight as pre,followup_snapshot as cap
D=lambda b:sha256(b).hexdigest()
class Capture(unittest.TestCase):
    def setUp(self):
        self.t=TemporaryDirectory();self.addCleanup(self.t.cleanup);self.root=Path(self.t.name);self.src=self.root/'work';self.src.mkdir();self.out=self.root/'output';self.out.mkdir();self.file=self.src/'business.sqlite';self.b='a'*64;self.id=str(uuid.uuid4());self.row=(str(uuid.uuid4()),str(uuid.uuid4()),str(uuid.uuid4()),self.b,'m-one','2027-01-05','sales.followup.register','needs_review');
        with closing(sqlite3.connect(self.file)) as db:db.execute(pre.DDL);db.execute('INSERT INTO followups VALUES(?,?,?,?,?,?,?,?)',self.row);db.commit()
        st=self.file.stat();self.req=dict(format='de-followup-capture/1',capture_id=self.id,binding=self.b,source_dev=st.st_dev,source_ino=st.st_ino,reader_sha256=pre.READER_SHA)
    def call(self):return cap.collect(self.src,self.out,self.req)
    def reject(self,code):
        with self.assertRaises(pre.Refused) as cm:self.call()
        self.assertEqual(cm.exception.code,code)
    def test_data_only_manifest_matches_image(self):
        r=self.call();p=self.out/(self.id+'.zip');self.assertEqual(r['archive_sha256'],D(p.read_bytes()));
        with zipfile.ZipFile(p) as z:
            self.assertEqual(sorted(z.namelist()),['business.sqlite','source.json']);img=z.read('business.sqlite');m=json.loads(z.read('source.json'));self.assertEqual(pre.records(img,self.b),{self.row[0]:self.row});self.assertEqual(m['image_sha256'],D(img));self.assertEqual(m['source']['inode'],self.file.stat().st_ino);self.assertFalse(m['restore_allowed']);self.assertFalse(m['activation_allowed']);self.assertEqual(m['rows'],1);self.assertEqual(m['capture_id'],self.id)
    def test_never_replace_previous_capture(self):
        p=self.out/(self.id+'.zip');p.write_bytes(b'preserve');self.reject('CAPTURE_EXISTS');self.assertEqual(p.read_bytes(),b'preserve');self.assertEqual(list(self.out.iterdir()),[p])
    def test_reject_drifted_source_and_wrong_binding(self):
        self.req['source_ino']+=1;self.reject('SOURCE_IDENTITY');self.req['source_ino']-=1;self.req['binding']='b'*64;self.reject('ROW_SCOPE');self.assertEqual(list(self.out.iterdir()),[])
    def test_reject_unregistered_file_or_mixed_schema(self):
        extra=self.src/'anchor.sqlite';extra.touch();self.reject('SOURCE_SET');extra.unlink()
        with closing(sqlite3.connect(self.file)) as db:db.execute('CREATE TABLE history_effect(ticket TEXT PRIMARY KEY)');db.commit()
        self.reject('DATA_SCHEMA');self.assertEqual(list(self.out.iterdir()),[])
    def test_reject_changed_contract_and_unknown_request(self):
        self.req['reader_sha256']='c'*64;self.reject('READER_PIN');self.req['reader_sha256']=pre.READER_SHA;self.req['include']=['anchor.sqlite'];self.reject('CAPTURE_REQUEST')
    def test_no_duplicate_or_partial_publication_on_failure(self):
        with patch.object(cap.os,'link',side_effect=OSError('injected failure')),self.assertRaises(OSError):self.call()
        self.assertEqual(list(self.out.iterdir()),[])
    def test_removed_rows_and_free_page_residue_not_exported(self):
        marker='residue_marker_794517';r=list(self.row);r[:3]=[str(uuid.uuid4()) for _ in range(3)];r[4]=marker
        with closing(sqlite3.connect(self.file)) as db:db.execute('PRAGMA secure_delete=OFF');db.execute('INSERT INTO followups VALUES(?,?,?,?,?,?,?,?)',r);db.commit();db.execute('DELETE FROM followups WHERE recordId=?',(r[0],));db.commit()
        self.call();
        with zipfile.ZipFile(self.out/(self.id+'.zip')) as z:self.assertNotIn(marker.encode(),z.read('business.sqlite'));self.assertEqual(len(pre.records(z.read('business.sqlite'),self.b)),1)
if __name__=='__main__':unittest.main()
