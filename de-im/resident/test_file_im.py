"""Offline integration gate. From repository root on Linux as root:
unshare --mount --net --uts --pid --fork --mount-proc --propagation private --kill-child bash -ec 'mount -t tmpfs -o noswap,size=1600M,mode=1777 tmpfs /tmp; ip link set lo up; exec python3 -IB de-im/resident/test_file_im.py'
"""
import base64
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT/'demo'), str(ROOT/'qa/validation/a02-web'), str(ROOT/'qa/validation/g01')]
from file_im import Files
from live_web_inner import NativeWeb
import g_im
import worker

OWNER = 'A-backup'
EMP = 'A-sales'
DATA = base64.b64encode('表头,值\n甲,1\n'.encode()).decode()


def rpc(method, target, body=None, **extra):
    return dict(op='native_web', action='rest', method=method, target=target, body=body, **extra)


class NativeFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Same pinned service as the guest, one employee, writable local object store.
        cls.enterClassContext(patch.object(g_im, 'AGENTS', (EMP,)))
        cls.im = im = cls.enterClassContext(g_im.company())
        uploads = im._directory/'test/server/uploads'
        uploads.mkdir(exist_ok=True)
        os.chown(uploads, 65534, 65534)
        cls.device, cls.token = worker.enrolled(im, dict(host='A-test-linux', tenant='A', employee=EMP))
        cls.endpoint = NativeWeb(SimpleNamespace(port=im.port, rooms={OWNER: im.dm}, _tokens=im._tokens, owner=im.owner))
        cls.addClassCleanup(cls.endpoint.close)
        cls.messages = '/api/conversations/' + im.dm + '/messages'

    def setUp(self):
        self.files = Files(self.im, self.device, self.token, OWNER, self.endpoint)

    def upload(self, data=DATA):
        result = self.files.web(rpc('POST', '/api/uploads', dict(name='表格.csv', mime='text/csv', dataBase64=data)))
        self.assertEqual(result['status'], 200)
        return result['body']

    def test_native_round_trip(self):
        caps = self.files.web(rpc('GET', '/api/uploads/capabilities'))
        self.assertEqual(caps['body']['maxBytes'], 2 << 20)
        a = self.upload()
        q = rpc('POST', self.messages, dict(body='', attachments=[a], clientId='file-test'))
        result = self.files.web(q)
        self.assertEqual(result['status'], 202)
        self.assertEqual(q['body']['body'], '[附件]')
        mid = result['body']['id']
        self.assertEqual(self.files.incoming(mid), [dict(id=Path(a['key']).stem, name='表格.csv', data=DATA)])
        out = self.files.deliver(mid, '回复.txt', 'YWJj')
        rows = self.endpoint._request('GET', self.messages)[1]
        reply, = [r for r in rows if r['id'] == out]
        self.assertEqual((reply['authorId'], reply['quotedMessageId']), (EMP, mid))
        # Downloads must not depend on pending in-memory uploads.
        self.files = Files(self.im, self.device, self.token, OWNER, self.endpoint)
        self.assertEqual(self.files.web(rpc('GET', reply['attachments'][0]['url'])),
                         dict(status=200, binary='YWJj', mime='text/plain'))
        self.assertEqual(self.files.web(rpc('GET', a['url']))['binary'], DATA)
        with self.assertRaises(RuntimeError):
            self.files.incoming(out)
        path = self.im._directory/'test/server/uploads'/a['key']
        original = path.rename(path.with_suffix('.original'))
        path.symlink_to(original)
        try:
            self.assertNotEqual(self.files.web(rpc('GET', a['url']))['status'], 200)
        finally:
            path.unlink()
            original.rename(path)

    def test_authorization(self):
        a = self.upload()
        self.assertEqual(self.files.web(rpc('GET', a['url']))['status'], 403)
        other = self.im._api(OWNER, '/api/conversations/'+self.im.group+'/messages', method='POST',
                             body=dict(body='other', attachments=[a]), expected=202)[1]['id']
        self.assertEqual(self.files.web(rpc('GET', a['url']))['status'], 403)
        with self.assertRaises(RuntimeError):
            self.files.incoming(other)
        self.assertIsNone(self.files.web(rpc('POST', self.messages, {'body': 'plain'})))
        for path, item in [(self.messages, dict(a, name='other.csv')),
                           ('/api/conversations/'+self.im.group+'/messages', a)]:
            self.assertGreaterEqual(self.files.web(rpc('POST', path, dict(body='no', attachments=[item])))['status'], 400)
        with self.assertRaises(RuntimeError):
            self.files.deliver(other, 'wrong.txt', DATA)
        mid = self.im.post(OWNER, self.im.dm, 'no files')
        self.assertEqual(self.files.incoming(mid), [])
        with self.assertRaises(RuntimeError):
            Files(self.im, 'comp-invalid', self.token, OWNER, self.endpoint).deliver(mid, 'no.txt', DATA)
        with patch.dict(self.im._tokens, {OWNER: self.im._tokens['A-peer']}):
            self.assertEqual(self.files.web(rpc('GET', '/api/uploads/capabilities'))['status'], 403)

    def test_second_turn_and_limit(self):
        data = base64.b64encode(bytes(range(256)) * 8192).decode()
        for i in range(2):
            a = self.upload(data)
            result = self.files.web(rpc('POST', self.messages, dict(body=f'round {i}', attachment=a)))
            self.assertEqual(result['status'], 202)
            mid = result['body']['id']
            self.assertTrue(self.files.incoming(mid)[0]['data'] == data)
            rid = self.files.deliver(mid, 'result.xlsx', data)
            self.assertNotEqual(mid, rid)

    def test_bounds_and_multipart(self):
        raw = b'--xyz\r\nContent-Disposition: form-data; name="file"; filename="sample.txt"\r\nContent-Type: text/plain\r\n\r\nabc\r\n--xyz--\r\n'
        result = self.files.web(rpc('POST', '/api/uploads', binary=base64.b64encode(raw).decode(),
                                    mime='multipart/form-data; boundary=xyz'))
        self.assertEqual(result['status'], 200)
        a = self.upload(base64.b64encode(b'x' * (2 << 20)).decode())
        self.assertEqual(a['size'], 2 << 20)
        self.assertEqual(self.files.web(rpc('POST', self.messages, dict(attachments=[a, result['body']])))['status'], 413)
        for name, data in [('../bad.txt', DATA), ('bad.txt', 'bad!'), ('bad.txt', base64.b64encode(b'x' * ((2 << 20)+1)).decode())]:
            q = rpc('POST', '/api/uploads', dict(name=name, mime='text/plain', dataBase64=data))
            self.assertIn(self.files.web(q)['status'], (400, 413))


if __name__ == '__main__':
    unittest.main(verbosity=2)
