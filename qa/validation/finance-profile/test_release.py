"""Contract for a data-only financial group profile; Linux private temp dir, no services."""
import hashlib,json,os,sqlite3,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
ROOT=Path(__file__).resolve().parents[3];sys.path[:0]=[str(ROOT/'de-server/release'),str(ROOT/'de-client/distribution')]
from ledger import Ledger,Principal,Refused,canon,key

class ReleaseCases(unittest.TestCase):
    def setUp(self):
        import finance_profile as product
        self.m=product;self.tmp=self.enterContext(tempfile.TemporaryDirectory());self.home=Path(self.tmp);self.slot=self.home/'finance';self.db=self.home/'control.db'
        self.target=dict(tenant='A',employee='A-finance',host='A-test-linux',instance='g02-A-finance',im='fixture-im-finance');self.binding='ssh-ed25519:'+('1'*64);self.group='g-fixture';self.secret=Ed25519PrivateKey.generate();self.pub=self.secret.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw);self.sign=Mock(wraps=self.secret.sign)
        self.reader=Principal('A','viewer','viewer');self.publisher=Principal('A','publish','publisher');self.deployer=Principal('A','deploy','deployer');self.r=product.FinanceProfile(self.db,self.target,self.binding,self.group,self.pub,self.slot);self.seen=self.r.digest
    def approve(self): self.r.approve(self.publisher,self.seen)
    def deploy(self):return self.r.deploy(self.deployer,self.seen,self.sign)
    def test_approved_signed_bytes_are_readable_and_replay_only_inspects(self):
        self.approve();self.assertFalse(self.slot.exists());facts=self.deploy();self.assertEqual(self.sign.call_count,1)
        self.assertEqual(set(p.name for p in self.slot.iterdir()),{'seat.json','cooperation.json','release.json','release.sig'})
        raw=(self.slot/'release.json').read_bytes();self.secret.public_key().verify((self.slot/'release.sig').read_bytes(),raw);b=json.loads(raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),self.seen);self.assertEqual(b['target'],self.target);self.assertEqual(facts['review'],self.seen)
        for n in ('seat.json','cooperation.json'):
            data=(self.slot/n).read_bytes();self.assertEqual(facts['files'][n],hashlib.sha256(data).hexdigest());self.assertEqual(b['files'][n],json.loads(data))
        c=json.loads((self.slot/'seat.json').read_bytes());self.assertIsNone(c['dm']);self.assertEqual((c['employee'],c['instance'],c['group']),('A-finance','g02-A-finance','g-fixture'));self.assertNotIn('grants.json',facts['files'])
        before={p.name:(p.stat().st_ino,p.stat().st_mtime_ns) for p in self.slot.iterdir()};cold=self.m.FinanceProfile(self.db,self.target,self.binding,self.group,self.pub,self.slot);self.assertEqual(cold.deploy(self.deployer,self.seen,self.sign),facts);self.assertEqual(before,{p.name:(p.stat().st_ino,p.stat().st_mtime_ns) for p in self.slot.iterdir()});self.sign.assert_called_once();self.assertEqual(Ledger(self.db).view(self.reader,'A-finance')['deployment'],'finance_profile_installed')
    def test_denials_before_sign_or_slot(self):
        for person,seen,code in [(self.deployer,self.seen,'NOT_APPROVED'),(self.publisher,self.seen,'FORBIDDEN'),(Principal('B','deploy','deployer'),self.seen,'NOT_FOUND'),(self.deployer,'0'*64,'STALE')]:
            with self.subTest(code=code),self.assertRaisesRegex(Refused,'^'+code+'$'):self.r.deploy(person,seen,self.sign)
        self.approve()
        with self.assertRaisesRegex(Refused,'SEPARATE_ROLES'):self.r.deploy(Principal('A','publish','deployer'),self.seen,self.sign)
        self.sign.assert_not_called();self.assertFalse(self.slot.exists());self.assertIsNone(self.r.db.view(self.reader,'A-finance')['deployment'])
    def test_wrong_signer_cannot_install_and_recovery_does_not_resign(self):
        self.approve()
        with self.assertRaisesRegex(Refused,'PROFILE_SIGNATURE'):self.r.deploy(self.deployer,self.seen,Ed25519PrivateKey.generate().sign)
        self.assertFalse(self.slot.exists());self.assertEqual(self.r.db.view(self.reader,'A-finance')['deployment'],'pending_reconcile')
        with self.assertRaisesRegex(Refused,'PROFILE_MISSING'):self.deploy()
        self.sign.assert_not_called()
    def test_target_and_room_mismatch_refused_by_receiver(self):
        self.approve();self.deploy();raw=(self.slot/'release.json').read_bytes();sig=(self.slot/'release.sig').read_bytes();other=self.home/'other'
        for field,bad in [('employee','A-sales'),('tenant','B'),('instance','other'),('im','other-im'),('host','other-host')]:
            with self.subTest(field=field),self.assertRaisesRegex(Refused,'PROFILE_BINDING'):self.m.receive(other,raw,sig,self.pub,self.target|{field:bad},self.binding,self.group,self.seen)
        with self.assertRaisesRegex(Refused,'PROFILE_BINDING'):self.m.receive(other,raw,sig,self.pub,self.target,self.binding,'other-group',self.seen)
        self.assertFalse(other.exists())
    def test_seat_receives_installed_files_not_a_reencoded_fixture(self):
        import importlib.util
        seats_dir=ROOT/'qa/validation/g01';sys.path.insert(0,str(seats_dir));import g_seats
        self.approve();facts=self.deploy();seat=json.loads((self.slot/'seat.json').read_bytes());cfg=self.home/'cfg';cfg.mkdir();mounts={};hashes={}
        g_seats._mount_finance_profile(cfg,seat,(self.slot,facts),mounts,hashes)
        for n,h in facts['files'].items():
            self.assertEqual(mounts[self.slot/n],'/cfg/'+n);self.assertEqual(hashes['/cfg/'+n],h)
        with self.assertRaisesRegex(Exception,'G02_PROFILE_BINDING'):g_seats._mount_finance_profile(cfg,seat|{'group':'somewhere-else'},(self.slot,facts),{}, {})

    def test_tampered_installed_content_not_repaired(self):
        self.approve();self.deploy();leaf=self.slot/'cooperation.json';leaf.chmod(0o644);leaf.write_bytes(b'{}');leaf.chmod(0o444)
        with self.assertRaisesRegex(Refused,'PROFILE_READBACK'):self.deploy()
        self.assertEqual(leaf.read_bytes(),b'{}');self.sign.assert_called_once()
if __name__=='__main__':unittest.main()
