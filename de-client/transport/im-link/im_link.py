"""Single-seat IM transport. Authority stays with the registered Cumora server.

The accepted socket belongs to the worker's loopback namespace. Outgoing sockets
belong to the link service, go to a fixed IPv4 address, and never follow redirects.
"""
import base64
import hashlib
import hmac
import http.client
import http.server
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import threading
import time


class Denied(ValueError):
    """Local refusal; do not include credentials, URLs or message contents."""


def require(condition):
    if not condition:
        raise Denied('IM_LINK_DENIED')


def ident(s):
    return isinstance(s, str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}', s))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def device_digest(token):
    return digest(token.encode('utf-8'))


def unique(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result)
        result[k] = v
    return result


def decode(data):
    return json.loads(data, object_pairs_hook=unique)


class Binding:
    def __init__(self, config, release):
        require(type(config) is dict and set(config) == set('release org employee im computer device_sha256 host ip port cert_sha256'.split()))
        require(all(isinstance(config[k], str) and re.fullmatch(r'[0-9a-f]{64}', config[k]) for k in ('release', 'device_sha256', 'cert_sha256')))
        require(digest(release) == config['release'])
        target = decode(release)['target']
        require(all(ident(config[k]) for k in ('org', 'employee', 'im', 'computer')))
        require((config['org'], config['employee'], config['im']) == (target['tenant'], target['employee'], target['im']))
        host = config['host']
        require(isinstance(host, str) and 0 < len(host) <= 253 and '.' in host and not host.replace('.', '').isdigit() and all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part) for part in host.split('.')))
        try:
            ip = ipaddress.IPv4Address(config['ip'])
        except ipaddress.AddressValueError:
            raise Denied('IM_LINK_ADDRESS') from None
        require(str(ip) == config['ip'] and not (ip.is_link_local or ip.is_loopback or ip.is_multicast or ip.is_reserved or ip.packed[0] == 0))
        require(type(config['port']) is int and 0 < config['port'] <= 65535)
        self.org, self.employee, self.computer = (config[k] for k in ('org', 'employee', 'computer'))
        self.host, self.ip, self.port = host, str(ip), config['port']
        self.device, self.pin = config['device_sha256'], config['cert_sha256']


def operation(employee, method, path, body):
    if method == 'GET' and body is None:
        if path == '/api/computers/me/agents':
            return 'assigned'
        if path == '/runtime/wake-stream':
            return 'stream'
    require(method == 'POST' and type(body) is dict)
    if path == '/api/agents/' + employee + '/runtime-token' and body == {}:
        return 'mint'
    if path == '/api/computers/heartbeat' and body == {'version': 'weyai-de-resident/1'}:
        return 'heartbeat'
    if path == '/runtime/context' and set(body) == {'conversationIds'}:
        rooms = body['conversationIds']
        require(type(rooms) is list and len(rooms) == 1 and ident(rooms[0]))
        return 'runtime'
    require(path == '/runtime/cli' and set(body) == {'argv'})
    a = body['argv']
    require(type(a) is list and all(isinstance(v, str) for v in a))
    if a in (['whoami', '--json'], ['participants', '--json']):
        return 'runtime'
    if len(a) == 3 and a[0] in ('messages', 'members') and ident(a[1]) and a[2] == '--json':
        return 'runtime'
    require(len(a) == 5 and a[0] == 'reply' and ident(a[1]) and a[3] == '--quote' and ident(a[4]))
    require(0 < len(a[2].encode()) <= 4096 and not a[2].startswith('-') and all(ord(c) >= 32 and ord(c) != 127 for c in a[2]))
    return 'runtime'


class Pinned(http.client.HTTPConnection):
    def __init__(self, binding, context, stream):
        super().__init__(binding.host, binding.port, timeout=12)
        self.binding, self.context, self.stream = binding, context, stream

    def connect(self):
        # No resolver, proxy env, CONNECT or second connection after verification.
        b = self.binding
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
            raw.settimeout(self.timeout)
            raw.connect((b.ip, b.port))
            tls = self.context.wrap_socket(raw, server_hostname=b.host)
        try:
            require(hmac.compare_digest(digest(tls.getpeercert(binary_form=True)), b.pin))
            tls.settimeout(45 if self.stream else self.timeout)
            self.sock = tls
        except BaseException:
            tls.close()
            raise


class Lease:
    """Admission uses only the hash of a token just minted by our pinned peer.
    Claims narrow that admission. Cumora still verifies signature and current
    assignment on every runtime call (and on its event stream).
    """
    def __init__(self, binding):
        self.b = binding
        self.lock = threading.Lock()
        self.current = ('', 0)

    def admit(self, kind, token):
        actual = device_digest(token)
        if kind in ('assigned', 'mint', 'heartbeat'):
            require(hmac.compare_digest(actual, self.b.device))
        else:
            with self.lock:
                registered, expires = self.current
            require(hmac.compare_digest(actual, registered) and time.time() < expires)

    def issued(self, data):
        token = data['token']
        require(isinstance(token, str) and len(token) <= 4096 and re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', token))
        head, body, _ = token.split('.')
        unpack = lambda s: decode(base64.urlsafe_b64decode(s + '=' * (-len(s) % 4)))
        c = unpack(body)
        require(unpack(head) == {'alg': 'HS256', 'typ': 'JWT'} and (c['companyId'], c['sub'], c['computerId'], c['scope']) == (self.b.org, self.b.employee, self.b.computer, 'agent-runner'))
        require(ident(c['assignmentId']) and type(c['exp']) is int and c['exp'] > time.time())
        with self.lock:
            self.current = (device_digest(token), c['exp'])
        return {'token': token}


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 12

    def log_message(self, *args):
        pass  # no request lines, headers, body or upstream error diagnostics

    def one_header(self, name):
        values = self.headers.get_all(name, [])
        require(len(values) == 1)
        return values[0]

    def send_json(self, code, raw):
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def relay(self):
        stream_started = False
        try:
            b = self.server.binding
            require(self.requestline == f'{self.command} {self.path} {self.request_version}')
            require(self.one_header('x-company-id') == b.org and 'Transfer-Encoding' not in self.headers and 'Expect' not in self.headers)
            m = re.fullmatch(r'Bearer ([A-Za-z0-9._-]{1,4096})', self.one_header('Authorization'))
            require(m)
            token = m[1]
            body = raw = None
            if self.command == 'POST':
                require(self.one_header('Content-Type') == 'application/json')
                size = self.one_header('Content-Length')
                require(re.fullmatch(r'[1-9][0-9]{0,4}', size) and int(size) <= 32768)
                raw = self.rfile.read(int(size))
                require(len(raw) == int(size))
                body = decode(raw)
            else:
                require('Content-Length' not in self.headers)
            kind = operation(b.employee, self.command, self.path, body)
            self.server.lease.admit(kind, token)
            # Re-encode validated JSON. No request header other than the bound
            # company, credential, and fixed content type crosses the boundary.
            raw = None if body is None else json.dumps(body, ensure_ascii=False).encode()
            headers = {'x-company-id': b.org, 'Authorization': 'Bearer ' + token}
            if raw is not None:
                headers['Content-Type'] = 'application/json'
        except (ValueError, RecursionError, OSError):
            self.send_json(403, b'{"error":"IM_LINK_DENIED"}')
            return
        conn = Pinned(b, self.server.context, kind == 'stream')
        try:
            conn.request(self.command, self.path, raw, headers)
            with conn.getresponse() as res:
                if res.status != 200:
                    code = res.status if res.status in (400, 401, 403, 404, 409, 429, 503) else 502
                    self.send_json(code, b'{"error":"IM_UPSTREAM_REFUSED"}')
                    return
                ct = res.getheader('Content-Type', '').split(';')[0].strip().lower()
                if kind == 'stream':
                    require(ct == 'text/event-stream')
                    stream_started = True
                    self.send_response(200)
                    self.send_header('Content-Type', ct)
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                    while line := res.readline(16385):
                        # A stream cannot outlive its issuing token at this link,
                        # even if a still-open upstream connection keeps yielding.
                        self.server.lease.admit(kind, token)
                        require(len(line) <= 16384 and line.endswith(b'\n'))
                        self.wfile.write(line)
                    return
                require(ct == 'application/json')
                data = res.read(1048577)
                require(len(data) <= 1048576)
                value = decode(data)
                if kind == 'mint':
                    data = json.dumps(self.server.lease.issued(value)).encode()
                elif kind == 'assigned':
                    require(isinstance(value, list) and len(value) == 1 and value[0]['id'] == b.employee)
                    data = json.dumps([{'id': b.employee}]).encode()
                elif kind == 'heartbeat':
                    require(value['ok'] is True)
                    data = b'{"ok":true}'
                self.send_json(200, data)
        except (ValueError, TypeError, KeyError, IndexError, RecursionError, OSError, http.client.HTTPException):
            if not stream_started:
                self.send_json(502, b'{"error":"IM_UPSTREAM_UNAVAILABLE"}')
        finally:
            conn.close()  # never replay a possibly committed reply

    do_POST = do_GET = relay


class Server(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass  # never send a stack trace containing requests to the journal

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def serve(listener, cfg, release, ca):
    require(listener.family == socket.AF_INET and listener.type == socket.SOCK_STREAM and listener.getsockname()[0] == '127.0.0.1' and listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN))
    b = Binding(cfg, release)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.hostname_checks_common_name = False
    context.load_verify_locations(cafile=ca)  # do not inherit system or proxy trust
    with Server(listener.getsockname(), Handler, bind_and_activate=False) as server:
        server.socket.close()
        server.socket = listener
        server.binding, server.context, server.lease = b, context, Lease(b)
        server.slots = threading.BoundedSemaphore(12)
        server.serve_forever()


def main():
    require(os.geteuid() != 0 and os.getenv('LISTEN_PID') == str(os.getpid()) and os.getenv('LISTEN_FDS') == '1')
    directory = Path(os.environ['CREDENTIALS_DIRECTORY'])
    with socket.socket(fileno=3) as listener:
        require(listener.getsockname() == ('127.0.0.1', 18443))
        serve(listener, decode((directory / 'binding').read_bytes()), (directory / 'release').read_bytes(), str(directory / 'ca'))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError):
        raise SystemExit('IM_LINK_START_REFUSED') from None
