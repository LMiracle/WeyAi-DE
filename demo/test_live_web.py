"""Local contract tests; no WSL seat, no Cumora credentials or model."""
from contextlib import closing
import hashlib
import http.client
import json
import socket
import unittest
from urllib.parse import urlsplit

from live_web import ARCHIVE, MARKER, web
from live_web_inner import NativeWeb


class FakeIM:
    port = 12345
    rooms = {'A-backup': 'mine', 'A-peer': 'other'}
    group = 'group'
    _tokens = {'A-backup': 'member-fixture-secret', 'A-peer': 'peer-fixture-secret'}
    owner = 'owner-fixture-secret'

    def __init__(self):
        self.calls = []

    def _api(self, actor, path, *, method, body, expected):
        self.calls.append((actor, method, path, body))
        if path == '/api/auth/me':
            return 200, {'user': {'id': 'A-backup'}, 'companies': [{'id': 'A', 'role': 'member'}]}
        if path == '/api/participants':
            return 200, [{'id': 'A-sales'}]
        if method == 'GET':
            return 200, []
        return expected, {'id': 'fixture-posted'}


class MockInner(NativeWeb):
    def _request(self, method, path, body=None):
        expected = 200 if method == 'GET' else 202
        return self.im._api('A-backup', path, method=method, body=body, expected=expected)


class MockSeat:
    def __init__(self):
        self.im = FakeIM()
        self.inner = MockInner(self.im)
        self.calls = []

    def call(self, obj):
        self.calls.append(obj)
        return {'ok': True, 'data': self.inner.handle(obj)}


class NativeWebContract(unittest.TestCase):
    def test_win_entry_official_bytes_auth_and_csrf(self):
        seat = MockSeat()
        with web(seat, port=0) as url:
            parsed = urlsplit(url)
            self.assertEqual((parsed.hostname, parsed.path, parsed.query, parsed.fragment), ('127.0.0.1', '/start', '', ''))
            origin = f'{parsed.scheme}://{parsed.netloc}'

            def request(method, path, headers, body=None):
                with closing(http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)) as conn:
                    conn.request(method, path, body, headers)
                    response = conn.getresponse()
                    return response.status, response.headers, response.read()

            browser = {'Sec-Fetch-Site': 'none', 'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Dest': 'document'}
            self.assertEqual(request('GET', '/start', {**browser, 'Host': 'localhost'})[0], 403)
            self.assertEqual(request('GET', '/start', {**browser, 'Sec-Fetch-Site': 'cross-site'})[0], 403)
            self.assertEqual(request('GET', '/start', {**browser, 'Origin': 'null'})[0], 403)
            self.assertEqual(request('GET', '/api/auth/me', {})[0], 403)
            status, headers, boot = request('GET', '/start', browser)
            self.assertEqual(status, 200)
            self.assertNotIn(seat.im._tokens['A-backup'].encode(), boot)
            cookie = headers['Set-Cookie']
            self.assertIn('HttpOnly', cookie)
            self.assertIn('SameSite=Strict', cookie)
            status, headers, html = request('GET', '/', browser)
            self.assertEqual(status, 200)
            self.assertIn(f'ws://{parsed.netloc}', headers['Content-Security-Policy'])
            import tarfile
            with tarfile.open(ARCHIVE, 'r:gz') as archive:
                self.assertEqual(hashlib.sha256(html).digest(), hashlib.sha256(archive.extractfile('dist/index.html').read()).digest())

            api = {'Cookie': cookie.split(';')[0], 'Authorization': 'Bearer ' + MARKER,
                   'Sec-Fetch-Site': 'same-origin', 'Content-Type': 'application/json'}
            status, _, data = request('GET', '/api/auth/me', api)
            self.assertEqual(status, 200)
            me = json.loads(data)
            self.assertEqual((me['user']['id'], me['companies'][0]['role']), ('A-backup', 'member'))
            path = '/api/conversations/mine/messages'
            self.assertEqual(request('GET', path + '?limit=28&before=100', api)[0], 200)
            for bad_origin in (None, 'null', 'http://127.0.0.1:1234'):
                denied = api if bad_origin is None else {**api, 'Origin': bad_origin}
                self.assertEqual(request('POST', path, denied, b'{"body":"x"}')[0], 403)
            post = {**api, 'Origin': origin}
            self.assertEqual(request('POST', '/api/computers', post, b'{}')[0], 404)
            self.assertEqual(request('GET', '/api/computers', api)[0], 404)
            self.assertEqual(request('GET', '/api/conversations/other/messages', api)[0], 404)
            self.assertEqual(request('POST', path, post, b'{"body":"test","clientId":"fixture-1"}')[0], 202)
            self.assertEqual(request('GET', '/ws?t=wrong', {**post, 'Upgrade': 'websocket'})[0], 403)
            self.assertEqual(seat.im.calls, [
                ('A-backup', 'GET', '/api/auth/me', None),
                ('A-backup', 'GET', path + '?limit=28&before=100', None),
                ('A-backup', 'POST', path, {'body': 'test', 'clientId': 'fixture-1'}),
            ])
        with socket.socket() as probe:
            self.assertNotEqual(probe.connect_ex((parsed.hostname, parsed.port)), 0)

    def test_inner_rejects_before_touching_native_api(self):
        seat = MockSeat()
        path = '/api/conversations/mine/messages'
        for method, target, body in (
            ('GET', '/api/auth/me?company=B', None), ('POST', '/api/computers', {}),
            ('GET', 'http://127.0.0.1:1/api/auth/me', None), ('GET', '/api/../api/auth/me', None),
            ('GET', '/api/conversations/other/messages', None), ('GET', path + '?limit=101', None),
            ('POST', path, {'body': 'x', 'attachments': [{'url': 'https://example.invalid'}]}),
            ('POST', path, {'body': seat.im.owner}),
            ('POST', '/api/conversations/direct', {'otherId': 'A-peer'}),
        ):
            result = seat.inner.handle(dict(op='native_web', action='rest', method=method, target=target, body=body))
            self.assertGreaterEqual(result['status'], 400)
        self.assertEqual(seat.im.calls, [])


if __name__ == '__main__':
    unittest.main()
