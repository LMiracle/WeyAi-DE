"""Windows loopback entry for the frozen Cumora Web UI.

    with web(seat, port=18463) as url:
        webbrowser.open(url)  # or paste the URL into Chrome/Edge

seat.call accepts full native_web messages. It can return the reply directly
or in the launch.Seat {ok: true, data: ...} envelope. The URL is not a secret.
"""
import base64
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
from pathlib import Path
import re
import secrets
import tarfile
import threading
import time

from live_web_inner import Frames, MAX_FRAME, ws_accept

EVIDENCE = Path(__file__).resolve().parent.parent / 'qa/evidence/t04-weekly-ui-20261208-122824'
ARCHIVE = EVIDENCE / 'official-ui-dist.tar.gz'
ARCHIVE_SHA = '200911e5faa70badd776852abb94fd024986268edf44683d46118a639b8f7c17'
# These public constants only keep the native frontend auth and WS adapters
# active. Neither is authorization; the independently checked cookie is.
MARKER = 'local-demo-member-marker'
WS_MARKER = 'local-demo-ws-marker'
COOKIE = 'weyai_native_session'
BOOT = f'''<!doctype html><meta charset="utf-8"><title>Cumora</title>
<script>
  localStorage.removeItem('cumora.serverUrl');
  localStorage.removeItem('cumora.devtools.enabled');
  localStorage.setItem('cumora.auth.token', {json.dumps(MARKER)});
  localStorage.setItem('cumora.auth.company', 'A');
  location.replace('/');
</script><noscript>This local Cumora Web entry requires JavaScript.</noscript>'''.encode('utf-8')


def _assets():
    raw = ARCHIVE.read_bytes()
    receipt = json.loads((EVIDENCE / 'build.json').read_bytes())
    if hashlib.sha256(raw).hexdigest() != ARCHIVE_SHA or receipt.get('archiveSha256') != ARCHIVE_SHA:
        raise RuntimeError('CUMORA_WEB_ARCHIVE_MISMATCH')
    assets = {}
    expected = {x['path']: (x['sha256'], x['bytes']) for x in receipt['files']}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        for item in archive:
            if item.isdir():
                continue
            name = item.name.removeprefix('dist/')
            if (not item.isfile() or item.name != 'dist/' + name or name not in expected or name in assets
                    or not re.fullmatch(r'[A-Za-z0-9_./-]+', name)
                    or not all(p and p not in ('.', '..') for p in name.split('/'))
                    or item.size != expected[name][1]):
                raise RuntimeError('CUMORA_WEB_ASSET_MISMATCH')
            data = archive.extractfile(item).read()
            if hashlib.sha256(data).hexdigest() != expected[name][0]:
                raise RuntimeError('CUMORA_WEB_ASSET_MISMATCH')
            assets[name] = data
    if assets.keys() != expected.keys() or 'index.html' not in assets:
        raise RuntimeError('CUMORA_WEB_ASSET_SET_MISMATCH')
    return assets


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False
    # server_close joins handlers before the parent can tear down the seat.
    daemon_threads = False
    request_queue_size = 32

    def __init__(self, port, seat, assets):
        self.seat, self.assets = seat, assets
        self.stopping = threading.Event()
        self.slots = threading.BoundedSemaphore(32)
        self.cookie = secrets.token_hex(32)
        super().__init__(('127.0.0.1', port), _Request)
        self.hostport = f'127.0.0.1:{self.server_port}'
        self.origin = 'http://' + self.hostport
        self.csp = ("default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                    f"connect-src {self.origin} ws://{self.hostport}; "
                    "img-src 'self' data: blob:; font-src 'self' data:; manifest-src 'self'; "
                    "object-src 'none'; frame-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def handle_error(self, request, address):
        # Never print URI, upstream exceptions, cookies or frames.
        pass

    def rpc(self, action, **fields):
        try:
            reply = self.seat.call({'op': 'native_web', 'action': action, **fields})
            if isinstance(reply, dict) and reply.get('ok') is True:
                reply = reply.get('data')
            if isinstance(reply, dict) and type(reply.get('status')) is int:
                return reply
        except Exception:
            pass
        return {'status': 503, 'body': {'error': 'NATIVE_SEAT_UNAVAILABLE'}}


class _Request(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    rbufsize = 0  # Don't consume WS bytes into an HTTP buffered reader.
    timeout = 5

    def log_message(self, *_):
        pass

    def _one(self, key):
        values = self.headers.get_all(key, [])
        return values[0] if len(values) == 1 else None

    def _has_cookie(self):
        raw = self._one('Cookie') or ''
        values = [v for pair in raw.split(';') for k, sep, v in [pair.strip().partition('=')]
                  if sep and k == COOKIE]
        return (len(values) == 1 and re.fullmatch(r'[a-f0-9]{64}', values[0]) is not None
                and secrets.compare_digest(values[0], self.server.cookie))

    def _reply(self, status, body, ctype='application/json; charset=utf-8', *, bootstrap=False):
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=True, allow_nan=False).encode('ascii')
        self.close_connection = True
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Connection', 'close')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', self.server.csp)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('X-DNS-Prefetch-Control', 'off')
        if bootstrap:
            self.send_header('Set-Cookie', f'{COOKIE}={self.server.cookie}; Path=/; HttpOnly; SameSite=Strict')
        self.end_headers()
        self.wfile.write(raw)

    def _deny(self, status=403):
        self._reply(status, {'error': 'LOCAL_WEB_DENIED'})

    def _trusted(self):
        parts = self.requestline.split()
        origin = self.headers.get_all('Origin', [])
        return (self.client_address[0] == '127.0.0.1' and self._one('Host') == self.server.hostport
                and len(parts) == 3 and parts[1] == self.path and self.path.startswith('/')
                and not self.path.startswith('//') and not self.server.stopping.is_set()
                and (not origin or origin == [self.server.origin])
                and self._one('Sec-Fetch-Site') not in ('same-site', 'cross-site'))

    def _api(self):
        if (not self._has_cookie() or self._one('Authorization') != 'Bearer ' + MARKER
                or self._one('Sec-Fetch-Site') != 'same-origin'
                or (self.command == 'POST' and self._one('Origin') != self.server.origin)):
            return self._deny()
        if (self.headers.get_all('Transfer-Encoding') or len(self.headers.get_all('Content-Length', [])) > 1):
            return self._deny(400)
        raw_size = self._one('Content-Length') or '0'
        if not re.fullmatch(r'[0-9]{1,5}', raw_size) or int(raw_size) > 16384:
            return self._deny(413)
        n = int(raw_size)
        body = None
        if self.command == 'POST':
            if self._one('Content-Type') != 'application/json':
                return self._deny(415)
            if n:
                try:
                    # A per-request deadline also bounds a partial body; the
                    # raw reader may return short when TCP splits the body.
                    deadline = time.monotonic() + self.timeout
                    raw = bytearray()
                    while len(raw) < n:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            return self._deny(400)
                        self.connection.settimeout(remaining)
                        chunk = self.rfile.read(n - len(raw))
                        if not chunk:
                            return self._deny(400)
                        raw.extend(chunk)
                    body = json.loads(raw.decode('utf-8'))
                    if not isinstance(body, dict):
                        return self._deny(400)
                except (ValueError, RecursionError):
                    return self._deny(400)
                finally:
                    self.connection.settimeout(self.timeout)
        elif n:
            return self._deny(400)
        if self.command == 'POST' and self.path == '/api/auth/ws-ticket' and body is None:
            return self._reply(200, {'ticket': WS_MARKER})
        reply = self.server.rpc('rest', method=self.command, target=self.path, body=body)
        if not (200 <= reply['status'] <= 599 and 'body' in reply):
            return self._deny(502)
        self._reply(reply['status'], reply['body'])

    def _ws(self):
        if (self.path != '/ws?t=' + WS_MARKER or self._one('Origin') != self.server.origin
                or not self._has_cookie() or (self._one('Upgrade') or '').lower() != 'websocket'
                or 'upgrade' not in {x.strip().lower() for x in (self._one('Connection') or '').split(',')}
                or self._one('Sec-WebSocket-Version') != '13'):
            return self._deny()
        key = self._one('Sec-WebSocket-Key') or ''
        if not re.fullmatch(r'[A-Za-z0-9+/]{22}==', key) or len(base64.b64decode(key)) != 16:
            return self._deny(400)
        sid = secrets.token_hex(16)
        result = self.server.rpc('ws_open', sid=sid)
        if result['status'] != 101:
            return self._deny(503)
        self.close_connection = True
        try:
            self.send_response(101)
            self.send_header('Upgrade', 'websocket')
            self.send_header('Connection', 'Upgrade')
            self.send_header('Sec-WebSocket-Accept', ws_accept(key))
            self.end_headers()
            channel = Frames(self.connection, client=False)
            while not self.server.stopping.is_set():
                if not self._forward_frames(channel, sid):
                    break
        except (OSError, EOFError, ValueError, TypeError):
            pass
        finally:
            self.server.rpc('ws_close', sid=sid)

    def _forward_frames(self, channel, sid):
        for opcode, body in channel.poll(.20):
            if opcode == 8:
                channel.send(8, body)
                return False
            if opcode == 9:
                channel.send(10, body)
            # Native chat sends via REST. Never forward document/application
            # frames or any browser bytes into the trusted upstream WS.
        result = self.server.rpc('ws_poll', sid=sid)
        if result['status'] != 200:
            channel.send(8, b'\x03\xf3')  # 1011, upstream lost
            return False
        frames = result.get('frames')
        if not isinstance(frames, list) or len(frames) > 16:
            return False
        for frame in frames:
            raw = base64.b64decode(frame, validate=True)
            if len(raw) > MAX_FRAME:
                return False
            channel.send(1, raw)
        return True

    def do_GET(self):
        if not self._trusted():
            return self._deny()
        if self.path == '/start':
            if (self._one('Sec-Fetch-Mode') != 'navigate' or self._one('Sec-Fetch-Dest') != 'document'
                    or self._one('Sec-Fetch-Site') not in ('none', 'same-origin')):
                return self._deny()
            return self._reply(200, BOOT, 'text/html; charset=utf-8', bootstrap=True)
        if self.path.startswith('/api/'):
            return self._api()
        if self.path.split('?', 1)[0] == '/ws':
            return self._ws()
        name = self.path[1:] if self.path != '/' else 'index.html'
        data = self.server.assets.get(name)
        if data is None:
            return self._deny(404)
        guessed = {'.js': 'text/javascript', '.webmanifest': 'application/manifest+json'}.get(Path(name).suffix)
        self._reply(200, data, guessed or mimetypes.guess_type(name)[0] or 'application/octet-stream')

    def do_POST(self):
        if not self._trusted() or not self.path.startswith('/api/'):
            return self._deny()
        return self._api()


@contextmanager
def web(seat, port=18463):
    """Serve only the official bundle and scoped chat APIs while this seat lives."""
    if port == 18461:
        raise ValueError('18461 is reserved for the original demo')
    with _Server(port, seat, _assets()) as server:
        loop = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .10}, daemon=True)
        loop.start()
        try:
            yield server.origin + '/start'
        finally:
            server.stopping.set()
            server.shutdown()
            loop.join()
