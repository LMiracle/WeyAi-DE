"""Cold-boot prerequisites. Unit validation has no privileges or network side effects."""
import copy, hashlib, importlib.util, json, unittest
from pathlib import Path
H=Path(__file__).resolve().parents[3]/'de-client/transport/seat-boot'
s=importlib.util.spec_from_file_location('prep',H/'prepare.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Gate(unittest.TestCase):
    def setUp(self):
        self.target={'tenant':'A','employee':'A-sales','im':'sales','instance':'inst-A','host':'A-test-linux'}
        self.raw=json.dumps({'target':self.target,'format':'de-release/1','binding':'ssh-ed25519:'+'a'*64}).encode();d=hashlib.sha256(self.raw).hexdigest();t='x'*43
        self.a={'target':self.target,'release':d,'binding':'ssh-ed25519:'+'a'*64}
        self.n={'release':d,'parent':'deuplink0','parent_mac':'02:00:00:ab:cd:01','source':'203.0.113.1','endpoint':'203.0.113.2'}
        self.b={'release':d,'org':'A','employee':'A-sales','im':'sales','computer':'comp-1','device_sha256':hashlib.sha256(t.encode()).hexdigest(),'host':'im.example.invalid','port':443,'ip':'203.0.113.2','cert_sha256':'b'*64}
        self.e={'release':d,'computer':'comp-1','device_token':t,'im_base':'http://127.0.0.1:18443','model_base':'http://127.0.0.1:9/v1'}
    def call(self):return m.validate(self.n,self.b,self.e,self.a,self.raw,'A-test-linux')
    def test_approved(self):self.call()
    def test_reject_mismatches(self):
        for obj,k,v in [(self.n,'release','1'*64),(self.n,'parent','eth0'),(self.n,'parent_mac','ff:ff:ff:ff:ff:ff'),(self.n,'source','203.0.113.2'),(self.n,'endpoint','169.254.169.254'),(self.b,'org','B'),(self.b,'computer','comp-2'),(self.b,'im','other'),(self.e,'device_token','y'*43),(self.e,'im_base','https://im.example.invalid'),(self.b,'ip','203.0.113.3'),(self.e,'model_base','http://example.invalid:9/v1'),(self.a,'binding','ssh-ed25519:'+'c'*64)]:
            with self.subTest(k=k):
                old=obj[k];obj[k]=v
                try:
                    with self.assertRaises(m.Refused):self.call()
                finally:obj[k]=old
    def test_units_require_gate_not_optional_wants(self):
        for n in ('socket.conf','link.conf','worker.conf'):
            from configparser import ConfigParser
            c=ConfigParser();c.read(H/n);u=c['Unit'];self.assertIn('weyai-de-seat-network.service',u['Requires'].split());self.assertIn('weyai-de-seat-network.service',u['After'].split())
if __name__=='__main__':unittest.main()
