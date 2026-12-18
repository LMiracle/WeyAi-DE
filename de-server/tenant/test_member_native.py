import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import member16
import im_sso17

WEB = 'http://127.0.0.1:19876'
APP = 'app://weyai-im'


class Peer(BaseHTTPRequestHandler):
    def log_message(self, *args): pass

    def do_PATCH(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.server.calls.append((self.path, self.headers, body))
        self.send_response(206)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Set-Cookie', 'no=1')
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('Content-Range', 'bytes 1-2/3')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.calls.append((self.path, self.headers, None))
        if self.path != '/ws?t=first' or len(self.server.calls) != 1:
            return self.send_error(403)
        key = self.headers['Sec-WebSocket-Key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
        accept = base64.b64encode(hashlib.sha1(key.encode()).digest())
        self.wfile.write(b'HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\n'
                         b'Upgrade: websocket\r\nSec-WebSocket-Accept: ' + accept + b'\r\n\r\n\x81\x02hi')
        if self.rfile.read(6) == b'\x89\x80abcd':
            self.wfile.write(b'\x8a\x00')


class Gateway(unittest.TestCase):
    def serve(self, handler):
        server = self.enterContext(ThreadingHTTPServer(('127.0.0.1', 0), handler))
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        import member_native as native
        self.enterContext(patch.dict(os.environ, DE_IM_SIGNING_KEY=secrets.token_hex(32)))
        self.peer = self.serve(Peer)
        self.peer.calls = []
        self.enterContext(patch.object(native, 'IM', self.peer.server_address))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(native, 'WEB_ROOT', self.root))
        self.broker = im_sso17.Broker()
        self.enterContext(patch.object(member16, 'broker', self.broker))
        self.broker.sessions['session'] = (time.monotonic()+60, 'subject', 'revision')
        self.address = self.serve(member16.handler(WEB)).server_address
        self.auth = {'Authorization': 'Bearer session'}

    def request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection(*self.address, timeout=3)
        try:
            conn.request(method, path, body, headers or {})
            res = conn.getresponse()
            return res.status, res.headers, res.read()
        finally:
            conn.close()

    def test_api(self):
        data = b'\x00\xff' * 65536
        path = '/api/messages?a=%2B'
        with patch.object(im_sso17.time, 'time', return_value=100):
            status, headers, raw = self.request('PATCH', path, {**self.auth, 'Origin': APP,
                'Cookie':'no', 'X-Forwarded-For':'no', 'X-Company-Id':'id',
                'Content-Type':'application/octet-stream'}, data)
            self.assertEqual((status, raw), (206, data))
            self.assertEqual(headers.get_all('Access-Control-Allow-Origin'), [APP])
            self.assertNotIn('Set-Cookie', headers)
            self.assertEqual(headers['Content-Range'], 'bytes 1-2/3')
            [(target, sent, body)] = self.peer.calls
            self.assertEqual((target, body), (path, data))
            self.assertEqual(sent['Authorization'], im_sso17.bearer('subject', 'revision', 'api'))
            self.assertEqual(sent['X-Company-Id'], 'id')
            self.assertNotIn('Cookie', sent)
            self.assertNotIn('X-Forwarded-For', sent)

    def test_denials(self):
        for path in ['/api/../runtime', '/api/%2e%2e/admin', '/api/%2fruntime', '/runtime/x']:
            self.assertIn(self.request('GET', path, self.auth)[0], (400,404))
        self.assertEqual(self.request('GET','/api/me')[0], 401)
        self.assertEqual(self.request('GET','/api/me',{**self.auth,'Origin': WEB+'.bad'})[0], 403)
        self.assertEqual(self.request('POST','/sso/logout',{**self.auth,'Content-Type':'application/json'},b'{}')[0], 200)
        self.assertEqual(self.request('GET','/api/me',self.auth)[0], 401)
        self.assertFalse(self.peer.calls)

    def test_cors_sso_static_legacy(self):
        self.assertIs(member16.handler(''), member16.Member)
        (self.root/'index.html').write_bytes(b'local')
        (self.root/'bundle.js').write_bytes(b'js')
        self.assertEqual(self.request('GET','/')[2], b'local')
        self.assertEqual(self.request('GET','/bundle.js?v=1')[2], b'js')
        for origin in [WEB, APP, None, 'null']:
            h = {'Content-Type':'application/json'}
            if origin: h['Origin'] = origin
            code, headers, data = self.request('POST','/sso/start',h,b'{"client":"desktop"}')
            self.assertEqual(code, 403 if origin=='null' else 200)
            self.assertEqual(headers.get('Access-Control-Allow-Origin'), origin if code==200 else None)
            if code==200: self.assertIn('nonce',json.loads(data))
        h = {'Origin':APP,'Access-Control-Request-Method':'GET',
             'Access-Control-Request-Headers':'Authorization, X-Company-ID'}
        self.assertEqual(self.request('OPTIONS','/api/me',h)[0],204)
        h['Access-Control-Request-Headers']='X-Admin'
        self.assertEqual(self.request('OPTIONS','/api/me',h)[0],403)
        with patch.object(member16.Member,'forward',lambda obj,*args: obj.result(200,{})):
            self.assertEqual(self.request('POST','/member/me',{**self.auth,'Content-Type':'application/json'},b'{}')[0],200)

    def test_ws(self):
        h = {'Upgrade':'websocket','Connection':'Upgrade','Sec-WebSocket-Version':'13',
             'Sec-WebSocket-Key':base64.b64encode(os.urandom(16)).decode(),'Origin':APP}
        self.assertEqual(self.request('GET','/ws?t=first',{**h,'Origin':'null'})[0],403)
        with socket.create_connection(self.address,timeout=3) as sock, sock.makefile('rb') as stream:
            sock.sendall(('GET /ws?t=first HTTP/1.1\r\nHost: localhost\r\n'+''.join(
                f'{k}: {v}\r\n' for k,v in h.items())+'\r\n').encode())
            self.assertIn(b'HTTP/1.1 101',stream.readline())
            while stream.readline() not in (b'',b'\r\n'): pass
            self.assertEqual(stream.read(4),b'\x81\x02hi')
            sock.sendall(b'\x89\x80abcd')
            self.assertEqual(stream.read(2),b'\x8a\x00')
            self.assertEqual(stream.read(1),b'')
        self.assertEqual(self.request('GET','/ws?t=first',h)[0],403)
