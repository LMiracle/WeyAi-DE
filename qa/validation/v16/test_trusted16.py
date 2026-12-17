import hashlib,json,subprocess,sys,tempfile,time,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'deploy/enterprise16'))
import trusted16 as t

class Trusted(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT/'dist');self.addCleanup(tmp.cleanup);p=Path(tmp.name)
        self.archive=p/'package.zip';self.key=p/'qa.key';self.pub=p/'public.pem';self.sig=p/'sig';self.out=p/'install'
        subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:3072','-out',self.key],check=True,stderr=subprocess.DEVNULL)
        subprocess.run(['openssl','pkey','-in',self.key,'-pubout','-out',self.pub],check=True)
        with zipfile.ZipFile(self.archive,'w') as z:z.writestr('manifest.json','{}')
        self.policy=dict(issuer=t.digest(self.pub),release='qa-16',sha256=t.digest(self.archive),target='test-engine',expires=int(time.time())+3600,revoked=[])
        t.issue(self.archive,self.policy,self.key,self.sig)
    def verify(self,**changes):
        t.stage(self.archive,dict(self.policy,**changes),self.pub,self.sig,self.out,'test-engine')
    def test_valid(self):
        self.verify();self.assertEqual((self.out/'manifest.json').read_bytes(),b'{}')
        with self.assertRaises(FileExistsError):self.verify()
    def test_denials(self):
        for changes,code in [({'target':'other'},'TARGET'),({'issuer':'a'*64},'ISSUER'),({'revoked':[self.policy['issuer']]},'REVOKED'),({'revoked':[self.policy['sha256']]},'REVOKED'),({'expires':1},'EXPIRED'),({'release':'other'},'SIGNATURE'),({'expires':self.policy['expires']+1},'SIGNATURE')]:
            with self.subTest(code=code),self.assertRaisesRegex(ValueError,code):self.verify(**changes)
            self.assertFalse(self.out.exists())
        self.sig.write_bytes(bytes(384))
        with self.assertRaisesRegex(ValueError,'SIGNATURE'):self.verify()
        self.assertFalse(self.out.exists())
    def test_archive_changed(self):
        with zipfile.ZipFile(self.archive,'a') as z:z.writestr('extra','changed')
        with self.assertRaisesRegex(ValueError,'DIGEST'):self.verify()
        with self.assertRaisesRegex(ValueError,'SIGNATURE'):self.verify(sha256=t.digest(self.archive))
        self.assertFalse(self.out.exists())
    def test_unsafe_archive(self):
        with zipfile.ZipFile(self.archive,'a') as z:z.writestr('../outside','no')
        self.policy['sha256']=t.digest(self.archive);self.sig=self.sig.with_suffix('.new')
        t.issue(self.archive,self.policy,self.key,self.sig)
        with self.assertRaisesRegex(ValueError,'ENTRY'):self.verify()
        self.assertFalse(self.out.exists())
if __name__=='__main__':unittest.main()
