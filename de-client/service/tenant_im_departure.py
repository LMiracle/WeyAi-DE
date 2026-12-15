"""Targeted IM departure for a registered WeyAi-DE seat (Cumora v0.18.10).

Operator provisioning, under /etc/weyai-de/tenant-runtime:
* <key>.im-manage: raw native human session token for a dedicated workspace
  admin (owner also works). Do not use a platform admin, employee/device
  credential, or account with memberships in other workspaces.
* <key>.im-member: raw native session token for the ordinary (role=member)
  human recipient of the registered DM, also in that workspace only.
  Both files contain one base64url token, optionally followed by a newline.
  Cumora has no operation-scoped management token for these routes: the native
  grant is workspace admin/owner; the dedicated account and this fixed-route
  adapter narrow its use. Both sessions must remain valid throughout departure.
* workspace-<workspace>.im-retire.lock: empty operator-created lock file;
  its presence opts this workspace into serialized retirement. All three
  files must be root-owned 0600 regular files with one link. Do not replace
  the lock inode while in use. Keep the directory and ancestors root-managed.

Run in the same trusted private loopback namespace as the registered IM, with
no external interfaces. Upstream GET /api/computers also attempts a best-effort
npm daemon-version lookup; isolate Cumora itself so that fetch cannot egress.
During departure the operator must exclude other management writers (including
native UI/API, assignment, pairing, and rehire) and quiesce the pinned DM.
The workspace flock serializes cooperating brokers on this host only. Neither
native DELETE supports an expected assignment/version or a joint transaction:
pre/post reads cannot eliminate the race with non-cooperating writers. Do not
provision this adapter for an unserialized workspace. Local worker shutdown and
its durable attempt/reconcile fence remain the broker's responsibility. After
an unproved or ambiguous write, reconcile read-only; never rerun to repair it.

Wire contract: human Bearer + X-Company-Id, /api/auth/me for membership and
roles, /api/computers and /api/participants for placement, and the recipient's
/api/conversations and /api/conversations/:id/messages. Only DELETE
/api/computers/:id and /api/agents/:id are sent. Revoke needs its native OK
receipt and disappearance from the active-device roster; departure needs its
receipt and the same agent's positive tombstone. The departed DM is hidden
from the index; history is read by its original ID as the same member. Proof
covers the bounded registered DM's message IDs, text and quotes, not archival
retention or all conversations. No history or credentials are persisted/logged.
Source: pinned c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b, server/src/api/router.ts,
server/src/auth.ts and server/src/agents/computer/registry.ts.
"""

from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys
from threading import Lock


_BASE = Path('/etc/weyai-de/tenant-runtime')
_BINDING = ('target', 'revision', 'digest', 'computer', 'room')
_TARGET = {'tenant', 'workspace', 'employee', 'host', 'instance'}
_PAGE = 100
_MAX_PAGES = 20
_MAX_JSON = 8 << 20
_HANDLE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
_HEX = re.compile(r'[0-9a-f]{64}')
_TOKEN = re.compile(rb'[A-Za-z0-9_-]{43}(?:\r?\n)?')
_ORIGIN = re.compile(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})')


class DepartureError(RuntimeError):
    """A fixed diagnostic code, never a remote body or credential."""


def _require(predicate, code):
    if not predicate:
        raise DepartureError(code)


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _binding(value):
    _require(type(value) is dict and all(k in value for k in _BINDING), 'IM_BINDING')
    target = value['target']
    _require(type(target) is dict and target.keys() == _TARGET and all(
        _matches(_HANDLE, v) and len(v) <= 80 for v in target.values()
    ), 'IM_BINDING')
    _require(type(value['revision']) is int and value['revision'] > 0
             and _matches(_HEX, value['digest'])
             and all(_matches(_HANDLE, value[k]) for k in ('computer', 'room')), 'IM_BINDING')
    return {k: dict(target) if k == 'target' else value[k] for k in _BINDING}


def _private_network():
    _require(sys.platform == 'linux' and os.geteuid() == 0
             and {n for _, n in socket.if_nameindex()} == {'lo'}
             and os.readlink('/proc/self/ns/net') != os.readlink('/proc/1/ns/net'),
             'IM_PRIVATE_NETWORK_REQUIRED')


@contextmanager
def _directory(base):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(base.anchor, flags)
    try:
        for name in (*base.parts[1:], None):
            meta = os.fstat(fd)
            _require(stat.S_ISDIR(meta.st_mode) and meta.st_uid == 0 and not meta.st_mode & 0o022,
                     'IM_PROVISIONING')
            if name is not None:
                child = os.open(name, flags, dir_fd=fd)
                os.close(fd)
                fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _private_file(directory, name, minimum, maximum):
    # NONBLOCK prevents an unexpected FIFO from hanging open before fstat.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    fd = os.open(name, flags, dir_fd=directory)
    try:
        meta = os.fstat(fd)
        _require(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_nlink == 1
                 and stat.S_IMODE(meta.st_mode) == 0o600 and minimum <= meta.st_size <= maximum,
                 'IM_PROVISIONING')
        yield fd
    finally:
        os.close(fd)


def _session(directory, name):
    with _private_file(directory, name, 43, 45) as fd:
        value = os.read(fd, 46)
        _require(_TOKEN.fullmatch(value) is not None, 'IM_PROVISIONING')
        return value.rstrip(b'\r\n').decode('ascii')


@contextmanager
def _provisioned(base, key, workspace):
    with ExitStack() as stack:
        try:
            _private_network()
            import fcntl
            directory = stack.enter_context(_directory(base))
            lock = stack.enter_context(_private_file(directory, f'workspace-{workspace}.im-retire.lock', 0, 0))
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise DepartureError('IM_WORKSPACE_BUSY') from None
            manage = _session(directory, key + '.im-manage')
            member = _session(directory, key + '.im-member')
        except OSError:
            raise DepartureError('IM_PROVISIONING') from None
        yield manage, member


def _json_object(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError
        result[k] = v
    return result


def _nonfinite(_):
    raise ValueError


def _stamp(value):
    if type(value) is str and len(value) <= 40 and 'T' in value:
        try:
            result = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if result.tzinfo is not None:
                return result
        except ValueError:
            pass
    return None


def _unique_rows(rows, code):
    _require(type(rows) is list, code)
    indexed = {}
    for row in rows:
        _require(type(row) is dict and _matches(_HANDLE, row.get('id')) and row['id'] not in indexed, code)
        indexed[row['id']] = row
    return indexed


def _text_hash(value):
    _require(type(value) is str, 'IM_HISTORY')
    try:
        return sha256(value.encode('utf-8')).digest()
    except UnicodeError:
        raise DepartureError('IM_HISTORY') from None


class CumoraDeparture:
    """Fixed-route HTTP adapter; the factory adds the Linux provisioning gate."""

    def __init__(self, cfg):
        self._binding = _binding(cfg)
        target = self._binding['target']
        self._workspace, self._employee = target['workspace'], target['employee']
        self._computer, self._room = self._binding['computer'], self._binding['room']
        origin = cfg.get('im_base')
        match = _ORIGIN.fullmatch(origin) if type(origin) is str else None
        _require(match and int(match[1]) <= 65535, 'IM_ENDPOINT')
        self._port = int(match[1])
        self._once = Lock()
        self._spent = False

    def _request(self, method, path, token, error):
        # No redirects, proxy, alternative credential, or retry, even on a lost response.
        headers = {'Authorization': 'Bearer ' + token, 'X-Company-Id': self._workspace,
                   'Accept': 'application/json', 'Cache-Control': 'no-cache, no-store'}
        try:
            with closing(HTTPConnection('127.0.0.1', self._port, timeout=5)) as conn:
                conn.request(method, path, headers=headers)
                with conn.getresponse() as response:
                    _require(response.status == 200 and response.headers.get_content_type() == 'application/json', error)
                    length = response.length
                    _require(length is None or 0 < length <= _MAX_JSON, error)
                    body = response.read(_MAX_JSON + 1)
                    _require(0 < len(body) <= _MAX_JSON and (length is None or len(body) == length), error)
                    return json.loads(body.decode('utf-8'), object_pairs_hook=_json_object,
                                      parse_constant=_nonfinite)
        except (OSError, HTTPException, ValueError, RecursionError):
            pass
        raise DepartureError(error)

    def _get(self, path, token):
        return self._request('GET', path, token, 'IM_READ_UNAVAILABLE')

    def _principal(self, token, roles):
        info = self._get('/api/auth/me', token)
        _require(type(info) is dict and type(info.get('user')) is dict, 'IM_PRINCIPAL')
        user = info['user']
        memberships = _unique_rows(info.get('companies'), 'IM_PRINCIPAL')
        _require(set(memberships) == {self._workspace}
                 and memberships[self._workspace].get('role') in roles
                 and info.get('activeCompanyId') == self._workspace
                 and _matches(_HANDLE, user.get('id')) and user['id'] != self._employee
                 and user.get('isAdmin') is False, 'IM_PRINCIPAL')
        return user['id']

    def _computers(self, manage):
        rows = _unique_rows(self._get('/api/computers', manage), 'IM_DEVICE')
        _require(all(row.get('company_id') == self._workspace and 'revoked_at' in row
                     and row['revoked_at'] is None for row in rows.values()), 'IM_DEVICE')
        return rows

    def _live_device(self, manage):
        row = self._computers(manage).get(self._computer, {})
        seen = _stamp(row.get('last_seen_at'))
        age = (datetime.now(timezone.utc) - seen).total_seconds() if seen is not None else None
        # Native COMPUTER_STALE_MS is 90 seconds. A still-live lease is not
        # proof of a local process; the broker separately fences/stops it.
        _require(row.get('kind') in ('local', 'vps') and row.get('status') in ('online', 'busy')
                 and _stamp(row.get('paired_at')) is not None and age is not None and -5 <= age <= 90,
                 'IM_DEVICE')

    def _people(self, member):
        rows = _unique_rows(self._get('/api/participants', member), 'IM_ASSIGNMENT')
        _require(all(row.get('kind') in ('human', 'agent') and 'computerId' in row
                     and (row['computerId'] is None or _matches(_HANDLE, row['computerId']))
                     and 'departedAt' in row and (row['departedAt'] is None or _stamp(row['departedAt']))
                     for row in rows.values()), 'IM_ASSIGNMENT')
        return rows

    def _assignment(self, member, recipient, *, departed=False):
        rows = self._people(member)
        agent = rows.get(self._employee, {})
        human = rows.get(recipient, {})
        _require(human.get('kind') == 'human' and human['departedAt'] is None, 'IM_ROOM')
        _require(agent.get('kind') == 'agent'
                 and [r['id'] for r in rows.values() if r['computerId'] == self._computer] == [self._employee]
                 and (agent['departedAt'] is not None) == departed,
                 'IM_DEPART_UNPROVEN' if departed else 'IM_ASSIGNMENT')

    def _recipient_room(self, member, recipient):
        rooms = _unique_rows(self._get('/api/conversations', member), 'IM_ROOM')
        room = rooms.get(self._room, {})
        members = room.get('members')
        _require(room.get('kind') == 'direct' and type(members) is list and len(members) == 2
                 and all(_matches(_HANDLE, v) for v in members)
                 and set(members) == {self._employee, recipient}, 'IM_ROOM')

    def _history(self, member):
        snapshot = {}
        before = 1 << 31  # native m.sequence is a PostgreSQL integer
        next_query = ''
        for _ in range(_MAX_PAGES):
            page = self._get(f'/api/conversations/{self._room}/messages?limit={_PAGE}' + next_query, member)
            _require(type(page) is list and len(page) <= _PAGE, 'IM_HISTORY')
            previous = 0
            for row in page:
                _require(type(row) is dict and _matches(_HANDLE, row.get('id')) and row['id'] not in snapshot
                         and row.get('conversationId') == self._room and _matches(_HANDLE, row.get('authorId'))
                         and _matches(_HANDLE, row.get('kind')) and type(row.get('sequence')) is int
                         and previous < row['sequence'] < before and 'quotedMessageId' in row and 'quoted' in row,
                         'IM_HISTORY')
                previous = row['sequence']
                qid, quoted = row['quotedMessageId'], row['quoted']
                quote = None
                if qid is None:
                    _require(quoted is None, 'IM_HISTORY')
                else:
                    _require(_matches(_HANDLE, qid) and type(quoted) is dict and quoted.get('id') == qid
                             and type(quoted.get('sequence')) is int and 0 < quoted['sequence'] < previous
                             and _matches(_HANDLE, quoted.get('authorId')) and _matches(_HANDLE, quoted.get('kind')),
                             'IM_HISTORY')
                    quote = (qid, quoted['sequence'], quoted['authorId'], quoted['kind'], _text_hash(quoted.get('body')))
                snapshot[row['id']] = (previous, row['authorId'], row['kind'], _text_hash(row.get('body')), quote)
            if len(page) < _PAGE:
                _require(all(q is None or (q[0] in snapshot and snapshot[q[0]][:3] == q[1:4])
                             for _, _, _, _, q in snapshot.values()), 'IM_HISTORY')
                return snapshot
            before = page[0]['sequence']
            next_query = f'&before={before}'
        raise DepartureError('IM_HISTORY_LIMIT')

    def retire(self, binding, manage, member):
        """Use only behind caller-owned provisioning/serialization and a durable attempt fence."""
        _require(_binding(binding) == self._binding and binding.keys() == self._binding.keys(), 'IM_BINDING')
        _require(type(manage) is str and type(member) is str and manage != member, 'IM_PRINCIPAL')
        _require(self._once.acquire(blocking=False), 'IM_WORKSPACE_BUSY')
        try:
            _require(not self._spent, 'IM_RETIRE_USED')
            operator = self._principal(manage, ('admin', 'owner'))
            recipient = self._principal(member, ('member',))
            _require(operator != recipient, 'IM_PRINCIPAL')
            self._recipient_room(member, recipient)
            before = self._history(member)
            self._live_device(manage)
            self._assignment(member, recipient)

            self._spent = True  # Set before sending any mutation, not after the reply.
            ack = self._request('DELETE', f'/api/computers/{self._computer}', manage, 'IM_REVOKE_UNKNOWN')
            _require(type(ack) is dict and ack.get('ok') is True, 'IM_REVOKE_UNKNOWN')
            _require(self._computer not in self._computers(manage), 'IM_REVOKE_UNPROVEN')
            _require(self._principal(member, ('member',)) == recipient, 'IM_PRINCIPAL')
            self._recipient_room(member, recipient)
            self._assignment(member, recipient)

            ack = self._request('DELETE', f'/api/agents/{self._employee}', manage, 'IM_DEPART_UNKNOWN')
            _require(type(ack) is dict and ack.get('ok') is True and _stamp(ack.get('departedAt')) is not None,
                     'IM_DEPART_UNKNOWN')
            # The ACK uses the application's clock, the tombstone uses database NOW().
            # The timestamp strings are not an equality token.
            _require(self._principal(member, ('member',)) == recipient, 'IM_PRINCIPAL')
            self._assignment(member, recipient, departed=True)
            _require(self._computer not in self._computers(manage), 'IM_REVOKE_UNPROVEN')
            _require(self._history(member) == before, 'IM_HISTORY_CHANGED')
            return dict(device_revoked=True, employee_departed=True, history_preserved=True)
        finally:
            self._once.release()


def make_im_departure(cfg, base, key):
    """Return a callable accepting exactly the registered broker binding."""
    adapter = CumoraDeparture(cfg)
    target = adapter._binding['target']
    expected = sha256(json.dumps([target['tenant'], target['employee']],
                                 separators=(',', ':')).encode()).hexdigest()
    _require(base == _BASE and key == expected, 'IM_REGISTRATION')

    def depart(binding):
        _require(_binding(binding) == adapter._binding and binding.keys() == adapter._binding.keys(), 'IM_BINDING')
        with _provisioned(base, key, target['workspace']) as (manage, member):
            return adapter.retire(binding, manage, member)

    return depart
