import copy,sys,unittest
from hashlib import sha256
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'));import retained_scope as s
H=lambda x:sha256(x.encode()).hexdigest()
class Seal(unittest.TestCase):
    def setUp(self):
        self.items=[dict(session='de-'+H(str(i))[:24],message='m'+str(i),log=H('log'+str(i)),file=H('f'+str(i)),bytes=10,row='r'+str(i)) for i in (1,2)];self.r=dict(format='de-local-observer/2',decision='d',target=dict(tenant='A',workspace='W',employee='E',host='H',instance='I'),profile=H('p'),memory=H('m'),generation=1,baseline=self.items[0]);self.src=dict(decision='d',target=self.r['target'],items=self.items);self.info=dict(profile=self.r['profile'],memory=self.r['memory'],items=copy.deepcopy(self.items),business_ids=['r1','r2'],business_rows_sha256=[H('row1'),H('row2')]);self.control=H('actual signed generation')
    def get(self):return s.seal(self.r,self.src,self.info,self.control)
    def test_exact_proof_no_raw_content_or_rights(self):
        out=self.get();self.assertEqual(set(out),{'format','registration_sha256','scope_sha256','count','activation_allowed'});self.assertEqual(out['count'],2);self.assertFalse(out['activation_allowed']);self.assertEqual(len(out['scope_sha256']),64)
    def test_second_item_or_revocation_revision_changes_seal(self):
        old=self.get();self.control=H('other');self.assertNotEqual(self.get(),old);old=self.get();self.items[1]['file']=H('changed');self.info['items']=copy.deepcopy(self.items);self.assertNotEqual(self.get(),old)
    def test_mismatched_payload_refused(self):
        self.info['items'][1]['row']='other';self.assertRaises(ValueError,self.get)
    def test_reordered_or_duplicate_records_refused(self):
        self.info['business_ids'].reverse();self.assertRaises(ValueError,self.get);self.items[1]=self.items[0];self.info['items']=self.items;self.info['business_ids']=['r1','r1'];self.assertRaises(ValueError,self.get)
    def test_wrong_instance_or_seed_memory_refused(self):
        self.src['target']=self.r['target']|dict(instance='other');self.assertRaises(ValueError,self.get);self.src['target']=self.r['target'];self.info['memory']=H('other');self.assertRaises(ValueError,self.get)
    def test_missing_control_proof_or_legacy_registration(self):
        self.control=None;self.assertRaises(ValueError,self.get);self.control=H('ok');self.r['format']='de-local-observer/1';self.assertRaises(ValueError,self.get)
if __name__=='__main__':unittest.main()
