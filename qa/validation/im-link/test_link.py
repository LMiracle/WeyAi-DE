import hashlib,json,sys,unittest
from pathlib import Path
D=Path(__file__).resolve().parents[3]/'de-client/transport/im-link';sys.path.insert(0,str(D))
from im_link import Denied,operation,Binding,device_digest
class Contract(unittest.TestCase):
    def test_private_actions(self):
        data={'argv':['reply','r-a','合计。','--quote','m-1']};self.assertEqual(operation('A-sales','POST','/runtime/cli',data),'runtime');self.assertEqual(operation('A-sales','GET','/runtime/wake-stream',None),'stream')
    def test_only_fixed_operations(self):
        for method,path,b in [('POST','/api/agents/B-sales/runtime-token',{}),('GET','/api/computers/pair',None),('POST','/runtime/cli',{'argv':['reply','r','bad']}),('POST','/runtime/context',{'conversationIds':['a','b']}),('POST','/runtime/cli',{'argv':['whoami','--json'],'companyId':'B'})]:
            with self.subTest(path=path),self.assertRaises(Denied):operation('A-sales',method,path,b)
    def test_deployment_binding(self):
        release=json.dumps({'target':{'tenant':'A','employee':'A-sales','im':'im-A'}}).encode();cfg=dict(release=hashlib.sha256(release).hexdigest(),org='A',employee='A-sales',im='im-A',computer='comp-1',device_sha256=device_digest('qa-device'),host='im.test.invalid',ip='192.0.2.2',port=443,cert_sha256='a'*64)
        self.assertEqual(Binding(cfg,release).org,'A');
        for wrong in [dict(org='B'),dict(im='other'),dict(employee='B-sales'),dict(release='b'*64),dict(ip='169.254.169.254'),dict(host='im/test')]:
            with self.subTest(wrong=wrong),self.assertRaises(Denied):Binding(dict(cfg,**wrong),release)
class RuntimeLease(unittest.TestCase):
    """Uses disposable signed test identities; the real IM remains the verifier."""
    def setUp(self):
        import secrets
        from types import SimpleNamespace
        from im_link import Lease
        self.device = secrets.token_urlsafe(32)
        self.key = secrets.token_bytes(32)
        self.lease = Lease(SimpleNamespace(org='A', employee='A-sales', computer='comp-1', device=device_digest(self.device)))

    def token(self, **overrides):
        import base64, hmac, time
        def b64(data): return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')
        claims = dict(companyId='A', sub='A-sales', computerId='comp-1', scope='agent-runner', assignmentId='assign1', exp=int(time.time())+60)
        parts = [b64(json.dumps(o).encode()) for o in ({'alg':'HS256','typ':'JWT'}, dict(claims, **overrides))]
        msg = '.'.join(parts)
        return msg + '.' + b64(hmac.digest(self.key, msg.encode(), 'sha256'))

    def test_runtime_requires_issued_token_and_device_is_separate(self):
        jwt = self.token()
        with self.assertRaises(Denied): self.lease.admit('runtime', jwt)
        self.assertEqual(self.lease.issued({'token':jwt}), {'token':jwt})
        for kind in ('runtime','stream'): self.lease.admit(kind, jwt)
        for kind in ('assigned','mint','heartbeat'): self.lease.admit(kind, self.device)
        with self.assertRaises(Denied): self.lease.admit('runtime', self.device)
        with self.assertRaises(Denied): self.lease.admit('mint', jwt)

    def test_peer_issuance_requires_current_employee_device_company_and_scope(self):
        for wrong in [dict(companyId='B'), dict(sub='B-sales'), dict(computerId='comp-2'), dict(scope='other'), dict(exp=0)]:
            jwt = self.token(**wrong)
            with self.subTest(fields=list(wrong)), self.assertRaises(Denied): self.lease.issued({'token':jwt})
            with self.assertRaises(Denied): self.lease.admit('runtime', jwt)

    def test_expired_and_superseded_runtime_identity_rejected(self):
        from unittest.mock import patch
        import time
        first = self.token(); self.lease.issued({'token':first})
        second = self.token(assignmentId='assign2'); self.lease.issued({'token':second})
        with self.assertRaises(Denied): self.lease.admit('runtime', first)
        with patch('im_link.time.time', return_value=time.time()+120):
            with self.assertRaises(Denied): self.lease.admit('stream', second)

if __name__=='__main__':unittest.main()
