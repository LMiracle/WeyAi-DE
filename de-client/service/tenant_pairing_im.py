"""Fixed native IM routes for an already-approved target pairing attempt."""
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import re
import socket
from threading import Timer

from tenant_activation import canon, ident, unique_object


class PairError(ValueError):
    """A fixed diagnostic, never a remote payload or credential."""


def require(condition, code):
    if not condition:
        raise PairError(code)


def reject_constant(_value):
    raise ValueError('non-finite JSON')


def parse(data):
    return json.loads(data.decode('utf-8'), object_pairs_hook=unique_object, parse_constant=reject_constant)


def loopback_port(value, *, model=False):
    pattern = r'http://127\.0\.0\.1:([1-9][0-9]{0,4})' + ('/v1' if model else '')
    match = re.fullmatch(pattern, value) if type(value) is str else None
    require(match and int(match[1]) <= 65535, 'PAIR_APPROVAL')
    return int(match[1])


def device_token(value):
    return type(value) is str and re.fullmatch(r'[A-Za-z0-9_-]{43}', value)


def index(rows, code):
    require(type(rows) is list, code)
    result = {}
    for row in rows:
        require(type(row) is dict and ident(row.get('id')) and row['id'] not in result, code)
        result[row['id']] = row
    return result


def interrupt(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class NativePairing:
    def __init__(self, approval, manage, member):
        self.target = approval['target']
        self.workspace = self.target['workspace']
        self.employee = self.target['employee']
        self.owner = approval['owner']
        self.port = loopback_port(approval['im_base'])
        require(manage != member, 'PAIR_PRINCIPAL')
        self.manage, self.member = manage, member

    def _request(self, method, path, token, code, statuses=(200,), body=None):
        headers = {'Authorization': 'Bearer ' + token, 'X-Company-Id': self.workspace,
                   'Accept': 'application/json', 'Cache-Control': 'no-store', 'Connection': 'close'}
        data = None
        if body is not None:
            headers['Content-Type'] = 'application/json'
            data = canon(body)
        limit = 4 << 20
        try:
            # Literal loopback, no proxy, redirect handling or automatic retry. Use shutdown on
            # the connected socket to bound total header/body time, not just idle time per read.
            with closing(HTTPConnection('127.0.0.1', self.port, timeout=4)) as conn:
                conn.connect()
                timer = Timer(4, interrupt, (conn.sock,))
                timer.daemon = True
                timer.start()
                try:
                    conn.request(method, path, body=data, headers=headers)
                    with conn.getresponse() as response:
                        require(response.status in statuses and
                                response.headers.get_content_type() == 'application/json', code)
                        length = response.length
                        require(length is None or 0 < length <= limit, code)
                        wire = response.read(limit + 1)
                        require(0 < len(wire) <= limit and (length is None or len(wire) == length), code)
                        return response.status, parse(wire)
                finally:
                    timer.cancel()
        except (OSError, HTTPException, ValueError, RecursionError):
            raise PairError(code) from None

    def _get(self, path, token, code):
        return self._request('GET', path, token, code)[1]

    def _principal(self, token, roles):
        code = 'PAIR_PRINCIPAL'
        me = self._get('/api/auth/me', token, code)
        require(type(me) is dict and type(me.get('user')) is dict, code)
        user = me['user']
        memberships = index(me.get('companies'), code)
        require(set(memberships) == {self.workspace} and me.get('activeCompanyId') == self.workspace
                and memberships[self.workspace].get('role') in roles and user.get('isAdmin') is False
                and ident(user.get('id')) and user['id'] != self.employee, code)
        return user['id']

    def check_principals(self):
        manager = self._principal(self.manage, ('admin', 'owner'))
        self.check_recipient()
        require(manager != self.owner, 'PAIR_PRINCIPAL')

    def check_recipient(self):
        require(self._principal(self.member, ('member',)) == self.owner, 'PAIR_PRINCIPAL')

    def pair(self, request_id):
        code = 'PAIR_NATIVE_UNPROVEN'
        body = dict(request_id=request_id, host=self.target['host'], instance=self.target['instance'], owner=self.owner)
        _, ack = self._request('POST', f'/api/de/employees/{self.employee}/pair', self.manage, code, (201,), body)
        expected = dict(companyId=self.workspace, employeeId=self.employee, ownerId=self.owner,
                        instance=self.target['instance'], request_id=request_id)
        require(type(ack) is dict and set(ack) == set(expected) | {'computerId', 'deviceToken'}
                and all(ack[k] == v for k, v in expected.items()) and ident(ack['computerId'])
                and device_token(ack['deviceToken']) and ack['deviceToken'] not in (self.manage, self.member), code)
        return ack['computerId'], ack['deviceToken']

    def check_assignment(self, computer, token):
        code = 'PAIR_ASSIGNMENT'
        # The default daemon projection omits agents with a provider profile.
        agents = index(self._get('/api/computers/me/agents?providerProfiles=1', token, code), code)
        require(set(agents) == {self.employee}, code)
        people = index(self._get('/api/participants', self.member, code), code)
        require(all('computerId' in p and (p['computerId'] is None or ident(p['computerId'])) for p in people.values()), code)
        agent, human = people.get(self.employee, {}), people.get(self.owner, {})
        require({p['id'] for p in people.values() if p['computerId'] == computer} == {self.employee}
                and agent.get('kind') == 'agent' and human.get('kind') == 'human'
                and 'departedAt' in agent and agent['departedAt'] is None
                and 'departedAt' in human and human['departedAt'] is None, code)

    def direct(self):
        code = 'PAIR_ROOM_UNPROVEN'
        status, ack = self._request('POST', '/api/conversations/direct', self.member, code,
                                    (200, 201), {'otherId': self.employee})
        require(type(ack) is dict and set(ack) == {'id', 'created'}
                and ident(ack['id']) and ack['created'] is (status == 201), code)
        rooms = index(self._get('/api/conversations', self.member, code), code)
        room = rooms.get(ack['id'], {})
        members = room.get('members')
        require(room.get('kind') == 'direct' and type(members) is list and len(members) == 2
                and all(ident(member) for member in members) and set(members) == {self.owner, self.employee}, code)
        return ack['id']
