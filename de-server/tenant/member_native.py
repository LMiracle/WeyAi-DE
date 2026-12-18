"""Opt-in client gateway. Only the restricted DE member listener accepts api proofs."""
import os
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path
import re
import select
from urllib.parse import unquote, urlsplit

IM = ('im', 8090)
WEB_ROOT = Path('/opt/de-web')
METHODS = ('GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD')
REQUEST = ('Accept', 'Content-Type', 'X-Company-Id', 'Range', 'If-None-Match', 'If-Range')
RESPONSE = ('Content-Type', 'Content-Disposition', 'Content-Range', 'Accept-Ranges', 'ETag', 'Retry-After')
SSO = ('/sso/start', '/sso/complete', '/sso/poll', '/sso/logout')
TYPES = {'.html':'text/html; charset=utf-8', '.js':'text/javascript', '.mjs':'text/javascript',
         '.css':'text/css', '.json':'application/json', '.svg':'image/svg+xml', '.png':'image/png',
         '.ico':'image/x-icon', '.jpg':'image/jpeg', '.jpeg':'image/jpeg', '.webp':'image/webp',
         '.woff2':'font/woff2', '.woff':'font/woff', '.ttf':'font/ttf', '.wasm':'application/wasm',
         '.webmanifest':'application/manifest+json', '.mp3':'audio/mpeg', '.wav':'audio/wav'}


def clean_path(path):
    # Never let URL normalization move a signed request outside /api/.
    return all(part not in ('.', '..') and not re.search(r'[/\\%:\x00-\x1f\x7f]', part)
               for part in map(unquote, path.split('/')))


def native_handler(base, broker, origin):
    if not re.fullmatch(r'(?:https://[a-zA-Z0-9.-]+|http://(?:127\.0\.0\.1|localhost|\[::1\]))(?::[0-9]+)?', origin):
        raise ValueError('DE_IM_NATIVE_ORIGIN')
    urlsplit(origin).port  # reject out-of-range ports at startup
    origins = (origin, 'app://weyai-im')

    class Native(base):
        def sso_origin_allowed(self):
            values = self.headers.get_all('Origin', [])
            return not values or (len(values) == 1 and values[0] in origins)

        def end_headers(self):
            if self.path.startswith('/api/') or self.path in SSO:
                self.send_header('Vary', 'Origin')
                if 'Origin' in self.headers and self.sso_origin_allowed():
                    self.send_header('Access-Control-Allow-Origin', self.headers['Origin'])
                    self.send_header('Access-Control-Expose-Headers', ', '.join(RESPONSE))
            super().end_headers()

        def do_OPTIONS(self):
            if self.path in SSO:
                methods, fields = ('POST',), ('Authorization', 'Content-Type')
            elif self.path.startswith('/api/') and clean_path(self.path.partition('?')[0]):
                methods, fields = METHODS, ('Authorization', *REQUEST)
            else:
                return self.send_error(404)
            requested = {x.strip().lower() for line in self.headers.get_all('Access-Control-Request-Headers', [])
                         for x in line.split(',')}
            if ('Origin' not in self.headers or not self.sso_origin_allowed() or
                    self.headers.get('Access-Control-Request-Method') not in methods or
                    not requested.issubset(map(str.lower, fields))):
                return self.send_error(403)
            self.send_response(204)
            self.send_header('Access-Control-Allow-Methods', ', '.join(methods))
            self.send_header('Access-Control-Allow-Headers', ', '.join(fields))
            self.end_headers()

        def dispatch(self):
            path = self.path.partition('?')[0]
            if path.startswith('/api/') or path == '/ws' or self.path in SSO:
                if not self.sso_origin_allowed():
                    return self.result(403, {'error':'ORIGIN'})
                if not clean_path(path) or '#' in self.path:
                    return self.send_error(400)
                if 'Transfer-Encoding' in self.headers or any(len(self.headers.get_all(k, [])) > 1
                        for k in ('Content-Length', 'Authorization', *REQUEST)):
                    return self.send_error(400)
                if path == '/ws':
                    return self.websocket()
                if path.startswith('/api/'):
                    return self.api()
            if self.command == 'POST':
                return super().do_POST()
            if self.command == 'GET' and (self.path == '/health' or path.startswith('/sso/')):
                return super().do_GET()
            if self.command in ('GET', 'HEAD') and not path.startswith('/member/'):
                return self.static(path)
            self.send_error(404)

        do_GET = do_POST = do_HEAD = do_PATCH = do_PUT = do_DELETE = dispatch

        def reply(self, status, headers, data, length=None):
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            if status not in (204, 304):
                self.send_header('Content-Length', str(len(data) if length is None else length))
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(data)

        def static(self, path):
            if not path.startswith('/') or not clean_path(path):
                return self.send_error(404)
            file = (WEB_ROOT / (unquote(path[1:]) or 'index.html')).resolve()
            if not file.is_relative_to(WEB_ROOT.resolve()) or file.suffix not in TYPES or not file.is_file():
                return self.send_error(404)
            self.reply(200, {'Content-Type':TYPES[file.suffix]}, file.read_bytes())

        def api(self):
            size = self.headers.get('Content-Length', '0')
            if not re.fullmatch('[0-9]{1,8}', size) or int(size) > 8_000_000:
                return self.send_error(413)
            if self.command in ('GET', 'HEAD') and int(size):
                return self.send_error(400)
            if len(os.getenv('DE_IM_SIGNING_KEY', '')) < 32:
                return self.result(503, {'error':'SSO_DISABLED'})
            try:
                auth = broker.authorize(self.headers.get('Authorization', ''), 'api')
            except ValueError:
                return self.result(401, {'error':'UNAUTHORIZED'})
            headers = {k:self.headers[k] for k in REQUEST if k in self.headers}
            headers['Authorization'] = auth
            try:
                data = self.rfile.read(int(size)) if int(size) else None
                if data is not None and len(data) != int(size):
                    return self.send_error(400)
                with closing(HTTPConnection(*IM, timeout=25)) as conn:
                    conn.request(self.command, self.path, data, headers)
                    with conn.getresponse() as res:
                        body = res.read(12_000_001)
                        if (len(body) > 12_000_000 or res.status < 200 or
                                res.length not in (None, 0)):
                            return self.send_error(502)
                        response = {k:res.getheader(k) for k in RESPONSE if k in res.headers}
                        length = res.getheader('Content-Length') if self.command == 'HEAD' else None
            except (OSError, HTTPException, ValueError):
                return self.send_error(502)
            self.reply(res.status, response, body, length)

        def websocket(self):
            key = self.headers.get('Sec-WebSocket-Key','')
            if (self.command != 'GET' or not re.fullmatch(r'/ws\?t=[a-zA-Z0-9_.~-]+', self.path)
                    or 'Content-Length' in self.headers or self.headers.get('Upgrade','').lower() != 'websocket'
                    or 'upgrade' not in self.headers.get('Connection','').lower().replace(' ', '').split(',')
                    or self.headers.get('Sec-WebSocket-Version') != '13'
                    or not re.fullmatch(r'[A-Za-z0-9+/]{22}==', key)):
                return self.send_error(400)
            headers = {'Connection':'Upgrade', 'Upgrade':'websocket', 'Sec-WebSocket-Version':'13',
                       'Sec-WebSocket-Key':key}
            if 'Origin' in self.headers:
                headers['Origin'] = self.headers['Origin']
            self.close_connection = True
            upgraded = False
            try:
                with closing(HTTPConnection(*IM, timeout=12)) as conn:
                    conn.request('GET', self.path, headers=headers)
                    peer = conn.sock
                    with conn.getresponse() as res:
                        if res.status != 101:
                            return self.send_error(res.status if 400 <= res.status < 600 else 502)
                        if res.getheader('Upgrade', '').lower() != 'websocket' or not res.getheader('Sec-WebSocket-Accept'):
                            return self.send_error(502)
                        upgraded = True
                        self.protocol_version = 'HTTP/1.1'
                        self.send_response(101)
                        self.send_header('Connection', 'Upgrade')
                        self.send_header('Upgrade', 'websocket')
                        self.send_header('Sec-WebSocket-Accept', res.getheader('Sec-WebSocket-Accept'))
                        self.end_headers()
                        # HTTPResponse can buffer the first frame alongside the 101.
                        relay(self.connection, peer, res.fp)
            except (OSError, HTTPException, ValueError):
                if not upgraded:
                    self.send_error(502)

    return Native


def relay(client, peer, stream):
    while True:
        peer.setblocking(False)
        try:
            pending = stream.peek(1)
        finally:
            peer.settimeout(12)
        ready = [peer] if pending else select.select([client, peer], [], [], 180)[0]
        if not ready:
            return
        for source in ready:
            data = stream.read1(65536) if source is peer else client.recv(65536)
            if not data:
                return
            (client if source is peer else peer).sendall(data)
