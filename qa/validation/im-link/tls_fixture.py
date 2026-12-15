"""Ephemeral HTTPS front ends; observe only public metadata and byte counts."""
import hashlib
import http.client
import http.server
import json
import socket
import socketserver
import ssl
import subprocess as sp
import threading

HOST = 'im.qa.invalid'
IP = '203.0.113.2'  # Routed inside the isolated topology; never resolved or contacted on the host.
WAKE = '/runtime/wake-stream'


def certificates(directory):
    directory.mkdir(mode=0o700)

    def openssl(*args):
        return sp.check_output(['/usr/bin/openssl', *map(str, args)], stderr=sp.DEVNULL, timeout=10)

    def pair(name):
        return directory / (name + '.pem'), directory / (name + '.key')

    for name in ('enrolled-ca', 'wrong-ca'):
        cert, key = pair(name)
        openssl('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1',
                '-noenc', '-days', '1', '-subj', '/CN=' + name, '-keyout', key, '-out', cert,
                '-addext', 'basicConstraints=critical,CA:TRUE', '-addext', 'keyUsage=critical,keyCertSign,cRLSign')
        assert key.stat().st_mode & 0o777 == 0o600
    leaves = {}
    for name, issuer, dns in [('pinned', 'enrolled-ca', HOST), ('wrong-leaf', 'enrolled-ca', HOST),
                              ('wrong-hostname', 'enrolled-ca', 'other.qa.invalid'), ('untrusted-ca', 'wrong-ca', HOST)]:
        ca, ca_key = pair(issuer)
        cert, key = pair(name)
        csr = directory / (name + '.csr')
        openssl('req', '-new', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1',
                '-noenc', '-subj', '/CN=' + dns, '-keyout', key, '-out', csr,
                '-addext', 'subjectAltName=DNS:' + dns, '-addext', 'extendedKeyUsage=serverAuth',
                '-addext', 'basicConstraints=critical,CA:FALSE')
        openssl('x509', '-req', '-days', '1', '-in', csr, '-CA', ca, '-CAkey', ca_key,
                '-copy_extensions', 'copy', '-out', cert)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        pin = hashlib.sha256(openssl('x509', '-in', cert, '-outform', 'DER')).hexdigest()
        assert key.stat().st_mode & 0o777 == 0o600
        leaves[name] = (context, pin)
    assert len({pin for _, pin in leaves.values()}) == 4
    return str(pair('enrolled-ca')[0]), leaves


class Relay(http.server.BaseHTTPRequestHandler):
    """Terminate TLS and forward via the native Cumora HTTP routers, including live SSE."""
    def log_message(self, *_):
        pass

    def forward(self):
        server = self.server
        headers = {k: self.headers[k] for k in ('Authorization', 'x-company-id', 'Content-Type') if k in self.headers}
        body = None
        if self.command == 'POST':
            size = int(self.headers['Content-Length'])
            assert 0 < size <= 32768
            body = self.rfile.read(size)
            assert len(body) == size
        with server.lock:
            server.requests += 1
        conn = http.client.HTTPConnection('127.0.0.1', server.cumora, timeout=38)
        try:
            conn.request(self.command, self.path, body, headers)
            with conn.getresponse() as res:
                record = {'method': self.command, 'path': self.path, 'origin_status': res.status}
                with server.lock:
                    server.origin.append(record)
                    if self.path == WAKE and res.status == 200:
                        # Exact resident stream credential, only in private transient memory.
                        assert server.wake_token is None
                        server.wake_token = headers['Authorization'].removeprefix('Bearer ')
                self.send_response_only(res.status)
                self.send_header('Content-Type', res.getheader('Content-Type'))
                if self.path == WAKE and res.status == 200:
                    self.end_headers()
                    while line := res.readline(16385):
                        assert len(line) <= 16384
                        self.wfile.write(line)
                    server.stream_origin_eof.set()
                else:
                    raw = res.read(1048577)
                    assert len(raw) <= 1048576
                    self.send_header('Content-Length', str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
        finally:
            conn.close()

    do_GET = do_POST = forward


class TlsIngress(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self, context, cumora=None):
        self.context, self.cumora = context, cumora
        self.lock = threading.Lock()
        self.sni = set()
        self.sources = set()
        self.handshakes = self.tcp_accepts = self.tls_failures = self.app_bytes = self.requests = 0
        self.origin, self.errors, self.wake_token = [], [], None
        self.stream_origin_eof, self.finished = threading.Event(), threading.Event()
        context.sni_callback = self.observe_hostname
        super().__init__((IP, 0), Relay)
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.shutdown()
        self.server_close()
        self.thread.join(timeout=2)
        self.wake_token = None

    def observe_hostname(self, _sock, name, _context):
        with self.lock:
            self.sni.add(name or '')

    def process_request_thread(self, request, client_address):
        with self.lock:
            self.tcp_accepts += 1
            self.sources.add(client_address[0])
        try:
            request.settimeout(38 if self.cumora else 8)
            try:
                tls = self.context.wrap_socket(request, server_side=True)
            except ssl.SSLError:
                with self.lock:
                    self.tls_failures += 1
                return
            with tls:
                with self.lock:
                    self.handshakes += 1
                if self.cumora:
                    Relay(tls, client_address, self)
                else:
                    # Count decrypted application bytes, not TCP/TLS records. A timeout is
                    # an observer failure, not evidence of zero bytes or an orderly TLS close.
                    while block := tls.recv(65536):
                        with self.lock:
                            self.app_bytes += len(block)
        except Exception as exc:
            with self.lock:
                self.errors.append(type(exc).__name__)
        finally:
            request.close()
            self.finished.set()

    def stats(self):
        with self.lock:
            return dict(tcp_accepts=self.tcp_accepts, tls_handshakes=self.handshakes, tls_failures=self.tls_failures,
                        server_names=sorted(self.sni), source_ips=sorted(self.sources), errors=self.errors[:],
                        http_application_bytes=self.app_bytes if self.cumora is None else None,
                        http_requests=self.requests)


class Model(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        with self.server.lock:
            self.server.requests += 1
        try:
            assert self.path == '/v1/chat/completions'
            n = int(self.headers['Content-Length'])
            assert 0 < n < 65536
            req = json.loads(self.rfile.read(n))
            assert req['model'] == 'deployment-chat' and req['stream'] is True and not req.get('tools')
            users = [m['content'] for m in req['messages'] if m['role'] == 'user']
            texts = [c if isinstance(c, str) else ''.join(block['text'] for block in c) for c in users]
            assert texts.count(self.server.question) == 1
            with self.server.lock:
                self.server.matched += 1
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.end_headers()
            for delta, stop in [({'role': 'assistant', 'content': self.server.answer}, None), ({}, 'stop')]:
                item = dict(id='im-link-fixture', object='chat.completion.chunk', created=1, model=req['model'],
                            choices=[dict(index=0, delta=delta, finish_reason=stop)])
                self.wfile.write(('data: ' + json.dumps(item) + '\n\n').encode())
            self.wfile.write(b'data: [DONE]\n\n')
        except (AssertionError, KeyError, ValueError, TypeError, OSError):
            self.send_error(400)


class ScriptedModel(http.server.ThreadingHTTPServer):
    def __init__(self, listener, question, answer):
        super().__init__(listener.getsockname(), Model, bind_and_activate=False)
        self.socket.close()
        self.socket = listener
        self.question, self.answer = question, answer
        self.lock = threading.Lock()
        self.requests = self.matched = 0
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.shutdown()
        self.server_close()
        self.thread.join(timeout=2)

    def counts(self):
        with self.lock:
            return dict(requests=self.requests, matched=self.matched)


def employee_listener(fd):
    with socket.socket(fileno=fd) as control, socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        assert socket.if_nameindex() == [(1, 'lo')]
        listener.bind(('127.0.0.1', 0))
        listener.listen(32)
        socket.send_fds(control, [b'LISTEN'], [listener.fileno()])
