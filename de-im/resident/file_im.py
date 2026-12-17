"""Private Cumora v0.18.10 attachment bridge for the ordinary owner DM.

Only Cumora writes objects/messages. The guest has no public static mount:
resolve the key through authenticated history before opening local storage.
"""
import base64
from contextlib import closing
from email import policy
from email.parser import BytesHeaderParser
from http.client import HTTPConnection, HTTPException
import json
import mimetypes
import os
import re
import stat
from urllib.parse import urlencode

LIMIT = 2 << 20
EMPLOYEE = 'A-sales'
KEY = re.compile(r'attachments/([a-f0-9]{32})\.[a-z0-9]{1,12}')
ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
MIME = re.compile(r'[a-z]+/[a-z0-9.+-]{1,120}')


class _Denied(RuntimeError):
    def __init__(self, status):
        super().__init__('FILE_IM_DENIED')
        self.status = status


def _require(condition, status=403):
    if not condition:
        raise _Denied(status)


def _encode(raw):
    return base64.b64encode(raw).decode('ascii')


def _decode(data, limit=LIMIT):
    _require(isinstance(data, str) and data, 400)
    _require(len(data) <= 4 * ((limit + 2) // 3), 413)
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise _Denied(400) from None
    _require(len(raw) <= limit, 413)
    _require(_encode(raw) == data, 400)
    return raw


def _name(name):
    _require(isinstance(name, str) and name == name.strip() and name.isprintable()
             and 0 < len(name.encode('utf-16-le')) <= 400 and not name.startswith(('-', '.'))
             and not name.endswith('.') and not re.search(r'[\\/:*?"<>|]', name), 400)
    return name


def _multipart(q):
    mime = q['mime']
    _require(isinstance(mime, str) and re.fullmatch(r'multipart/form-data; *boundary=[\w.+-]{1,70}', mime, re.ASCII), 400)
    marker = b'--' + mime.partition('=')[2].encode('ascii')
    raw = _decode(q['binary'], LIMIT + 8192)
    headers, sep, data = raw.partition(b'\r\n\r\n')
    end = b'\r\n' + marker + b'--'
    data = data.removesuffix(b'\r\n')
    _require(sep and headers.startswith(marker+b'\r\n') and len(headers) <= 8192
             and data.endswith(end) and raw.count(b'\r\n'+marker) == 1, 400)
    part = BytesHeaderParser(policy=policy.default).parsebytes(headers[len(marker)+2:]+sep)
    _require(not part.defects and part.get_content_disposition() == 'form-data'
             and part.get_param('name', header='content-disposition') == 'file' and not part.get('Content-Transfer-Encoding'), 400)
    return dict(name=part.get_filename(), mime=part.get_content_type(), dataBase64=_encode(data[:-len(end)]))


def _validate(items):
    _require(type(items) is list and len(items) <= 16, 400)
    total = 0
    for a in items:
        _require(type(a) is dict and set(a) == {'url', 'key', 'name', 'mime', 'kind', 'size'}
                 and isinstance(a['key'], str) and KEY.fullmatch(a['key']) and a['url'] == '/uploads/'+a['key']
                 and isinstance(a['mime'], str) and MIME.fullmatch(a['mime']) and a['kind'] in ('img', 'file', 'pdf')
                 and type(a['size']) is int and a['size'] > 0, 400)
        _name(a['name'])
        total += a['size']
    _require(total <= LIMIT, 413)
    return items


class Files:
    def __init__(self, im, device, token, owner, endpoint, *, employee=EMPLOYEE):
        self.employee=employee
        self.im, self.device, self.token = im, device, token
        self.owner, self.endpoint, self.room = owner, endpoint, im.dm
        self.messages = '/api/conversations/'+self.room+'/messages'
        self.pending = {}

    def _auth(self):
        e = self.endpoint
        _require(self.im._active and not e.closed, 410)
        _require(self.room == self.im.dm == e.room and ID.fullmatch(self.room) and e.im.port == self.im.port
                 and e._member() == self.im._tokens[self.owner] != self.im.owner)
        status, me = e._request('GET', '/api/auth/me')
        _require(status == 200 and e._ordinary(me) and me['user']['id'] == self.owner)
        self.im._verify_room(self.room, 'direct', (self.owner, self.employee))

    def _history(self):
        # Native endpoint returns ascending pages, with exclusive before cursor.
        before = None
        for _ in range(100):
            path = self.messages+'?limit=100'+(f'&before={before}' if before else '')
            status, rows = self.endpoint._request('GET', path)
            _require(status == 200 and type(rows) is list and len(rows) <= 100, 502)
            for row in reversed(rows):
                _require(row['conversationId'] == self.room)
                if row['kind'] == 'text' and row['authorId'] in (self.owner, self.employee):
                    yield row
            if len(rows) < 100:
                return
            seq = rows[0]['sequence']
            _require(type(seq) is int and seq > 0 and (before is None or seq < before), 502)
            before = seq

    def _row(self, mid, author=None):
        _require(isinstance(mid, str) and ID.fullmatch(mid) and not mid.startswith('-'), 400)
        row = next((r for r in self._history() if r['id'] == mid), None)
        _require(row and (author is None or row['authorId'] == author))
        return row

    def _read(self, item):
        # Only immutable UUID leaves; reject symlinks, special files and hardlinks.
        _validate([item])
        flags = os.O_RDONLY | os.O_NOFOLLOW
        root = getattr(self.im,'resident_uploads',self.im._directory/'test/server/uploads')
        directory = os.open(root, flags | os.O_DIRECTORY)
        try:
            folder = os.open('attachments', flags | os.O_DIRECTORY, dir_fd=directory)
            try:
                fd = os.open(item['key'].split('/')[1], flags | os.O_NONBLOCK, dir_fd=folder)
            finally:
                os.close(folder)
        finally:
            os.close(directory)
        with os.fdopen(fd, 'rb') as f:
            info = os.fstat(fd)
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size == item['size'])
            raw = f.read(LIMIT+1)
            _require(len(raw) == item['size'])
            return _encode(raw)

    def _upload(self, body):
        _require(type(body) is dict and set(body) == {'name', 'mime', 'dataBase64'}, 400)
        _name(body['name'])
        _require(isinstance(body['mime'], str) and MIME.fullmatch(body['mime']), 400)
        raw = _decode(body['dataBase64'])
        _require(len(self.pending) < 64, 429)
        _require(self.endpoint._safe(body))
        status, a = self.endpoint._request('POST', '/api/uploads', body)
        _require(status == 200, status if status >= 400 else 502)
        _validate([a])
        _require(self.endpoint._safe(a) and a['name'] == body['name'] and a['mime'] == body['mime']
                 and a['size'] == len(raw) and self._read(a) == body['dataBase64'], 502)
        self.pending[a['key']] = dict(a)
        return dict(status=200, body=a)

    def _send(self, body):
        fields = set(body) & {'attachment', 'attachments'}
        _require(len(fields) == 1, 400)
        items = _validate(body['attachments'] if 'attachments' in body else [body['attachment']])
        _require(items and all(self.pending.get(a['key']) == a for a in items))
        text = body.get('body', '')
        _require(isinstance(text, str), 400)
        body['body'] = text.strip() or '[附件]'
        plain = {k: v for k, v in body.items() if k not in fields}
        _require(self.endpoint._allowed('POST', self.messages, '', plain) and self.endpoint._safe(body), 400)
        if 'quotedMessageId' in plain:
            self._row(plain['quotedMessageId'])
        status, result = self.endpoint._request('POST', self.messages, body)
        _require(status == 202 and self.endpoint._safe(result), status if status >= 400 else 502)
        row = self._row(result['id'], self.owner)
        # Cumora normalizes PDF kind from upload 'file' to persisted 'pdf'.
        expected = [dict(a, kind='pdf') if a['mime'] == 'application/pdf' else a for a in items]
        _require(row['body'] == plain['body'] and row['quotedMessageId'] == plain.get('quotedMessageId')
                 and row['attachments'] == expected, 409)
        for a in items:
            self.pending.pop(a['key'], None)
        return dict(status=202, body=result)

    def web(self, q):
        target, body, method = q.get('target'), q.get('body'), q.get('method')
        if not isinstance(target, str) or not (target.startswith(('/api/uploads', '/uploads/'))
                or method == 'POST' and type(body) is dict and {'attachment', 'attachments'} & set(body)):
            return None
        try:
            _require(q.get('op', 'native_web') == 'native_web' and q.get('action') == 'rest', 400)
            fields = set(q) - {'op', 'action', 'method', 'target', 'body'}
            if fields:
                _require(target == '/api/uploads' and method == 'POST' and body is None and fields == {'binary', 'mime'}, 400)
            self._auth()
            if method == 'POST' and target == '/api/uploads':
                return self._upload(_multipart(q) if fields else body)
            if method == 'POST' and target == self.messages:
                return self._send(body)
            if method == 'GET' and body is None:
                if target == '/api/uploads/capabilities':
                    status, caps = self.endpoint._request('GET', target)
                    _require(status == 200 and caps['mode'] == 'local' and self.endpoint._safe(caps), 502)
                    return dict(status=200, body=dict(caps, maxBytes=LIMIT))
                if target.startswith('/uploads/') and KEY.fullmatch(target[9:]):
                    for row in self._history():
                        for a in row['attachments']:
                            if a.get('url') == target:
                                return dict(status=200, binary=self._read(a), mime=a['mime'])
                    raise _Denied(403)
            raise _Denied(404)
        except _Denied as exc:
            status = exc.status
        except (OSError, HTTPException, RuntimeError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            status = 502
        return dict(status=status, body={'error': 'NATIVE_FILE_DENIED'})

    def _request(self, token, path, body=None):
        headers = {'Authorization': 'Bearer '+token, 'X-Company-Id': 'A', 'Content-Type': 'application/json'}
        with closing(HTTPConnection('127.0.0.1', self.im.port, timeout=10)) as conn:
            conn.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body), headers)
            with conn.getresponse() as res:
                if path.startswith('/runtime/attachment?'):
                    _require(res.status == 303)
                    return res.getheader('Location')  # never follow redirects
                _require(res.status == 200)
                raw = res.read(LIMIT+1)
                _require(len(raw) <= LIMIT, 502)
                return json.loads(raw)

    def _agent(self):
        agents = self._request(self.token, '/api/computers/me/agents')
        _require([a['id'] for a in agents] == [self.employee])
        jwt = self._request(self.token, '/api/agents/'+self.employee+'/runtime-token', {})['token']
        chunk = jwt.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(chunk+'='*(-len(chunk) % 4)))
        _require([claims.get(k) for k in ('sub', 'companyId', 'computerId', 'scope')] ==
                 [self.employee, 'A', self.device, 'agent-runner'] and claims.get('assignmentId'))
        return jwt

    def incoming(self, mid):
        self._auth()
        items = _validate(self._row(mid, self.owner)['attachments'])
        jwt = self._agent()
        result = []
        for item in items:
            query = urlencode(dict(key=item['key'], messageId=mid))
            _require(self._request(jwt, '/runtime/attachment?'+query) == item['url'])
            result.append(dict(id=item['key'].split('/')[1].split('.')[0], name=item['name'], data=self._read(item)))
        return result

    def deliver(self, mid, name, data):
        _name(name)
        _decode(data)
        _require('.' not in name or re.fullmatch(r'[A-Za-z0-9]{1,12}', name.rsplit('.', 1)[1]), 400)
        self._auth()
        self._row(mid, self.owner)
        jwt = self._agent()
        mime = mimetypes.guess_type(name)[0] or 'application/octet-stream'
        if mime not in ('image/png', 'image/jpeg', 'image/webp', 'image/gif', 'application/pdf') and not mime.startswith('application/vnd.'):
            mime = {'txt': 'text/plain', 'csv': 'text/csv', 'md': 'text/markdown', 'json': 'application/json',
                    'zip': 'application/zip'}.get(name.rsplit('.', 1)[-1].lower(), 'application/octet-stream')
        argv = ['reply', self.room, '--quote', mid, '--attach-bytes', name, '--bytes-b64', data, '--bytes-mime', mime]
        result = self._request(jwt, '/runtime/cli', {'argv': argv})
        _require(result.get('ok') is True and result.get('exitCode') == 0 and len(result['sideEffects']) == 1, 502)
        effect = result['sideEffects'][0]
        _require(all(effect.get(k) == v for k, v in dict(event='message.posted', command='reply', medium='chat',
                 companyId='A', conversationId=self.room, authorId=self.employee, quotedMessageId=mid, attachment=True).items()), 502)
        row = self._row(effect['messageId'], self.employee)
        _require(row['quotedMessageId'] == mid and len(row['attachments']) == 1, 502)
        item = row['attachments'][0]
        _require(item['name'] == name and self._read(item) == data, 502)
        return row['id']
