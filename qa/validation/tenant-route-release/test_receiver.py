"""Receiver verification contracts using ephemeral Linux Ed25519 keys; no deployment."""
from pathlib import Path
import json,sys,time,unittest,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'de-client/distribution'))
class Receiver(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
        import tenant_profile_receiver as p,tenant_route_receiver as r
        self.r=r;self.p=p;self.key=Ed25519PrivateKey.generate();self.t=dict(tenant='org',workspace='im',employee='sales',host='host',instance='i');pub=self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex();self.b=dict(target=self.t,public=pub,digest='a'*64,revision=2,computer='device',assignment='g1');self.reg={k:self.b[k] for k in ('target','public','digest','revision')};self.cfg=dict(format='de-group-routing/1',tenant='org',revision=1,mode='mentions_only',config=dict(orgId='im',groupId='room',employees=[dict(id='sales',aliases=[])],contactId=None));raw=p.enc(self.cfg);self.now=int(time.time());self.ap=dict(group='room',route_revision=1,route_digest=p.sha(raw),expires=self.now+120);self.body=dict(format='de-employee-group-route/1',binding=self.b,approval=self.ap,issued=self.now,route=raw.decode())
    def envelope(self,body):return dict(body=body,signature=self.key.sign(self.p.enc(body)).hex())
    def check(self,**patch):return self.r.verify(**(dict(envelope=self.envelope(self.body),reg=self.reg,b=self.b,a=self.ap,groups=['room'],now=self.now)|patch))
    def test_exact_signed_attachment(self):self.assertEqual(self.check(),self.p.sha(self.p.enc(self.envelope(self.body))))
    def test_wrong_generation_key_group_or_expired_even_if_validly_signed(self):
        for delta in [dict(b=self.b|dict(assignment='g2')),dict(reg=self.reg|dict(public='0'*64)),dict(a=self.ap|dict(group='sibling')),dict(groups=[]),dict(now=self.ap['expires']),dict(now=self.now-1),dict(a=self.ap|dict(route_revision=True))]:
            with self.assertRaises(ValueError):self.check(**delta)
    def test_unsigned_tamper_or_wrong_employee_inside_signed_route(self):
        v=self.envelope(self.body);v['body']=self.body|dict(route='{}')
        with self.assertRaises(ValueError):self.check(envelope=v)
        c=dict(self.cfg);c['config']=self.cfg['config']|dict(employees=[dict(id='other',aliases=[])]);raw=self.p.enc(c);ap=self.ap|dict(route_digest=self.p.sha(raw));body=self.body|dict(route=raw.decode(),approval=ap)
        with self.assertRaises(ValueError):self.check(envelope=self.envelope(body),a=ap)
if __name__=='__main__':
    if sys.platform=='win32':raise SystemExit(subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','miracle','--cd',str(ROOT),'--exec','/usr/bin/python3','-IB',Path(__file__).resolve().relative_to(ROOT).as_posix(),*sys.argv[1:]],timeout=35).returncode)
    unittest.main()
