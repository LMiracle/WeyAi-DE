"""Owner-only extensions to the frozen Cumora loopback member gateway."""
import base64
from contextlib import contextmanager
import json
import re
import time

from sales_member import MemberRequest, entry, web

FILE_LIMIT = 2 * 1024 * 1024
FRAME_LIMIT = 3 * 1024 * 1024  # base64 plus bounded multipart and JSON overhead
DOWNLOAD = re.compile(r'/uploads/attachments/[a-f0-9]{32}\.[a-z0-9]{1,12}')
BOUNDARY = re.compile(r'multipart/form-data; *boundary=("?)([\w.-]{1,70})\1', re.ASCII)


class ResidentRequest(MemberRequest):
    def do_GET(self):
        if not DOWNLOAD.fullmatch(self.path):
            return super().do_GET()
        # Native <img>, links and fetch(url) send the session cookie but no bearer.
        if not (self._trusted() and self._has_cookie() and self._one('Sec-Fetch-Site') == 'same-origin'):
            return self._deny()
        reply = self.server.rpc('rest', method='GET', target=self.path, body=None)
        if reply['status'] != 200:
            return self._json_reply(reply)
        try:
            raw = base64.b64decode(reply['binary'], validate=True)
        except (KeyError, ValueError, TypeError):
            return self._deny(502)
        if len(raw) > FILE_LIMIT:
            return self._deny(502)
        mime = reply.get('mime')
        if not isinstance(mime, str) or not re.fullmatch(r'[\w.+-]+/[\w.+-]+', mime, re.ASCII):
            mime = 'application/octet-stream'
        self.download = mime not in ('image/png', 'image/jpeg', 'image/gif', 'image/webp', 'image/avif')
        self._reply(200, raw, mime)

    def end_headers(self):
        if getattr(self, 'download', False):
            self.send_header('Content-Disposition', 'attachment')
        super().end_headers()

    def _json_reply(self, reply):
        if not 200 <= reply['status'] <= 599 or 'body' not in reply:
            return self._deny(502)
        self._reply(reply['status'], reply['body'])

    def _api(self):
        if (self.command == 'POST' and self.path.startswith('/api/conversations/')
                and self.path.endswith('/messages') and self.path != self.server.dm_messages):
            return self._deny()
        if (self.command, self.path) != ('POST', '/api/uploads'):
            # Preserve the native JSON message (attachments, clientId and quotedMessageId).
            return super()._api()
        if (not self._has_cookie() or self._one('Authorization') != 'Bearer ' + web.MARKER
                or self._one('Sec-Fetch-Site') != 'same-origin'
                or (self.command == 'POST' and self._one('Origin') != self.server.origin)):
            return self._deny()
        if self.headers.get_all('Transfer-Encoding') or len(self.headers.get_all('Content-Length', [])) > 1:
            return self._deny(400)
        size = self._one('Content-Length') or '0'
        if not re.fullmatch('[0-9]{1,7}', size):
            return self._deny(413)
        n = int(size)

        mime = self._one('Content-Type') or ''
        match = BOUNDARY.fullmatch(mime)
        if not match and mime != 'application/json':
            return self._deny(415)
        if n > (FILE_LIMIT if match else 4 * ((FILE_LIMIT + 2) // 3)) + 4096:
            return self._deny(413)
        deadline = time.monotonic() + self.timeout
        raw = bytearray()
        try:
            while len(raw) < n:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return self._deny(400)
                self.connection.settimeout(remaining)
                chunk = self.rfile.read(n - len(raw))
                if not chunk:
                    return self._deny(400)
                raw.extend(chunk)
        finally:
            self.connection.settimeout(self.timeout)
        if match:
            # Single file part. Inspect framing only; pass original bytes, not MIME-decoded text.
            marker = b'--' + match[2].encode('ascii')
            headers, sep, data = raw.partition(b'\r\n\r\n')
            if data.endswith(b'\r\n'):
                data = data[:-2]
            end = b'\r\n' + marker + b'--'
            if (not sep or len(headers) > 4096 or not headers.startswith(marker + b'\r\n')
                    or not data.endswith(end) or raw.count(b'\r\n' + marker) != 1):
                return self._deny(400)
            if len(data) - len(end) > FILE_LIMIT:
                return self._deny(413)
            fields = dict(binary=base64.b64encode(raw).decode('ascii'), mime=mime, body=None)
        else:
            try:
                body = json.loads(raw.decode('utf-8'))
                if not isinstance(body, dict) or set(body) != {'name', 'mime', 'dataBase64'}:
                    return self._deny(400)
                if not all(isinstance(v, str) for v in body.values()) or len(body['name']) + len(body['mime']) > 1024:
                    return self._deny(400)
                if len(base64.b64decode(body['dataBase64'], validate=True)) > FILE_LIMIT:
                    return self._deny(413)
            except (ValueError, RecursionError):
                return self._deny(400)
            fields = dict(body=body)
        self._json_reply(self.server.rpc('rest', method='POST', target=self.path, **fields))


@contextmanager
def resident_entry(peer, room):
    with entry(peer, {}, 'A-backup') as srv:
        srv.dm_messages = '/api/conversations/' + room + '/messages'
        srv.RequestHandlerClass = ResidentRequest
        yield srv
