"""Private fixed-mode Docker IM departure stage; no Docker or provisioning authority."""
from contextlib import ExitStack, contextmanager
from datetime import datetime
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import resource
import signal
import socket
import stat
import sys
import time

# -I does not add the script directory. This directory belongs to the pinned image.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from tenant_im_departure import CumoraDeparture, DepartureError

TARGET = {'tenant', 'workspace', 'employee', 'host', 'instance'}
DEPLOYMENT = TARGET | {'revision', 'digest', 'computer', 'room'}
SNAPSHOT = {'deployment', 'container_id', 'image_id', 'generation', 'resources_sha256'}
TICKET = {'format', 'snapshot', 'request_id', 'grant_id', 'expires'}
ACTION = 'de-docker-retire/1'
STATUS = 'de-docker-retire-status/1'
INSPECT = 'de-docker-retire-inspect/1'
PROOF = 'de-docker-im-stopped/1'
PROOF_KEYS = {'format', 'snapshot_sha256', 'grant_id', 'request_id', 'engine_id', 'container_id', 'image_id',
              'generation', 'resources_sha256', 'started_at', 'finished_at', 'relay_id', 'relay_started_at',
              'worker_state', 'native_fence', 'native_fence_sha256', 'expires'}
GRANT_KEYS = {'format', 'snapshot_sha256', 'grant_id', 'public', 'executor_public', 'owner', 'manager',
              'engine_id', 'relay_id', 'relay_started_at', 'sessions_sha256'}
CHECKS = ('agent_stopped', 'device_revoked', 'employee_departed', 'history_preserved', 'workspace_removed', 'install_removed')
IM_BASE = 'http://127.0.0.1:18443'
MODEL_BASE = 'http://127.0.0.1:18444/v1'
LIMIT = 8192


class Refusal(ValueError):
    """Fixed private failure code."""


def need(ok, code):
    if not ok:
        raise Refusal(code)


def matches(pattern, value):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def hexstr(value, width):
    return matches('[0-9a-f]{%d}' % width, value)


def ident(value):
    return matches(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', value)


def shape(obj, keys):
    return type(obj) is dict and obj.keys() == keys


def canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def pin(raw):
    return sha256(raw).hexdigest()


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs), 'FORMAT')
    return obj


def reject_constant(_):
    raise Refusal('FORMAT')


def decode(raw):
    try:
        need(0 < len(raw) <= LIMIT, 'FORMAT')
        return json.loads(raw.decode('utf-8'), object_pairs_hook=unique, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise Refusal('FORMAT') from None


def checked_snapshot(s):
    need(shape(s, SNAPSHOT) and shape(s['deployment'], DEPLOYMENT), 'SNAPSHOT')
    d = s['deployment']
    need(all(ident(d[k]) for k in TARGET | {'computer', 'room'}) and type(d['revision']) is int and
         0 < d['revision'] < 2**53 and hexstr(d['digest'], 64) and hexstr(s['container_id'], 64) and
         matches('sha256:[0-9a-f]{64}', s['image_id']) and hexstr(s['generation'], 32) and
         hexstr(s['resources_sha256'], 64), 'SNAPSHOT')
    return pin(canon(s))


def fresh(exp, now, code):
    need(type(exp) is int and now < exp <= now + 90, code)


def signed(obj, sig, public, error):
    need(hexstr(sig, 128) and hexstr(public, 64), error)
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(bytes.fromhex(sig), canon(obj))
    except (InvalidSignature, ValueError):
        raise Refusal(error) from None


def verify_ticket(frame, grant, mode, now):
    need(shape(frame, {'ticket', 'signature'}), 'FORMAT')
    ticket = frame['ticket']
    need(shape(ticket, TICKET) and ticket['format'] == {'execute': ACTION, 'status': STATUS, 'inspect-native': INSPECT}[mode] and
         hexstr(ticket['request_id'], 32) and hexstr(ticket['grant_id'], 32) and
         ticket['grant_id'] == grant['grant_id'], 'TICKET_BINDING')
    need(checked_snapshot(ticket['snapshot']) == grant['snapshot_sha256'], 'TICKET_BINDING')
    fresh(ticket['expires'], now, 'TICKET_EXPIRED')
    signed(ticket, frame['signature'], grant['public'], 'TICKET_SIGNATURE')
    return ticket


def docker_stamp(s, code):
    need(matches(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z', s), code)
    # Preserve nanosecond precision when ordering the Docker facts.
    seconds, _, fraction = s[:-1].partition('.')
    try:
        value = datetime.fromisoformat(seconds + '+00:00')
        need(value.year > 1, code)
        return value, fraction.ljust(9, '0')
    except ValueError:
        raise Refusal(code) from None


def verify_stop(frame, ticket, grant, now):
    code = 'STOP_PROOF'
    need(shape(frame, {'proof', 'signature'}) and shape(frame['proof'], PROOF_KEYS), code)
    p = frame['proof']
    s = ticket['snapshot']
    need(p['format'] == PROOF and all(p[k] == grant[k] for k in
         ('snapshot_sha256', 'grant_id', 'engine_id', 'relay_id', 'relay_started_at')) and
         all(p[k] == s[k] for k in ('container_id', 'image_id', 'generation', 'resources_sha256')) and
         p['request_id'] == ticket['request_id'] and p['worker_state'] == 'exited' and
         p['native_fence'] == 'exclusive-native-writers/1' and hexstr(p['native_fence_sha256'], 64), code)
    started = docker_stamp(p['started_at'], code)
    finished = docker_stamp(p['finished_at'], code)
    need(docker_stamp(p['relay_started_at'], code) <= started < finished and finished[0].timestamp() <= now and
         type(p['expires']) is int and p['expires'] <= ticket['expires'], code)
    fresh(p['expires'], now, code)
    signed(p, frame['signature'], grant['executor_public'], code)
    return p


def own_dir(meta):
    return stat.S_ISDIR(meta.st_mode) and meta.st_uid == meta.st_gid == 0 and not meta.st_mode & 0o022


@contextmanager
def mounted(name, readonly, *, private=True):
    # All mountpoints are immediate children of the immutable image root.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    root = os.open('/', flags)
    try:
        need(own_dir(os.fstat(root)) and os.fstatvfs(root).f_flag & os.ST_RDONLY, 'ISOLATION')
        fd = os.open(name, flags, dir_fd=root)
        try:
            mounts = [line.split()[4] for line in Path('/proc/self/mountinfo').read_text().splitlines()]
            path = '/' + name
            need(mounts.count(path) == 1 and not any(p.startswith(path + '/') for p in mounts), 'MOUNT')
            meta = os.fstat(fd)
            need(own_dir(meta) and (not private or stat.S_IMODE(meta.st_mode) == 0o700) and
                 bool(os.fstatvfs(fd).f_flag & os.ST_RDONLY) is readonly, 'MOUNT')
            yield fd
        finally:
            os.close(fd)
    finally:
        os.close(root)


@contextmanager
def leaf(dirfd, name, *, empty=False):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=dirfd)
    with os.fdopen(fd, 'rb') as f:
        s = os.fstat(fd)
        need(stat.S_ISREG(s.st_mode) and s.st_uid == s.st_gid == 0 and s.st_nlink == 1 and
             stat.S_IMODE(s.st_mode) == 0o600 and (s.st_size == 0 if empty else 0 < s.st_size <= LIMIT),
             'PRIVATE_FILE')
        yield f


def read(dirfd, name):
    with leaf(dirfd, name) as f:
        raw = f.read(LIMIT + 1)
    obj = decode(raw)
    need(raw == canon(obj), 'FORMAT')
    return raw, obj


def put(dirfd, name, obj):
    raw = canon(obj)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=dirfd), 'wb') as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.fsync(dirfd)


def exact_files(fd, names):
    return set(os.listdir(fd)) == set(names)


def get_grant(fd):
    need(exact_files(fd, {'grant.json'}), 'RETIREMENT_GRANT')
    _, g = read(fd, 'grant.json')
    need(shape(g, GRANT_KEYS) and g['format'] == 'de-docker-im-grant/1' and
         all(hexstr(g[k], 64) for k in ('snapshot_sha256', 'public', 'executor_public', 'relay_id', 'sessions_sha256')) and
         hexstr(g['grant_id'], 32) and g['public'] != g['executor_public'] and
         ident(g['owner']) and ident(g['manager']) and g['owner'] != g['manager'] and
         matches(r'[A-Za-z0-9][A-Za-z0-9:_.-]{7,127}', g['engine_id']), 'RETIREMENT_GRANT')
    docker_stamp(g['relay_started_at'], 'RETIREMENT_GRANT')
    return g


def pairing(boot, pair, d, g):
    code = 'PAIR_UNPROVEN'
    need(exact_files(boot, {'boot.json'}) and exact_files(pair, {'approval.json', 'sessions.json', 'attempt.json', 'done.json'}), code)
    with leaf(pair, 'sessions.json'):
        pass  # Metadata only; pairing credentials are never read or used for retirement.
    approval_raw, approval = read(pair, 'approval.json')
    _, attempt = read(pair, 'attempt.json')
    raw_boot, b = read(boot, 'boot.json')
    _, done = read(pair, 'done.json')
    scope = dict(target={k: d[k] for k in TARGET}, revision=d['revision'], digest=d['digest'])
    need(type(d['revision']) is int and ident(g['owner']) and g['owner'] != d['employee'] and g['manager'] != d['employee'], code)
    a = dict(scope, public=g['public'], owner=g['owner'], im_base=IM_BASE, model_base=MODEL_BASE)
    need(approval_raw == canon(a) and type(attempt) is dict and hexstr(attempt.get('request_id'), 32), code)
    rid = attempt['request_id']
    need(canon(attempt) == canon(dict(scope, approval_pin=pin(approval_raw), owner=g['owner'], request_id=rid)), code)
    binding = dict(scope, computer=d['computer'], room=d['room'])
    need(type(b) is dict and matches('[A-Za-z0-9_-]{43}', b.get('device_token')) and
         raw_boot == canon(dict(binding, public=g['public'], device_token=b['device_token'], im_base=IM_BASE, model_base=MODEL_BASE)), code)
    receipt = dict(binding, format='de-paired/1', owner=g['owner'], request_id=rid)
    need(canon(done) == canon(dict(receipt=receipt, boot_sha256=pin(raw_boot))), code)
    return binding


@contextmanager
def locked(state, workspace, writing):
    _, w = read(state, 'workspace.json')
    need(w == dict(format='de-docker-im-workspace/1', workspace=workspace), 'WORKSPACE_STATE')
    with leaf(state, 'workspace.lock', empty=True) as f:
        try:
            fcntl.flock(f, (fcntl.LOCK_EX if writing else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refusal('IM_WORKSPACE_BUSY') from None
        yield


class Journal:
    def __init__(self, state, ticket, grant):
        self.fd = state
        d = ticket['snapshot']['deployment']
        self.slot = pin(canon([d['workspace'], d['employee']]))
        self.ref = dict(grant_id=ticket['grant_id'], request_id=ticket['request_id'],
                        snapshot_sha256=grant['snapshot_sha256'])

    def name(self, step):
        return self.slot + '.' + CHECKS[step] + '.json'

    def unused(self):
        # Any stage file (including a torn claim) poisons the slot for all requests/grants.
        need(not any(n.startswith(self.slot + '.') for n in os.listdir(self.fd)), 'IM_RETIRE_USED')

    def write(self, step, **extra):
        put(self.fd, self.name(step), dict(self.ref, stage=CHECKS[step], **extra))

    def report(self):
        found = []
        names = {n for n in os.listdir(self.fd) if n.startswith(self.slot + '.')}
        need(names <= {self.name(i) for i in range(4)}, 'IM_RECONCILE')
        for i in range(4):
            if self.name(i) not in names:
                break
            _, row = read(self.fd, self.name(i))
            want = dict(self.ref, stage=CHECKS[i])
            if i == 0:
                need(type(row) is dict and hexstr(row.get('stop_frame_sha256'), 64), 'IM_RECONCILE')
                want.update(stop_frame_sha256=row['stop_frame_sha256'])
            need(canon(row) == canon(want), 'IM_RECONCILE')
            found.append(CHECKS[i])
        need(len(found) == len(names), 'IM_RECONCILE')
        return dict(request_id=self.ref['request_id'], snapshot_sha256=self.ref['snapshot_sha256'],
                    state='pending_reconcile', checks={k: k in found for k in CHECKS})


class PostStopDeparture(CumoraDeparture):
    """Reuse native workflow; narrow principal identity and fence the existing DELETEs."""
    def __init__(self, binding, grant, journal, expires):
        super().__init__(dict(binding, im_base=IM_BASE))
        self.grant, self.journal, self.expires = grant, journal, expires
        self.revocation_ack = self.departure_proved = False

    def _principal(self, token, roles):
        principal = super()._principal(token, roles)
        need(principal == self.grant['owner' if roles == ('member',) else 'manager'], 'EXACT_PRINCIPAL')
        return principal

    def run(self, binding, manage, member):
        self.manage, self.member = manage, member
        checked = self.retire(binding, manage, member)
        need(checked == dict(device_revoked=True, employee_departed=True, history_preserved=True), 'IM_RECONCILE')
        self.journal.write(3)

    def _request(self, method, path, token, error):
        if method == 'DELETE':
            need(token == self.manage and path in (f'/api/computers/{self._computer}', f'/api/agents/{self._employee}'), 'NATIVE_ROUTE')
            self._principal(self.manage, ('admin', 'owner'))
            self._principal(self.member, ('member',))
            fresh(self.expires, time.time(), 'STOP_EXPIRED')
        reply = super()._request(method, path, token, error)
        if method == 'DELETE' and path == f'/api/computers/{self._computer}':
            self.revocation_ack = type(reply) is dict and reply.get('ok') is True
        return reply

    def _computers(self, manage):
        rows = super()._computers(manage)
        if self.revocation_ack and self._computer not in rows:
            self.journal.write(1)
            self.revocation_ack = False
        return rows

    def _assignment(self, member, recipient, *, departed=False):
        super()._assignment(member, recipient, departed=departed)
        if departed:
            self.journal.write(2)
            self.departure_proved = True

    def _history(self, member):
        if self.departure_proved:
            from tenant_im_departure import _unique_rows
            rooms = _unique_rows(self._get('/api/conversations', member), 'IM_ROOM')
            need(self._room not in rooms, 'IM_ROOM_VISIBLE')
        return super()._history(member)


class NativeInspection(CumoraDeparture):
    """Read only the native facts used before departure, without claiming a stage or issuing permission."""
    def __init__(self, binding, grant, ticket, manage, member):
        super().__init__(dict(binding, im_base=IM_BASE))
        self.grant,self.ticket,self.manage,self.member=grant,ticket,manage,member
        need(ticket['format']==INSPECT and manage!=member, 'NATIVE_INSPECTION_SCOPE')

    def _request(self, method, path, token, error):
        history=r'/api/conversations/'+re.escape(self._room)+r'/messages\?limit=100(?:&before=[1-9][0-9]{0,9})?'
        permitted=(token==self.manage and path in ('/api/auth/me','/api/computers') or
                   token==self.member and (path in ('/api/auth/me','/api/participants','/api/conversations') or re.fullmatch(history,path)))
        need(method=='GET' and permitted, 'NATIVE_INSPECTION_SCOPE')
        fresh(self.ticket['expires'],time.time(),'TICKET_EXPIRED')
        return super()._request(method,path,token,error)

    def inspect(self):
        manager=self._principal(self.manage,('admin','owner'));owner=self._principal(self.member,('member',))
        need((manager,owner)==(self.grant['manager'],self.grant['owner']) and manager!=owner,'EXACT_PRINCIPAL')
        self._live_device(self.manage);self._assignment(self.member,owner);self._recipient_room(self.member,owner)
        history=self._history(self.member); rows=[]
        for mid,(seq,author,kind,text_hash,quote) in sorted(history.items(),key=lambda kv:kv[1][0]):
            rows.append([mid,seq,author,kind,text_hash.hex(),None if quote is None else [*quote[:4],quote[4].hex()]])
        fresh(self.ticket['expires'],time.time(),'TICKET_EXPIRED')
        return dict(format='de-docker-native-observation/1',request_id=self.ticket['request_id'],grant_id=self.grant['grant_id'],
                    snapshot_sha256=self.grant['snapshot_sha256'],messages=len(rows),quoted_messages=sum(row[-1] is not None for row in rows),history_sha256=pin(canon(rows)))


def isolation():
    need(sys.platform == 'linux' and os.getuid() == os.geteuid() == os.getgid() == os.getegid() == 0 and
         {n for _, n in socket.if_nameindex()} == {'lo'} and resource.getrlimit(resource.RLIMIT_CORE) == (0, 0), 'ISOLATION')
    fields = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
    need(fields['NoNewPrivs'].strip() == '1' and
         all(int(fields[k].strip(), 16) == 0 for k in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb')), 'ISOLATION')


def no_alias(fds):
    metas = [os.fstat(fd) for fd in fds]
    need(len({(s.st_dev, s.st_ino) for s in metas}) == len(fds), 'MOUNT')


def separate_sessions(grant, secret, pair):
    need(exact_files(secret, {'sessions.json'}), 'RETIREMENT_GRANT')
    raw_sessions, s = read(secret, 'sessions.json')
    need(pin(raw_sessions) == grant['sessions_sha256'] and shape(s, {'manage_session', 'member_session'}) and
         all(matches('[A-Za-z0-9_-]{43}', v) for v in s.values()) and
         s['manage_session'] != s['member_session'], 'RETIREMENT_GRANT')
    # Do not accept a copied pairing session as the retirement management grant. The
    # real approved owner may be the same human, but requires a separately issued session.
    _, old = read(pair, 'sessions.json')
    need(shape(old, {'manage_session', 'member_session'}) and
         all(matches('[A-Za-z0-9_-]{43}', v) for v in old.values()) and
         set(s.values()).isdisjoint(old.values()), 'RETIREMENT_GRANT')
    return s


def execute(ticket, grant, binding, journal, proof, secret, pair):
    journal.unused()
    need(exact_files(proof, {'stopped.json'}), 'STOP_PROOF')
    raw_stop, stop_frame = read(proof, 'stopped.json')
    p = verify_stop(stop_frame, ticket, grant, time.time())
    s=separate_sessions(grant,secret,pair)
    # Claim conservatively before any native call. Even a clean preflight refusal
    # after this point must not turn an unknown attempt back into available authority.
    fresh(p['expires'], time.time(), 'STOP_EXPIRED')
    journal.write(0, stop_frame_sha256=pin(raw_stop))
    PostStopDeparture(binding, grant, journal, p['expires']).run(binding, s['manage_session'], s['member_session'])
    return journal.report()


def run(mode, req):
    with ExitStack() as stack:
        mount = lambda name, ro=True, **kw: stack.enter_context(mounted(name, ro, **kw))
        gd = mount('retirement-grant')
        grant = get_grant(gd)
        state = mount('retirement-state', mode != 'execute')
        if mode == 'admission':
            need(shape(req, {'snapshot'}) and checked_snapshot(req['snapshot']) == grant['snapshot_sha256'], 'SNAPSHOT')
            ticket = None
            snapshot = req['snapshot']
        else:
            ticket = verify_ticket(req, grant, mode, time.time())
            snapshot = ticket['snapshot']
        d = snapshot['deployment']
        stack.enter_context(locked(state, d['workspace'], mode == 'execute'))
        if mode == 'status':
            no_alias([gd, state])
            return Journal(state, ticket, grant).report()
        boot, pair = mount('boot-data', private=False), mount('pair-grant')
        no_alias([gd, state, boot, pair])
        binding = pairing(boot, pair, d, grant)
        if mode == 'admission':
            # A previously occupied seat is never advertised as eligible for action.
            Journal(state, dict(grant_id=grant['grant_id'], request_id='', snapshot=snapshot), grant).unused()
            return {k: grant[k] for k in ('grant_id', 'snapshot_sha256')}
        if mode=='inspect-native':
            secret=mount('retirement-secrets');no_alias([gd,state,boot,pair,secret]);Journal(state,ticket,grant).unused()
            sessions=separate_sessions(grant,secret,pair)
            return NativeInspection(binding,grant,ticket,sessions['manage_session'],sessions['member_session']).inspect()
        proof, secret = mount('stopped-proof'), mount('retirement-secrets')
        no_alias([gd, state, boot, pair, proof, secret])
        return execute(ticket, grant, binding, Journal(state, ticket, grant), proof, secret, pair)


def deadline(_signum, _frame):
    raise Refusal('IM_DEADLINE')


def main():
    try:
        need(len(sys.argv) == 2 and sys.argv[1] in ('admission', 'execute', 'status', 'inspect-native'), 'FORMAT')
        isolation()
        signal.signal(signal.SIGALRM, deadline)
        signal.setitimer(signal.ITIMER_REAL, 60)
        result = run(sys.argv[1], decode(sys.stdin.buffer.read(LIMIT + 1)))
        signal.setitimer(signal.ITIMER_REAL, 0)
        print(canon(result).decode('utf-8'), flush=True)
        return 0
    except (Refusal, DepartureError) as err:
        signal.setitimer(signal.ITIMER_REAL, 0)
        print(canon({'error': str(err)}).decode('utf-8'), flush=True)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        signal.setitimer(signal.ITIMER_REAL, 0)
        print('{"error":"IM_HELPER_REFUSED"}', flush=True)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
