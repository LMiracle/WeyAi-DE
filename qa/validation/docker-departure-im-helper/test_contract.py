"""New isolated wire/admission tests; no native, Docker or user credentials."""
import importlib.util
import hashlib
import json
from pathlib import Path
import sys
import time
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'de-client/service'))
HELPER = ROOT / 'deploy/docker-departure-helper/retire_im.py'


def canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf8')


class Wire(unittest.TestCase):
    def setUp(self):
        self.assertTrue(HELPER.is_file(), 'post-stop helper not implemented')
        spec = importlib.util.spec_from_file_location('retire_im', HELPER)
        self.h = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.h)
        self.key = Ed25519PrivateKey.generate()
        self.now = int(time.time())
        self.snap = dict(deployment=dict(tenant='t', workspace='w', employee='e', host='h', instance='i',
                                         revision=1, digest='a' * 64, computer='c', room='r'),
                         container_id='b' * 64, generation='c' * 32, image_id='sha256:' + 'd' * 64,
                         resources_sha256='e' * 64)
        self.grant = dict(grant_id='f' * 32, public=self.key.public_key().public_bytes_raw().hex(),
                          snapshot_sha256=hashlib.sha256(canon(self.snap)).hexdigest())
        self.ticket = dict(format='de-docker-retire/1', snapshot=self.snap, request_id='1' * 32,
                           grant_id=self.grant['grant_id'], expires=self.now + 60)

    def verify(self, ticket, *, signature=None, status=False):
        if signature is None:
            signature = self.key.sign(canon(ticket)).hex()
        return self.h.verify_ticket(dict(ticket=ticket, signature=signature), self.grant,
                                    'status' if status else 'execute', self.now)

    def test_exact_signer_grant_and_snapshot(self):
        self.assertEqual(self.verify(self.ticket), self.ticket)
        for field, value in [('grant_id', '0' * 32), ('snapshot', dict(self.snap, generation='d' * 32)),
                             ('expires', self.now), ('expires', self.now + 91), ('expires', True),
                             ('format', 'de-docker-retire-status/1')]:
            with self.subTest(field=field, value=value), self.assertRaises(self.h.Refusal):
                self.verify(dict(self.ticket, **{field: value}))
        with self.assertRaises(self.h.Refusal):
            self.verify(self.ticket, signature='0' * 128)
        shallow = dict(self.ticket)
        del shallow['grant_id']
        with self.assertRaises(self.h.Refusal):
            self.verify(shallow)
        self.assertEqual(self.verify(dict(self.ticket, format='de-docker-retire-status/1'), status=True)['request_id'],
                         self.ticket['request_id'])

    def test_untrusted_wire(self):
        for raw in (b'{"a":1,"a":1}', b'{"a":NaN}', b'\xef\xbb\xbf{}', b'\xff', b'{}{}'):
            with self.subTest(raw=raw), self.assertRaises(self.h.Refusal):
                self.h.decode(raw)


if __name__ == '__main__':
    unittest.main(verbosity=2)
