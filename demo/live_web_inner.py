"""Trusted seat-side bridge. No Cumora bearer or real WS ticket crosses RPC.

Instantiate once inside people.company(); pass the full native_web message to
handle(); call close() at seat exit (e.g. ExitStack.callback(native.close)).
"""
import base64
from contextlib import closing
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import re
import secrets
import select
import socket
import struct
from urllib.parse import parse_qsl

ACTOR = 'A-backup'
COMPANY = 'A'
MAX_FRAME = 512 << 10
WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
ID = r'[A-Za-z0-9_-]{1,128}'
SESSION = re.compile(r'[a-f0-9]{32}')
CHAT_EVENTS = frozenset({'hello', 'message.new', 'message.delta', 'typing',
                         'participants.status', 'conversations.updated', 'workspace.membership'})


def ws_accept(key):
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode('ascii')).digest()).decode('ascii')


class Frames:
    """Bounded, uncompressed, single-frame text/control WS for native chat."""
    def __init__(self, sock, *, client):
        self.sock, self.client, self.buffer = sock, client, bytearray()

    def send(self, opcode, body=b''):
        size = len(body)
        if size > MAX_FRAME or (opcode >= 8 and size > 125):
            raise ValueError('frame size')
        ext = b''
        if size > 65535:
            marker, ext = 127, struct.pack('!Q', size)
        elif size > 125:
            marker, ext = 126, struct.pack('!H', size)
        else:
            marker = size
        if self.client:
            key = secrets.token_bytes(4)
            self.sock.sendall(bytes([128 | opcode, 128 | marker]) + ext + key +
                              bytes(value ^ key[i % 4] for i, value in enumerate(body)))
        else:
            self.sock.sendall(bytes([128 | opcode, marker]) + ext + body)

    def poll(self, wait):
        # At most one bounded socket read per call; never block seat stdin
        # waiting for a complete frame from a silent WS peer.
        if select.select([self.sock], [], [], wait)[0]:
            data = self.sock.recv(65536)
            if not data:
                raise EOFError
            self.buffer.extend(data)
        frames = []
        while len(frames) < 16 and len(self.buffer) >= 2:
            a, b = self.buffer[:2]
            opcode = a & 15
            if (a >> 4 != 8 or opcode not in (1, 8, 9, 10)
                    or bool(b & 128) == self.client):
                raise ValueError('unsupported frame')
            n, offset = b & 127, 2
            if n in (126, 127):
                offset = 4 if n == 126 else 10
                if len(self.buffer) < offset:
                    break
                n = int.from_bytes(self.buffer[2:offset], 'big')
                if n < (126 if offset == 4 else 65536):
                    raise ValueError('frame length')
            if n > MAX_FRAME or (opcode >= 8 and n > 125):
                raise ValueError('frame size')
            end = offset + (0 if self.client else 4) + n
            if len(self.buffer) < end:
                break
            body = bytes(self.buffer[end-n:end])
            if not self.client:
                key = self.buffer[offset:offset+4]
                body = bytes(value ^ key[i % 4] for i, value in enumerate(body))
            del self.buffer[:end]
            frames.append((opcode, body))
        if len(self.buffer) > MAX_FRAME + 65550:
            raise ValueError('frame buffer')
        return frames


def _error(status, label):
    return {'status': status, 'body': {'error': label}}


def _bounded(value):
    return len(json.dumps(value, ensure_ascii=True, allow_nan=False)) <= 2 << 20


class NativeWeb:
    def __init__(self, im):
        if type(im.port) is not int or not 0 < im.port < 65536:
            raise ValueError('invalid Cumora fixture port')
        self.im = im
        self.sockets = {}
        self.closed = False

    @property
    def room(self):
        return self.im.rooms.get(ACTOR)

    @property
    def visible_rooms(self):
        return {value for value in (self.room, getattr(self.im, 'group', None)) if isinstance(value, str)}

    def _member(self):
        # people._Company keeps the per-member tokens in _tokens. Also accept
        # the bound member string when the caller uses a narrower IM adapter.
        tokens = getattr(self.im, '_tokens', None)
        value = tokens.get(ACTOR) if isinstance(tokens, dict) else getattr(self.im, 'member', None)
        if not isinstance(value, str) or not value or value == getattr(self.im, 'owner', None):
            raise ValueError('member unavailable')
        return value

    def _safe(self, value):
        serialized = json.dumps(value, ensure_ascii=False, allow_nan=False)
        tokens = getattr(self.im, '_tokens', {})
        secrets_here = (self._member(), getattr(self.im, 'owner', None), *tokens.values())
        return all(not isinstance(s, str) or not s or s not in serialized for s in secrets_here)

    def _request(self, method, path, body=None):
        headers = {'Authorization': 'Bearer ' + self._member(), 'X-Company-Id': COMPANY}
        data = None
        if body is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8')
        with closing(HTTPConnection('127.0.0.1', self.im.port, timeout=5)) as conn:
            conn.request(method, path, data, headers)
            response = conn.getresponse()
            status = response.status
            if not 200 <= status < 300:
                # No redirects, cookies, or raw upstream error bodies.
                return (status if 400 <= status < 500 else 502), None
            raw = response.read((2 << 20) + 1)
            if len(raw) > 2 << 20:
                raise ValueError('response size')
            return status, json.loads(raw)

    @staticmethod
    def _ordinary(me):
        return (me['user']['id'] == ACTOR and me['user'].get('isAdmin') is not True
                and [(x['id'], x['role']) for x in me['companies']] == [(COMPANY, 'member')])

    def _allowed(self, method, path, query, body):
        if method == 'GET' and body is None and not query and path in (
                '/api/auth/me', '/api/participants', '/api/conversations', '/api/projects'):
            return True
        if method == 'POST' and not query and path == '/api/conversations/direct':
            return body == {'otherId': 'A-sales'}
        route = re.fullmatch(rf'/api/conversations/({ID})/(messages|read|typing)(?:/({ID})/replies)?', path)
        if not route:
            return False
        room, operation, thread = route.groups()
        if room not in self.visible_rooms:
            return False
        if method == 'GET' and operation == 'messages' and body is None:
            if not query:
                return True
            if thread:
                return False
            try:
                args = parse_qsl(query, strict_parsing=True, max_num_fields=2)
                keys = {key for key, _ in args}
                return len(keys) == len(args) and all(
                    key in ('limit', 'before') and re.fullmatch(r'[0-9]{1,15}', value)
                    and 0 < int(value) <= (100 if key == 'limit' else 2**53 - 1) for key, value in args)
            except ValueError:
                return False
        if method != 'POST' or query or thread or not isinstance(body, dict):
            return False
        if operation == 'read':
            return not body
        if room != self.room:
            return False
        if operation == 'typing':
            return set(body) == {'done'} and type(body['done']) is bool
        return (set(body) <= {'body', 'clientId', 'quotedMessageId'}
                and isinstance(body.get('body'), str) and 0 < len(body['body'].strip()) <= 800
                and all(k not in body or isinstance(body[k], str) and re.fullmatch(ID, body[k])
                        for k in ('clientId', 'quotedMessageId')))

    def _rest(self, method, target, body):
        if (method not in ('GET', 'POST') or not isinstance(target, str) or len(target) > 512
                or not re.fullmatch(r'/[A-Za-z0-9_./?&=\-]+', target)):
            return _error(404, 'NATIVE_ROUTE_DENIED')
        path, _, query = target.partition('?')
        if not self._allowed(method, path, query, body):
            return _error(404, 'NATIVE_ROUTE_DENIED')
        if body is not None and not self._safe(body):
            return _error(400, 'NATIVE_BODY_DENIED')
        status, result = self._request(method, target, body)
        if status >= 400:
            return _error(status, 'NATIVE_REQUEST_DENIED')
        if path == '/api/auth/me' and not self._ordinary(result):
            return _error(403, 'NATIVE_MEMBER_REQUIRED')
        if path == '/api/participants':
            # Read official participants but do not expose device/runtime config.
            allowed = {'id', 'kind', 'name', 'role', 'initial', 'avatarBg', 'avatarUrl', 'status',
                       'statusUpdatedAt', 'bio', 'departedAt'}
            result = [{k: v for k, v in row.items() if k in allowed} for row in result]
        if not self._safe(result) or not _bounded(result):
            return _error(502, 'NATIVE_RESPONSE_DENIED')
        return {'status': status, 'body': result}

    def _ws_open(self, sid):
        if len(self.sockets) >= 8 or sid in self.sockets:
            return _error(429, 'NATIVE_WS_LIMIT')
        status, me = self._request('GET', '/api/auth/me')
        if status != 200 or not self._ordinary(me):
            return _error(403, 'NATIVE_MEMBER_REQUIRED')
        status, data = self._request('POST', '/api/auth/ws-ticket')
        ticket = data.get('ticket') if status == 200 and isinstance(data, dict) else None
        if not isinstance(ticket, str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,192}', ticket) or ticket == self._member():
            return _error(502, 'NATIVE_WS_TICKET')
        sock = socket.create_connection(('127.0.0.1', self.im.port), timeout=4)
        try:
            key = base64.b64encode(secrets.token_bytes(16)).decode('ascii')
            # Only the upstream-native, one-use ticket is in this private
            # handshake. The URL exists neither in Windows nor in seat output.
            sock.sendall((f'GET /ws?t={ticket} HTTP/1.1\r\nHost: 127.0.0.1:{self.im.port}\r\n'
                          f'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n'
                          'Sec-WebSocket-Version: 13\r\n\r\n').encode('ascii'))
            handshake = bytearray()
            while b'\r\n\r\n' not in handshake:
                chunk = sock.recv(4096)
                if not chunk or len(handshake) >= 8192:
                    raise ValueError('invalid WS handshake')
                handshake.extend(chunk)
            response, remainder = bytes(handshake).split(b'\r\n\r\n', 1)
            lines = response.decode('ascii').split('\r\n')
            headers = dict((k.lower(), v.strip()) for k, v in (line.split(':', 1) for line in lines[1:]))
            if (not lines[0].startswith('HTTP/1.1 101 ') or headers.get('upgrade', '').lower() != 'websocket'
                    or headers.get('sec-websocket-accept') != ws_accept(key)):
                raise ValueError('invalid WS handshake')
            channel = Frames(sock, client=True)
            channel.buffer.extend(remainder)
            self.sockets[sid] = channel
        except BaseException:
            sock.close()
            raise
        return {'status': 101}

    def _ws_poll(self, sid):
        channel = self.sockets.get(sid)
        if channel is None:
            return {'status': 410}
        out = []
        for opcode, body in channel.poll(0):
            if opcode == 8:
                self._ws_close(sid)
                return {'status': 410}
            if opcode == 9:
                channel.send(10, body)
            if opcode != 1:
                continue
            event = json.loads(body)
            if (isinstance(event, dict) and event.get('type') in CHAT_EVENTS
                    and event.get('companyId', COMPANY) == COMPANY
                    and (event.get('conversationId') is None or event['conversationId'] in self.visible_rooms)
                    and self._safe(event)):
                out.append(base64.b64encode(body).decode('ascii'))
        # At most one 512 KiB frame + one 64 KiB read worth of data in a poll.
        return {'status': 200, 'frames': out}

    def _ws_close(self, sid):
        channel = self.sockets.pop(sid, None)
        if channel:
            channel.sock.close()
        return {'status': 200}

    def close(self):
        self.closed = True
        for sid in list(self.sockets):
            self._ws_close(sid)

    def handle(self, msg):
        if self.closed or getattr(self.im, '_active', True) is not True:
            return _error(410, 'NATIVE_SEAT_CLOSED')
        if type(msg) is not dict or msg.get('op', 'native_web') != 'native_web':
            return _error(400, 'NATIVE_BAD_RPC')
        action = msg.get('action')
        fields = set(msg) - {'op', 'action'}
        sid = msg.get('sid')
        try:
            if action == 'rest' and fields == {'method', 'target', 'body'}:
                return self._rest(msg['method'], msg['target'], msg['body'])
            if (action in ('ws_open', 'ws_poll', 'ws_close') and fields == {'sid'}
                    and isinstance(sid, str) and SESSION.fullmatch(sid)):
                if action == 'ws_open':
                    return self._ws_open(sid)
                if action == 'ws_poll':
                    return self._ws_poll(sid)
                return self._ws_close(sid)
        except (OSError, EOFError, HTTPException, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            if isinstance(sid, str):
                self._ws_close(sid)
            return _error(502, 'NATIVE_UPSTREAM_UNAVAILABLE')
        return _error(400, 'NATIVE_BAD_RPC')
