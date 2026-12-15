"""Actual TLS and HTTP on ephemeral loopback only; the dialer rejects external sockets."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from unittest import TestCase, mock, skipUnless

try:
    from .test_live_provider import config, request, response, live, KEY
except ImportError:
    from test_live_provider import config, request, response, live, KEY


@skipUnless(shutil.which('openssl'), 'local OpenSSL executable required to make disposable TLS fixtures')
class LocalTLSTests(TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.certs = Path(temp.name)
        openssl = shutil.which('openssl')
        for common_name in ('api.weytoken.com', 'wrong-identity.invalid'):
            result = subprocess.run([openssl, 'req', '-new', '-newkey', 'rsa:2048', '-x509', '-nodes', '-days', '2',
                                     '-subj', '/CN=' + common_name, '-addext', 'subjectAltName=DNS:' + common_name,
                                     '-keyout', common_name + '.key', '-out', common_name + '.crt'],
                                    cwd=cls.certs, env={**os.environ, 'MSYS2_ARG_CONV_EXCL': '*'}, capture_output=True, timeout=10)
            if result.returncode:
                raise RuntimeError('local disposable certificate generation failed')

    @contextmanager
    def server(self, behavior, certificate='api.weytoken.com'):
        seen = []

        class Peer(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                seen.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                behavior(self)

        with ThreadingHTTPServer(('127.0.0.1', 0), Peer) as server:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(self.certs / (certificate + '.crt'), self.certs / (certificate + '.key'))
            server.socket = context.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
            thread.start()
            try:
                yield server.server_port, seen
            finally:
                server.shutdown()
                thread.join(timeout=2)

    @contextmanager
    def transport(self, port, trusted=None):
        dialed = []
        real_socket = socket.create_connection
        default_certs = ssl.SSLContext.load_default_certs

        def connect(address, *args, **kwargs):
            dialed.append(address)
            if address != ('api.weytoken.com', 443):
                raise AssertionError('only the exact declared origin may try to dial')
            return real_socket(('127.0.0.1', port), *args, **kwargs)

        def trust(context, *args, **kwargs):
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(context.check_hostname)
            default_certs(context, *args, **kwargs)
            if trusted:
                context.load_verify_locations(cafile=self.certs / (trusted + '.crt'))

        with (mock.patch.object(socket, 'create_connection', connect),
              mock.patch.object(ssl.SSLContext, 'load_default_certs', trust)):
            yield dialed

    @staticmethod
    def good(peer):
        body = json.dumps(response()).encode()
        peer.send_response(200)
        peer.send_header('Content-Type', 'application/json; charset=utf-8')
        peer.send_header('Content-Length', str(len(body)))
        peer.end_headers()
        peer.wfile.write(body)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        config(self.root)
        self.provider = live.Provider(self.root, self.root / 'usage.sqlite')

    def test_verifies_tls_uses_pinned_host_without_proxies_or_key_log(self):
        with self.server(self.good) as (port, seen), self.transport(port, 'api.weytoken.com') as dialed:
            log = self.root / 'must-not-create-key-log'
            with mock.patch.dict(os.environ, {'SSLKEYLOGFILE': str(log), 'HTTPS_PROXY': 'https://proxy.invalid'}):
                reply = self.provider.complete(request())
            self.assertFalse(log.exists())
            self.assertEqual(reply['choices'][0]['finish_reason'], 'stop')
            self.assertEqual(dialed, [('api.weytoken.com', 443)])
            self.assertEqual(len(seen), 1)
            path, headers, wire = seen[0]
            self.assertEqual(path, '/v1/chat/completions')
            self.assertEqual(headers['Host'], 'api.weytoken.com')
            self.assertEqual(headers['Authorization'], 'Bearer ' + KEY)
            self.assertNotIn(KEY, str(wire))
            self.assertIs(wire['stream'], False)

    def test_untrusted_certificate_sends_zero_http_requests(self):
        with self.server(self.good) as (port, seen), self.transport(port) as dialed:
            with self.assertRaisesRegex(live.ProviderError, '^MODEL_TRANSPORT$'):
                self.provider.complete(request())
            self.assertEqual(dialed, [('api.weytoken.com', 443)])
            self.assertEqual(seen, [])

    def test_trusted_certificate_for_wrong_name_sends_zero_http_requests(self):
        wrong = 'wrong-identity.invalid'
        with self.server(self.good, wrong) as (port, seen), self.transport(port, wrong):
            with self.assertRaisesRegex(live.ProviderError, '^MODEL_TRANSPORT$'):
                self.provider.complete(request())
            self.assertEqual(seen, [])

    def test_refuses_redirect_without_second_dial(self):
        def redirect(peer):
            peer.send_response(307)
            peer.send_header('Location', f'https://127.0.0.1:{other_port}/not-approved')
            peer.end_headers()

        with (self.server(self.good) as (other_port, other), self.server(redirect) as (port, seen),
              self.transport(port, 'api.weytoken.com') as dialed):
            with self.assertRaisesRegex(live.ProviderError, '^MODEL_HTTP$'):
                self.provider.complete(request())
            self.assertEqual(dialed, [('api.weytoken.com', 443)])
            self.assertEqual(len(seen), 1)
            self.assertEqual(other, [])

    def test_deadline_closes_slow_response_socket_and_never_retries(self):
        interrupted = threading.Event()

        def drip(peer):
            peer.send_response(200)
            peer.send_header('Content-Type', 'application/json')
            peer.end_headers()
            limit = time.monotonic() + 4
            while time.monotonic() < limit:  # No individual response read can time out.
                try:
                    peer.wfile.write(b' ')
                    time.sleep(0.01)
                except OSError:
                    interrupted.set()
                    break

        with (self.server(drip) as (port, seen), self.transport(port, 'api.weytoken.com') as dialed,
              mock.patch.object(live, '_TOTAL_TIMEOUT', 0.7)):
            with self.assertRaisesRegex(live.ProviderError, '^MODEL_TIMEOUT$'):
                self.provider.complete(request())
            self.assertTrue(interrupted.wait(1.5), 'the timed-out connection was not closed')
            with self.assertRaisesRegex(live.ProviderError, '^MODEL_REPLAY$'):
                self.provider.complete(request())
            self.assertEqual(dialed, [('api.weytoken.com', 443)])
            self.assertEqual(len(seen), 1)
