from pathlib import Path
from contextlib import closing
from datetime import datetime,timezone,timedelta
from hashlib import sha256
from tempfile import TemporaryDirectory
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import io,json,sqlite3,sys,unittest,uuid,zipfile
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/lifecycle'));import rollback_preflight as pre,followup_snapshot as cap,followup_snapshot_intake as rx
H=lambda b:sha256(b).hexdigest();W=ROOT/'de-client/group/followup-work.mjs'
class Pair(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.home=Path(tmp.name);self.inbox=self.home/'incoming';self.out=self.home/'dest';self.work=self.home/'work'
        for p in (self.inbox,self.out,self.work):p.mkdir()
        self.src=self.work/'business.sqlite';self.binding='a'*64;self.ids=[];self.pins=[]
        for i in (1,2):
            row=(str(uuid.uuid4()),str(uuid.uuid4()),str(uuid.uuid4()),self.binding,'m-'+str(i),'2027-01-05','sales.followup.register','needs_review');self.ids.append(row[0]);
            with closing(sqlite3.connect(self.src)) as d:
                if i==1:d.execute(pre.DDL)
                d.execute('INSERT INTO followups VALUES(?,?,?,?,?,?,?,?)',row);d.commit()
            st=self.src.stat()
            with patch.object(cap,'datetime') as clock:
                clock.now.side_effect=[datetime(2026,1,i,0,0,n,tzinfo=timezone.utc) for n in (0,1)]
                r=cap.collect(self.work,self.inbox,dict(format='de-followup-capture/1',capture_id=str(uuid.uuid4()),binding=self.binding,source_dev=st.st_dev,source_ino=st.st_ino,reader_sha256=pre.READER_SHA))
            self.pins.append({k:r[k] for k in ('capture_id','archive_sha256','manifest_sha256','image_sha256')})
        self.reg=dict(format='de-followup-intake/1',handoff_id=str(uuid.uuid4()),binding=self.binding,source_dev=st.st_dev,source_ino=st.st_ino,reader_sha256=pre.READER_SHA,before=self.pins[0],current=self.pins[1]);self.dest=self.out/self.reg['handoff_id']
    def path(self,role):return self.inbox/(self.reg[role]['capture_id']+'.zip')
    def go(self):return rx.receive(self.reg,self.inbox,self.out,W.read_bytes())
    def denied(self,code):
        with self.assertRaises(pre.Refused) as cm:self.go()
        self.assertEqual(cm.exception.code,code);self.assertEqual(list(self.out.iterdir()),[])
    def rewrite(self,change):
        path=self.path('current');pin=self.reg['current']
        with zipfile.ZipFile(path) as z:manifest=json.loads(z.read('source.json'));img=z.read('business.sqlite')
        manifest,entries=change(manifest,img);raw=json.dumps(manifest,separators=(',',':'),sort_keys=True).encode();
        with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_STORED) as z:
            for n,b in entries:z.writestr(n,b)
            z.writestr('source.json',raw)
        pin['archive_sha256']=H(path.read_bytes());pin['manifest_sha256']=H(raw)
    def test_positive_handoff_exact_three_files(self):
        r=self.go();self.assertEqual(r['preflight']['comparison'],'retain_current');self.assertEqual(r['preflight']['current_only'],1);self.assertFalse(r['restore_allowed']);self.assertFalse(r['activation_allowed']);self.assertEqual(set(p.name for p in self.dest.iterdir()),set(pre.NAMES));self.assertEqual(set(pre.records((self.dest/'current.sqlite').read_bytes(),self.binding)),set(self.ids));self.assertEqual(H((self.dest/'followup-work.mjs').read_bytes()),pre.READER_SHA)
    def test_swapped_bytes_fail_before_zip_parse(self):
        self.path('before').write_bytes(self.path('current').read_bytes());self.denied('ARCHIVE_PIN')
    def test_truncation_leaves_no_partial_output(self):
        p=self.path('current');p.write_bytes(p.read_bytes()[:-32]);self.denied('ARCHIVE_PIN')
    def test_claimed_identity_and_authority_do_not_override_registration(self):
        def change(m,img):m['binding']='c'*64;return m,[('business.sqlite',img)]
        self.rewrite(change);self.denied('MANIFEST_SCOPE')
    def test_registered_source_or_capture_id_must_match(self):
        self.reg['source_ino']+=1;self.denied('MANIFEST_SCOPE');self.reg['source_ino']-=1
        def change(m,img):m['capture_id']=str(uuid.uuid4());return m,[('business.sqlite',img)]
        self.rewrite(change);self.denied('MANIFEST_SCOPE')
    def test_internal_image_and_manifest_pins_are_independent(self):
        p=self.reg['current'];h=p['manifest_sha256'];p['manifest_sha256']='1'*64;self.denied('MANIFEST_PIN');p['manifest_sha256']=h;p['image_sha256']='2'*64;self.denied('IMAGE_PIN')
    def test_auxiliary_member_and_permission_claim_are_rejected(self):
        self.rewrite(lambda m,img:(m,[('business.sqlite',img),('anchor.sqlite',b'not business data') ]));self.denied('ARCHIVE_LAYOUT');self.rewrite(lambda m,img:(m|{'restore_allowed':True},[('business.sqlite',img)]));self.denied('MANIFEST_FIELDS')
    def test_before_and_current_are_not_interchangeable(self):
        self.reg['before'],self.reg['current']=self.reg['current'],self.reg['before'];self.denied('CAPTURE_ORDER');self.reg['before']=self.reg['current'];self.denied('REGISTRATION')
    def test_false_row_count_is_not_a_valid_handoff(self):
        self.rewrite(lambda m,img:(m|{'rows':999},[('business.sqlite',img)]));self.denied('ROW_COUNT')
    def test_truncated_even_if_container_hash_updated(self):
        p=self.path('current');raw=p.read_bytes()[:-32];p.write_bytes(raw);self.reg['current']['archive_sha256']=H(raw);self.denied('ARCHIVE_LAYOUT')
    def test_reader_drift(self):
        with self.assertRaises(pre.Refused) as cm:rx.receive(self.reg,self.inbox,self.out,b'other reader')
        self.assertEqual(cm.exception.code,'READER_PIN');self.assertFalse(self.dest.exists())
    def test_existing_even_empty_directory_is_never_replaced(self):
        self.dest.mkdir();before=self.dest.stat();
        with self.assertRaises(pre.Refused) as cm:self.go()
        self.assertEqual(cm.exception.code,'HANDOFF_EXISTS');self.assertEqual(self.dest.stat().st_ino,before.st_ino);self.assertEqual(list(self.dest.iterdir()),[])
    def test_concurrent_publication_has_one_winner(self):
        def once(_):
            try:self.go();return 'ok'
            except pre.Refused as e:return e.code
        with ThreadPoolExecutor(2) as ex:self.assertCountEqual(ex.map(once,range(2)),['ok','HANDOFF_EXISTS'])
        self.assertEqual(list(self.out.iterdir()),[self.dest]);self.assertEqual(set(p.name for p in self.dest.iterdir()),set(pre.NAMES))
    def test_failed_publish_never_exposes_partial_pair(self):
        with patch.object(rx,'publish',side_effect=OSError('injected refusal')),self.assertRaises(OSError):self.go()
        self.assertEqual(list(self.out.iterdir()),[])
if __name__=='__main__':unittest.main()
