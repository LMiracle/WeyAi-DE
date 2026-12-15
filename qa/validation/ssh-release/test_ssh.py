"""Offline binding and fixed receiver protocol contracts; no SSH or environment lookup."""
import base64, hashlib, sys, tempfile, unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
ROOT=Path(__file__).resolve().parents[3]; sys.path.insert(0,str(ROOT/'de-server/release'))
from ledger import Ledger, Refused

def public():
    pub=Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.OpenSSH,PublicFormat.OpenSSH).decode()
    raw=base64.b64decode(pub.split()[1]);return pub,'SHA256:'+base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')

class Contracts(unittest.TestCase):
    def test_register_new_transport(self):
        t=dict(tenant='A',employee='sales',host='test',instance='one',im='sales');binding='ssh-ed25519:'+('a'*64)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
            db=Ledger(Path(d)/'control.db');db.enroll(t,binding)
            with self.assertRaisesRegex(Refused,'ENROLLMENT_CONFLICT'):db.enroll(t,'ssh-ed25519:'+'b'*64)
            with self.assertRaisesRegex(Refused,'HOST_BINDING'):db.enroll(t,'ssh:anywhere')
    def test_endpoint_binding(self):
        from ssh_seat import Peer
        pub,pin=public(); p=Peer('127.0.0.1',2222,'deinstall',pub,pin)
        self.assertRegex(p.binding,r'^ssh-ed25519:[0-9a-f]{64}$')
        for args in [('127.0.0.2',2222,'deinstall',pub,pin),('127.0.0.1',2223,'deinstall',pub,pin),('127.0.0.1',2222,'other',pub,pin),('127.0.0.1',2222,'deinstall',*public())]:self.assertNotEqual(p.binding,Peer(*args).binding)
        for args in [('localhost',2222,'deinstall',pub,pin),('127.0.0.1',True,'deinstall',pub,pin),('127.0.0.1',2222,'root',pub,pin),('127.0.0.1',2222,'deinstall',pub,public()[1])]:
            with self.subTest(args=args[:3]),self.assertRaises(Refused):Peer(*args)
    def test_only_fixed_requests(self):
        from ssh_gateway import parse_request
        d='1'*64
        for op in ('probe','upload-runtime','upload-employee','apply','inspect'):self.assertEqual(parse_request('de-release '+op+' '+d),(op,d))
        for s in ['', 'other','de-release noop '+d,'de-release apply '+d+'\n','de-release inspect '+d+' extra','de-release  probe '+d]:
            with self.subTest(s=s),self.assertRaises(ValueError):parse_request(s)
if __name__=='__main__':unittest.main()
