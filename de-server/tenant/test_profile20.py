import json,os,subprocess,unittest,time
from unittest.mock import patch
import test_nodes20

class Profiles(test_nodes20.NodeFixture):
    def setUp(self):
        super().setUp()
        self.signer=self.folder/'sign.pem';self.pub=self.folder/'pub.pem'
        subprocess.run(['openssl','genpkey','-algorithm','ED25519','-out',self.signer],check=True)
        self.signer.chmod(0o600)
        subprocess.run(['openssl','pkey','-in',self.signer,'-pubout','-out',self.pub],check=True)
        self.enterContext(patch.dict(os.environ,DE_PROFILE_SIGNER=str(self.signer),DE_PROFILE_ORIGINS=str(self.folder)))
        self.route=self.folder/(self.a+'.origin');self.route.write_text('https://one.example.test\n')
    def test_export(self):
        reply=self.api('clientProfile',dict(tenantId=self.a))
        self.assertEqual(set(reply),{'body','signature'})
        info=json.loads(reply['body']);self.assertEqual(info['name'],'A');self.assertEqual(info['origin'],'https://one.example.test')
        self.assertTrue(time.time()*1000<info['expires']<=time.time()*1000+86400000*30)
        subprocess.run(['node','-e',"const fs=require('fs'),c=require('crypto');require('../../de-im/client/origin.cjs').verifyProfile(fs.readFileSync(0,'utf8'),c.createPublicKey(fs.readFileSync(process.argv[1])))",str(self.pub)],input=json.dumps(reply).encode(),check=True)
        self.api('clientProfile',dict(tenantId=self.b),400)
        self.api('clientProfile',dict(tenantId=self.a,origin='https://two.example.test'),400)
        self.api('clientProfile',dict(tenantId=self.a,expires=9999999999999),400)
    def test_refuse(self):
        for origin in ['http://example.org','https://user:pass@example.org','https://example.org/path','https://a.cumora.ai','https://example.org:0','https://example.org#','https://example.org\nhttps://other.test']:
            self.route.write_text(origin);self.api('clientProfile',dict(tenantId=self.a),400)
        self.route.write_text('https://example.org');self.api('deleteTenant',dict(id=self.a));self.api('clientProfile',dict(tenantId=self.a),404)
