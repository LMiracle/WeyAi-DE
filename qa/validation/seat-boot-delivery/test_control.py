"""Controller invariants on a throwaway private tmpfs. No remote seat or running systemd."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'de-server/release'))
from ledger import Principal, Refused, canon
from seat_boot_delivery import BootDelivery, PAYLOAD, ENABLE, BASE_UNITS, read_bundle


class Delivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.geteuid() != 0 or os.stat('/tmp').st_dev == os.stat('/').st_dev:
            raise RuntimeError('use an isolated tmpfs for /tmp')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        home = Path(tmp.name); self.root = home/'guest'; self.root.mkdir()
        zip_path = self.zip = home/'bundle.zip'; self.db = home/'gate.sqlite'
        self.src = ROOT/'de-client/transport/seat-boot'
        with zipfile.ZipFile(zip_path,'w') as z:
            for name in PAYLOAD:
                z.writestr(name, (self.src/name).read_bytes())
        self.target = dict(tenant='A', employee='A-sales', host='A-test-linux', instance='s1', im='A-im'); self.binding='ssh-ed25519:'+'b'*64
        self.mid='abcdef1234567890abcdef1234567890'
        base = canon(dict(format='de-release/1',target=self.target,binding=self.binding)).encode()
        self.base=hashlib.sha256(base).hexdigest()
        self.put('etc/machine-id',self.mid+'\n')
        self.put('etc/weyai-de/approval.json',canon(dict(release=self.base,target=self.target,binding=self.binding)),0o600)
        self.put('var/lib/weyai-de-host/current/release.json',base)
        self.put('etc/hostname','A-test-linux\n'); self.put('etc/os-release','ID=ubuntu\nVERSION_ID="24.04"\n'); (self.root/'etc/systemd/system').mkdir(parents=True)
        for path in BASE_UNITS:
            unit = Path(path).name; source=ROOT/('de-client/service' if 'worker' in unit else 'de-client/transport/im-link')/unit
            self.put(path, source.read_bytes())
        self.ctl=BootDelivery(self.db,self.root,self.zip,self.target,self.binding,self.mid,self.base)
        self.pub=Principal('A','reviewer','publisher'); self.ops=Principal('A','operator','deployer')
        self.digest=self.call(self.pub,'review',None)['digest']

    def put(self,name,data,mode=0o644):
        p=self.root/name.lstrip('/');p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data.encode() if isinstance(data,str) else data);p.chmod(mode)

    def call(self,p,op,d): return self.ctl.action(p,'A-sales',op,d)

    def test_approval_scope_and_idempotent_install(self):
        for p,op,d,tag in [(self.ops,'deploy',self.digest,'NOT_APPROVED'),(self.ops,'approve',self.digest,'FORBIDDEN'),(Principal('B','reader','viewer'),'review',None,'NOT_FOUND'),(self.pub,'approve','e'*64,'STALE')]:
            with self.assertRaisesRegex(Refused,tag): self.call(p,op,d)
        self.call(self.pub,'approve',self.digest); state=self.call(self.ops,'deploy',self.digest)
        self.assertEqual(state['deployment'],'boot_files_verified')
        files=[self.root/v[0].lstrip('/') for v in PAYLOAD.values()]+[self.root/n.lstrip('/') for n in ENABLE]
        stamp=lambda: [(p.lstat().st_ino,p.lstat().st_mtime_ns) for p in files]
        old=stamp(); state2=self.call(self.ops,'deploy',self.digest); self.assertEqual(stamp(),old); self.assertEqual(state2['last_receipt'], state['last_receipt'])
        files[0].write_bytes(b'drift');
        with self.assertRaises(Refused): self.call(self.ops,'deploy',self.digest)
        self.assertEqual(files[0].read_bytes(),b'drift')

    def test_wrong_machine_no_output(self):
        self.call(self.pub,'approve',self.digest);self.put('etc/machine-id','f'*32+'\n')
        with self.assertRaises(Refused): self.call(self.ops,'deploy',self.digest)
        self.assertFalse(any((self.root/v[0].lstrip('/')).exists() for v in PAYLOAD.values()))

    def test_refuse_preexisting_leaf_no_partial_install(self):
        self.call(self.pub,'approve',self.digest)
        leaf=list(ENABLE)[-1]; self.put(leaf,'operator-owned')
        with self.assertRaises(Refused): self.call(self.ops,'deploy',self.digest)
        self.assertFalse(any((self.root/v[0].lstrip('/')).exists() for v in PAYLOAD.values()))
        self.assertEqual((self.root/leaf.lstrip('/')).read_text(),'operator-owned')

    def test_partial_write_is_not_replayed(self):
        self.call(self.pub,'approve',self.digest)
        with self.ctl.image() as image:
            body=self.ctl.ledger.view(self.ops,'A-sales')['release'];image.match(body)
            self.assertEqual(self.ctl.ledger.reserve(self.ops,'A-sales',self.digest),'send')
        path=PAYLOAD['prepare.py'][0];self.put(path,b'incomplete',0o600); before=(self.root/path).stat().st_mtime_ns
        with self.assertRaises(Refused): self.call(self.ops,'deploy',self.digest)
        self.assertEqual((self.root/path).read_bytes(),b'incomplete');self.assertEqual((self.root/path).stat().st_mtime_ns,before)
        self.assertEqual(self.call(self.pub,'review',None)['deployment'],'pending_reconcile');self.assertFalse(any((self.root/p).is_symlink() for p in ENABLE))

    def test_base_approval_mismatch_before_reservation(self):
        self.call(self.pub,'approve',self.digest);self.put('etc/weyai-de/approval.json',canon(dict(release='c'*64,target=self.target,binding=self.binding)),0o600)
        with self.assertRaisesRegex(Refused,'BASE_APPROVAL'): self.call(self.ops,'deploy',self.digest)
        self.assertIsNone(self.call(self.pub,'review',None)['deployment'])

    def test_unsafe_parent_before_first_write(self):
        self.call(self.pub,'approve',self.digest)
        out=self.db.parent/'outside';out.mkdir();p=self.root/'usr/libexec';p.symlink_to(out,target_is_directory=True)
        with self.assertRaises(Refused): self.call(self.ops,'deploy',self.digest)
        self.assertFalse(list(out.iterdir()));self.assertFalse(any((self.root/v[0].lstrip('/')).exists() for v in PAYLOAD.values()))

    def test_recover_receipt_in_fresh_controller_without_writing_again(self):
        self.call(self.pub,'approve',self.digest)
        def lost(*_): raise RuntimeError('ACK_LOST_BEFORE_LEDGER')
        self.ctl.ledger.record_files=lost
        with self.assertRaisesRegex(RuntimeError,'ACK_LOST'): self.call(self.ops,'deploy',self.digest)
        self.assertEqual(self.call(self.pub,'review',None)['deployment'],'pending_reconcile')
        p=self.root/PAYLOAD['prepare.py'][0]; prior=(p.stat().st_ino,p.stat().st_mtime_ns)
        self.ctl=BootDelivery(self.db,self.root,self.zip,self.target,self.binding,self.mid,self.base)
        self.assertEqual(self.call(self.ops,'deploy',self.digest)['deployment'],'boot_files_verified');self.assertEqual((p.stat().st_ino,p.stat().st_mtime_ns),prior)

    def test_archive_allowlist_before_reservation(self):
        self.call(self.pub,'approve',self.digest)
        with zipfile.ZipFile(self.zip,'a') as z:z.writestr('extra',b'x')
        with self.assertRaises(Refused): self.call(self.ops,'deploy',self.digest)
        self.assertIsNone(self.call(self.pub,'review',None)['deployment'])

if __name__=='__main__':unittest.main()
