"""Root operator's fixed Linux target pairing listener, separate from activation."""
import os
from pathlib import Path
import stat
import sys


def root_directory(path):
    """Any user able to replace a pathname component could redirect privileged IO."""
    if not path.is_absolute() or path != path.resolve(strict=True):
        raise ValueError('PAIR_DIRECTORY')
    for part in (path, *path.parents):
        meta = part.lstat()
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != 0 or meta.st_mode & 0o022:
            raise ValueError('PAIR_DIRECTORY')
    return path.lstat()


# -I excludes the script directory. Only add the trusted installation path, never
# the working directory or a path from caller-controlled input/environment.
if __name__ == '__main__':
    try:
        if sys.platform != 'linux' or os.geteuid() != 0:
            raise ValueError('PAIR_DIRECTORY')
        script = Path(__file__).absolute()
        root_directory(script.parent)
        for name in (script.name, 'tenant_pairing_im.py', 'tenant_activation.py'):
            leaf = (script.parent / name).lstat()
            if not stat.S_ISREG(leaf.st_mode) or leaf.st_uid != 0 or leaf.st_mode & 0o022:
                raise ValueError('PAIR_DIRECTORY')
        sys.path.insert(0, str(script.parent))
    except (OSError, ValueError):
        sys.exit('PAIR_BROKER_UNAVAILABLE')

import errno
import fcntl
import hashlib
import pwd
import re
import signal
import socket
import struct
import tempfile
import threading
import time
from contextlib import contextmanager

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from tenant_activation import canon, hexval, ident, present, private_leaf, seat_key, syncdir, valid_binding
from tenant_pairing_im import NativePairing, PairError, device_token, loopback_port, parse, require


PAIR = 'de-pair/1'
STATUS = 'de-pair-status/1'
PAIRED = 'de-paired/1'
TARGET = {'tenant', 'workspace', 'employee', 'host', 'instance'}
BINDING = ('target', 'revision', 'digest', 'owner')
APPROVAL = set(BINDING) | {'public', 'im_base', 'model_base', 'user'}
ERROR = 'PAIR_RECONCILE_REQUIRED'
MAX_REQUEST = 4096


def same_file(a, b):
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_new(path, data, *, atomic=False):
    """Never replace an existing leaf. A partial/noncanonical attempt is a fence."""
    if atomic:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.pair-')
    else:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'wb') as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if atomic:
            os.link(tmp, path, follow_symlinks=False)
        syncdir(path.parent)
    finally:
        if atomic:
            # Only the random staging name created by this process is removed.
            os.unlink(tmp)
            syncdir(path.parent)


def peer_uid(sock):
    return struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


def request_line(sock):
    # The receiver half-closes its write side. Wait for EOF to reject extra lines;
    # use an absolute deadline so drip-fed bytes cannot hold the listener open.
    wire = bytearray()
    deadline = time.monotonic() + 3
    while len(wire) <= MAX_REQUEST:
        left = deadline - time.monotonic()
        require(left > 0, 'PAIR_FORMAT')
        sock.settimeout(left)
        data = sock.recv(MAX_REQUEST + 1 - len(wire))
        if not data:
            break
        wire.extend(data)
    require(0 < len(wire) <= MAX_REQUEST and wire.endswith(b'\n') and wire.count(b'\n') == 1, 'PAIR_FORMAT')
    try:
        return parse(wire)
    except (ValueError, RecursionError):
        raise PairError('PAIR_FORMAT') from None


class PairingBroker:
    def __init__(self, directory, state, activation, tenant, employee):
        require(os.geteuid() == 0 and ident(tenant) and ident(employee), 'PAIR_APPROVAL')
        self.directory, self.state, self.activation = map(Path, (directory, state, activation))
        self._directories()
        self.key = seat_key(tenant, employee)
        self.path = self.directory / (self.key + '.sock')
        self.approval = self._state('.pair-approval')
        raw = private_leaf(self.approval, 0o600, 8192)
        cfg = parse(raw)
        require(type(cfg) is dict and set(cfg) == APPROVAL and ident(cfg['owner'])
                and hexval(cfg['public'], 64) and type(cfg['user']) is str
                and re.fullmatch('[a-z_][a-z0-9_-]{0,30}', cfg['user']), 'PAIR_APPROVAL')
        binding = {k: cfg[k] for k in BINDING}
        target = binding['target']
        require(type(target) is dict and set(target) == TARGET and all(ident(x) for x in target.values())
                and (target['tenant'], target['employee']) == (tenant, employee)
                and cfg['owner'] != employee and type(cfg['revision']) is int and 0 < cfg['revision'] < 2**53
                and hexval(cfg['digest'], 64), 'PAIR_APPROVAL')
        require(loopback_port(cfg['im_base']) != loopback_port(cfg['model_base'], model=True), 'PAIR_APPROVAL')
        self.uid = pwd.getpwnam(cfg['user']).pw_uid
        require(self.uid > 0, 'PAIR_APPROVAL')
        self.cfg, self.binding, self.raw_approval = cfg, binding, raw
        self.public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(cfg['public']))
        self.attempt, self.done = self._state('.pair-attempt'), self._state('.pair-done')
        self.registration, self.device = self._state('.json'), self._state('.device')
        self.fences = (self._state('.retired'), self._state('.retire-proof'), self._state('.retired-registration'),
                       self.activation / (self.key + '-retired'))

    def _state(self, suffix):
        return self.state / (self.key + suffix)

    def _directories(self):
        for path in (self.directory, self.activation):
            root_directory(path)
        require(stat.S_IMODE(root_directory(self.state).st_mode) == 0o700, 'PAIR_DIRECTORY')

    @contextmanager
    def _lock(self, suffix):
        path = self._state(suffix)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            meta = os.fstat(fd)
            require(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_nlink == 1
                    and stat.S_IMODE(meta.st_mode) == 0o600 and same_file(meta, path.lstat()), ERROR)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    def _ticket(self, req):
        require(type(req) is dict and set(req) == {'ticket', 'signature'}, 'PAIR_FORMAT')
        ticket, sig = req['ticket'], req['signature']
        require(type(ticket) is dict and set(ticket) == set(BINDING) | {'format', 'request_id', 'expires'}
                and ticket['format'] in (PAIR, STATUS) and hexval(ticket['request_id'], 32), 'PAIR_FORMAT')
        require(all(canon(ticket[k]) == canon(v) for k, v in self.binding.items()), 'PAIR_BINDING')
        now = time.time()
        require(type(ticket['expires']) is int and now < ticket['expires'] <= now + 90, 'PAIR_EXPIRED')
        require(hexval(sig, 128), 'PAIR_SIGNATURE')
        try:
            self.public.verify(bytes.fromhex(sig), canon(ticket))
        except InvalidSignature:
            raise PairError('PAIR_SIGNATURE') from None
        return ticket

    def _current(self):
        self._directories()
        require(private_leaf(self.approval, 0o600, 8192) == self.raw_approval
                and pwd.getpwnam(self.cfg['user']).pw_uid == self.uid, 'PAIR_APPROVAL')
        require(not any(map(present, self.fences)), 'DEPARTURE_FENCED')

    def _session(self, suffix):
        raw = private_leaf(self._state(suffix), 0o600, 45)
        require(re.fullmatch(rb'[A-Za-z0-9_-]{43}(?:\r?\n)?', raw), 'PAIR_APPROVAL')
        return raw.rstrip(b'\r\n').decode('ascii')

    def _identity(self, request_id):
        # Only digest of operator metadata; no session or device credentials.
        return dict(self.binding, request_id=request_id, approval_sha256=sha(self.raw_approval))

    def _receipt(self, identity, computer, room):
        return dict(self.binding, format=PAIRED, request_id=identity['request_id'], computer=computer, room=room)

    def _registration(self, computer, room):
        return {k: v for k, v in dict(self.cfg, computer=computer, room=room).items() if k != 'owner'}

    def _status(self, identity):
        require(present(self.attempt) and private_leaf(self.attempt, 0o600, 8192) == canon(identity)
                and present(self.done), ERROR)
        raw = private_leaf(self.done, 0o600, 8192)
        done = parse(raw)
        require(type(done) is dict and set(done) == {'receipt', 'device_sha256'}, ERROR)
        receipt = done['receipt']
        require(type(receipt) is dict and ident(receipt.get('computer')) and ident(receipt.get('room'))
                and raw == canon(dict(receipt=self._receipt(identity, receipt['computer'], receipt['room']),
                                      device_sha256=done['device_sha256'])), ERROR)
        device = private_leaf(self.device, 0o600, 2050)
        require(sha(device) == done['device_sha256'] and device.endswith(b'\n')
                and device_token(device[:-1].decode('ascii')), ERROR)
        require(private_leaf(self.registration, 0o600, 8192) ==
                canon(self._registration(receipt['computer'], receipt['room'])), ERROR)
        self._current()
        return receipt

    def _unclaimed(self):
        require(not any(map(present, (self.registration, self.device, self.done))), ERROR)

    def _pair(self, ticket, identity):
        with self._lock('.lifecycle-lock'):
            self._current()
            if present(self.attempt):
                return self._status(identity)
            self._unclaimed()
            im = NativePairing(self.cfg, self._session('.im-manage'), self._session('.im-member'))
            self._current()
            self._unclaimed()
            require(time.time() < ticket['expires'], 'PAIR_EXPIRED')
            # Bind even an uncertain preflight to this request ID. No native
            # operation can run until this one-shot identity is durable.
            write_new(self.attempt, canon(identity))
            im.check_principals()
            self._current()
            require(time.time() < ticket['expires'], 'PAIR_EXPIRED')
            computer, token = im.pair(ticket['request_id'])
            private = (im.manage, im.member, token)
            require(not any(secret in computer for secret in private), 'PAIR_NATIVE_UNPROVEN')
            im.check_assignment(computer, token)
            im.check_recipient()
            self._current()
            require(time.time() < ticket['expires'], 'PAIR_EXPIRED')
            room = im.direct()
            require(not any(secret in room for secret in private), 'PAIR_ROOM_UNPROVEN')
            self._current()
            self._unclaimed()
            registration = self._registration(computer, room)
            require(valid_binding({k: registration[k] for k in ('target', 'revision', 'digest', 'computer', 'room')}), ERROR)
            device = token.encode('ascii') + b'\n'
            # The credential has no staging copy. A partial device leaf is
            # fenced by the attempt and never gets a registration or receipt.
            write_new(self.device, device)
            write_new(self.registration, canon(registration), atomic=True)
            write_new(self.done, canon(dict(receipt=self._receipt(identity, computer, room), device_sha256=sha(device))),
                      atomic=True)
            return self._status(identity)

    def accept(self, msg):
        ticket = self._ticket(msg)
        self._current()
        identity = self._identity(ticket['request_id'])
        if ticket['format'] == STATUS or present(self.attempt):
            return self._status(identity)
        self._unclaimed()
        return self._pair(ticket, identity)

    def _bind(self, listener):
        address = str(self.path)
        try:
            listener.bind(address)
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
            # The persistent listener lock is held. Reap only a dead socket, never
            # a non-socket or mismatched owner or a cooperating/live listener.
            old = self.path.lstat()
            require(stat.S_ISSOCK(old.st_mode) and old.st_uid in (0, self.uid) and old.st_nlink == 1,
                    'PAIR_SOCKET')
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(.2)
                try:
                    probe.connect(address)
                except ConnectionRefusedError:
                    pass
                else:
                    raise PairError('PAIR_SOCKET')
            require(same_file(old, self.path.lstat()), 'PAIR_SOCKET')
            self.path.unlink()
            listener.bind(address)

    def serve(self, stop):
        require(os.geteuid() == 0, 'PAIR_PEER')
        self._directories()
        with self._lock('.pair-listener-lock'), socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            self._bind(listener)
            meta = self.path.lstat()
            try:
                os.chmod(self.path, 0o600)
                os.chown(self.path, self.uid, -1)
                listener.listen(4)
                listener.settimeout(.25)
                while not stop.is_set():
                    try:
                        conn, _ = listener.accept()
                    except TimeoutError:
                        continue
                    with conn:
                        try:
                            require(peer_uid(conn) == self.uid, 'PAIR_PEER')
                            response = self.accept(request_line(conn))
                        except PairError as exc:
                            response = {'error': str(exc)}
                        except Exception:
                            response = {'error': ERROR}
                        try:
                            conn.settimeout(1)
                            conn.sendall(canon(response) + b'\n')
                        except OSError:
                            pass  # receipt may have been lost; the journal is authoritative
            finally:
                if present(self.path) and same_file(meta, self.path.lstat()):
                    self.path.unlink()


def main(tenant, employee):
    require(sys.platform == 'linux' and os.geteuid() == 0
            and {name for _, name in socket.if_nameindex()} == {'lo'}
            and os.readlink('/proc/self/ns/net') != os.readlink('/proc/1/ns/net'), 'PAIR_PRIVATE_NETWORK')
    os.umask(0o077)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    PairingBroker('/run/weyai-de/pair', '/etc/weyai-de/tenant-runtime', '/run/weyai-de/activate',
                  tenant, employee).serve(stop)


if __name__ == '__main__':
    try:
        require(len(sys.argv) == 3, 'PAIR_APPROVAL')
        main(*sys.argv[1:])
    except Exception:
        sys.exit('PAIR_BROKER_UNAVAILABLE')
