"""Private PID 1 for seat_fixture; never run on the WSL host itself."""
import hashlib
import importlib.util
import json
import os
import re
import resource
import shutil
import signal
import socket
import subprocess as sp
import sys
import time
from pathlib import Path

LIMIT = 32768
ENV = {'PATH': '/usr/sbin:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'HOME': '/tmp'}
P = Path('/opt/weyai-de')
TRUST = P / 'trusted'
CATALOG = P / 'catalog'
PRODUCT = P / 'product'
STATE = Path('/var/lib/weyai-de/seat')
TRACE = Path('/tmp/qa-verbs')
CONTROL = Path('/tmp/control')
CLIENT_KEY = CONTROL / 'key'
HOST_KEY = Path('/tmp/host')
PORT, EXEC_UID, CTL_UID, SSHD_UID = 22229, 61121, 61122, 61123
GUEST = TRUST / 'guest.py'
BOOT_STAGE = 'isolation'


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _run(*args, **kw):
    return sp.run(args, check=True, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.DEVNULL,
                  env=ENV, timeout=20, **kw).stdout


def _copy(src, dst):
    shutil.copyfile(src, dst)
    dst.chmod(0o644)


def _mount(*args):
    _run('/usr/bin/mount', *map(str, args))


def _isolated():
    names = [name for _, name in socket.if_nameindex()]
    _require(os.getpid() == 1 and os.geteuid() == 0 and names == ['lo'], 'namespace required')


def _bootstrap():
    global BOOT_STAGE
    _isolated()
    _mount('--make-rprivate', '/')
    # WSL's core_pattern pipes to a host crash handler. Linux treats a core
    # limit of one as the no-dump sentinel for piped patterns (zero is ignored).
    piped = Path('/proc/sys/kernel/core_pattern').read_bytes().startswith(b'|')
    core_limit = 1 if piped else 0
    resource.setrlimit(resource.RLIMIT_CORE, (core_limit, core_limit))
    # Even the directory containing this root is namespace-local. noswap is
    # mandatory: private OpenSSH keys must not be written to the WSL swap VHD.
    _mount('-t', 'tmpfs', '-o', 'size=1024m,noswap,nosuid,nodev,mode=0700', 'tmpfs', '/tmp')
    root = Path('/tmp/release-seat-root')
    root.mkdir(mode=0o755)
    _mount('--bind', root, root)  # Make the chroot root visible at / in mountinfo.
    for name in ('usr', 'proc', 'dev', 'etc', 'run', 'run/sshd', 'tmp', 'var', 'var/lib',
                 'var/lib/weyai-de', 'opt', 'opt/weyai-de', str(TRUST)[1:], str(PRODUCT)[1:],
                 str(CATALOG)[1:], str(CONTROL)[1:], str(STATE)[1:]):
        (root / name).mkdir(mode=0o755)
    (root / 'tmp').chmod(0o1777)
    for path, uid in ((STATE, EXEC_UID), (CONTROL, CTL_UID)):
        q = root / path.relative_to('/')
        q.chmod(0o700)
        os.chown(q, uid, uid)
    _mount('--bind', '/usr', root / 'usr')
    _mount('-o', 'remount,bind,ro,nosuid,nodev', root / 'usr')
    for name in ('bin', 'sbin', 'lib', 'lib64'):
        _require(Path('/' + name).resolve() == Path('/usr') / name, 'merged /usr required')
        (root / name).symlink_to('usr/' + name)
    _mount('-t', 'proc', '-o', 'ro,nosuid,nodev,noexec', 'proc', root / 'proc')
    for name in ('null', 'urandom'):
        (root / 'dev' / name).touch()
        _mount('--bind', '/dev/' + name, root / 'dev' / name)
    (root / 'etc/passwd').write_text(
        f'root:*:0:0:root:/:/bin/sh\n'
        f'deinstall:*:{EXEC_UID}:{EXEC_UID}:fixture:{STATE.parent}:/bin/sh\n'
        f'decontrol:*:{CTL_UID}:{CTL_UID}:fixture:{CONTROL}:/bin/sh\n'
        f'sshd:*:{SSHD_UID}:{SSHD_UID}:fixture:/run/sshd:/bin/false\n', encoding='ascii')
    (root / 'etc/group').write_text(
        f'root:x:0:\ndeinstall:x:{EXEC_UID}:\ndecontrol:x:{CTL_UID}:\nsshd:x:{SSHD_UID}:\n',
        encoding='ascii')
    (root / 'etc/nsswitch.conf').write_text('passwd: files\ngroup: files\nshadow: files\nhosts: files\n',
                                           encoding='ascii')
    BOOT_STAGE = 'frozen_inputs'
    here = Path(__file__).resolve().parent
    repo = here.parents[2]
    product = repo / 'de-server/release'
    compat = here.parent / 'server-release/run.py'
    spec = importlib.util.spec_from_file_location('seat_frozen_inputs', compat)
    frozen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(frozen)  # Only fixed input definitions; no run/ledger or Docker actions.
    _require(json.loads((frozen.BASE / 'registration/seat.json').read_bytes()) == frozen.T,
             'frozen registration mismatch')
    _require(frozen.file_hash(frozen.F.configuration_db) ==
             'd5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44',
             'frozen configuration DB hash mismatch')
    inputs = ((frozen.F.runtime, CATALOG / 'runtime.zip'),
              (frozen.F.employee, CATALOG / 'employee.zip'),
              (frozen.F.configuration_db, CATALOG / 'configuration.sqlite'),
              (frozen.F.runtime_key, TRUST / 'runtime.der'),
              (frozen.F.employee_key, TRUST / 'employee.der'),
              (frozen.BASE / 'registration/seat.json', TRUST / 'registration.json'),
              (here.parent / 'ssh-release/observe.py', TRUST / 'observe.py'),
              (here / 'guest.py', GUEST))
    for src, dst in inputs:
        _copy(src, root / dst.relative_to('/'))
    for name in ('ledger', 'catalog', 'control', 'presence', 'ssh_seat'):
        _copy(product / (name + '.py'), root / PRODUCT.relative_to('/') / (name + '.py'))
    for name in ('ssh_gateway', 'receiver'):
        _copy(product / (name + '.py'), root / TRUST.relative_to('/') / (name + '.py'))
    for name in ('install', 'employee_release'):
        _copy(repo / 'de-client/distribution' / (name + '.py'),
              root / TRUST.relative_to('/') / (name + '.py'))
    (root / P.relative_to('/') / 'pins.json').write_text(json.dumps(frozen.PINS), encoding='ascii')
    _run('/usr/bin/hostname', frozen.T['host'])
    _run('/usr/sbin/ip', 'link', 'set', 'lo', 'up')
    # Discard the repository working directory and outer mount namespace view
    # before generating any key or launching any target/controller process.
    os.chroot(root)
    os.chdir('/')
    os.execve('/usr/bin/python3', ['/usr/bin/python3', '-IB', str(GUEST), 'serve'], ENV)


def _json(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('ascii') + b'\n'


def _send(value):
    data = _json(value)
    _require(len(data) <= LIMIT, 'oversized reply')
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def _frame():
    line = sys.stdin.buffer.readline(LIMIT + 1)
    if not line:
        return None
    _require(len(line) <= LIMIT and line.endswith(b'\n'), 'invalid IPC frame')
    return line


def _adapter():
    sys.path.insert(0, str(PRODUCT))
    from catalog import Inputs
    from ssh_seat import Peer, SshSeat
    pubfile = CATALOG / 'host.pub'
    host_key = ' '.join(pubfile.read_text(encoding='ascii').split()[:2])
    pin = _run('/usr/bin/ssh-keygen', '-lf', str(pubfile)).decode('ascii').split()[1]
    peer = Peer('127.0.0.1', PORT, 'deinstall', host_key, pin)
    files = Inputs(CATALOG / 'runtime.zip', CATALOG / 'employee.zip', TRUST / 'runtime.der',
                   TRUST / 'employee.der', CATALOG / 'configuration.sqlite')
    return SshSeat(peer, CLIENT_KEY, files)


def _worker():
    _require(os.geteuid() == CTL_UID and os.getpid() > 1, 'controller uid')
    seat = _adapter()
    from catalog import candidate
    from ledger import Refused, key, need
    try:
        req = json.loads(_frame())
        op = req['op']
        target = json.loads((TRUST / 'registration.json').read_bytes())
        pins = json.loads((P / 'pins.json').read_bytes())
        reg = dict(target=target, binding=seat.identity(), **pins)
        if op == 'identity':
            # Prove this exact pinned host accepted the fresh deployment key.
            need(seat._request('probe', '0' * 64) == dict(target=target, empty=True,
                 runtime_root=pins['runtime_root'], employee_root=pins['employee_root']), 'SSH_PREFLIGHT')
            result = seat.identity()
        elif op == 'candidate':
            result = candidate(seat.files, reg)
        elif op == 'install':
            body = candidate(seat.files, reg)
            need(req['body'] == body and req['digest'] == key(body), 'HOST_BINDING')
            result = seat.install(body, req['digest'])
        else:
            need(op == 'inspect', 'ACTION')
            result = seat.inspect_release(req['digest'])
        _send({'ok': result})
    except Refused as exc:
        _send({'error': str(exc)})


def _credentials(uid):
    return dict(user=uid, group=uid, extra_groups=[], umask=0o077, env=ENV)


def _dispatch(frame, op):
    out = sp.run(['/usr/bin/python3', '-IB', str(GUEST), 'worker'], input=frame, capture_output=True,
                 timeout=485 if op == 'install' else 125, **_credentials(CTL_UID))
    _require(out.returncode == 0 and len(out.stdout) <= LIMIT, 'controller process failed')
    return json.loads(out.stdout)


def _readback():
    # Count what reached the actual forced entry (not Python install() calls).
    with TRACE.open('rb') as trace:
        log = trace.read(8193)
    _require(len(log) <= 8192 and (not log or log.endswith(b'\n')), 'QA trace overflow')
    verbs = (b'probe', b'upload-runtime', b'upload-employee', b'apply', b'inspect')
    _require(all(line in [str(EXEC_UID).encode() + b' ' + verb for verb in verbs]
                 for line in log.splitlines()), 'unexpected QA trace')
    count = log.splitlines().count(f'{EXEC_UID} apply'.encode())
    release = STATE / 'current/release.json'
    if not release.is_file():
        return dict(release=None, cli_version=None, apply_count=count)
    with release.open('rb') as f:
        installed = f.read(16385)
    _require(0 < len(installed) <= 16384, 'invalid installed release size')
    # The receiver stores the release body as canonical JSON. Independently
    # hash the actual file and execute the installed CLI as the receiver UID.
    result = sp.run([str(STATE / 'current/active/deepseek-harness-sdk-runtime-linux-x64'), '--version'],
                    stdin=sp.DEVNULL, capture_output=True, timeout=20, check=True,
                    **{**_credentials(EXEC_UID), 'env': {**ENV, 'DSH_TELEMETRY_DISABLED': '1'}})
    version = result.stdout.decode('utf-8').strip()
    _require(0 < len(version) <= 128, 'invalid CLI version size')
    return dict(release=hashlib.sha256(installed).hexdigest(), cli_version=version, apply_count=count)


def _prepare_ssh():
    os.umask(0o077)
    _run('/usr/bin/ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(HOST_KEY))
    _copy(HOST_KEY.with_suffix('.pub'), CATALOG / 'host.pub')
    _run('/usr/bin/ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(CLIENT_KEY))
    pub = CLIENT_KEY.with_suffix('.pub')
    authorized = TRUST / 'authorized'
    authorized.write_bytes(b'restrict ' + pub.read_bytes())
    authorized.chmod(0o644)
    pub.unlink()
    os.chown(CLIENT_KEY, CTL_UID, CTL_UID)
    TRACE.touch()
    os.chown(TRACE, 0, EXEC_UID)
    TRACE.chmod(0o620)
    config = Path('/tmp/sshd_config')
    config.write_text(f'''AddressFamily inet
ListenAddress 127.0.0.1
Port {PORT}
PidFile /run/seat-sshd.pid
HostKey {HOST_KEY}
PermitRootLogin no
AllowUsers deinstall
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
UseDNS no
AuthenticationMethods publickey
AuthorizedKeysFile {authorized}
DisableForwarding yes
PermitTTY no
PermitUserRC no
PermitUserEnvironment no
ForceCommand /usr/bin/python3 -IB {TRUST / 'observe.py'}
''', encoding='ascii')
    _run('/usr/sbin/sshd', '-t', '-f', str(config))
    return sp.Popen(['/usr/sbin/sshd', '-D', '-f', str(config)], stdin=sp.DEVNULL,
                    stdout=sp.DEVNULL, stderr=sp.DEVNULL, env=ENV)


def _serve():
    global BOOT_STAGE
    _isolated()
    _require(not Path('/mnt').exists() and not Path('/home').exists(), 'unexpected host mount')
    for path in (STATE, CONTROL, CATALOG, TRUST, Path('/tmp')):
        _require(path.stat().st_dev == Path('/').stat().st_dev and
                 _run('/usr/bin/stat', '-f', '-c', '%T', str(path)).strip() == b'tmpfs', 'tmpfs required')
    mounts = Path('/proc/self/mountinfo').read_text(encoding='ascii').splitlines()
    root_mount = next(line for line in mounts if line.split()[4] == '/')
    _require('noswap' in root_mount.rsplit(' ', 1)[-1].split(','), 'noswap required')
    _require(os.statvfs('/usr').f_flag & os.ST_RDONLY, '/usr is not read-only')
    BOOT_STAGE = 'sshd'
    sshd = _prepare_ssh()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        for _ in range(100):
            _require(sshd.poll() is None, 'sshd exited')
            if Path('/run/seat-sshd.pid').is_file():
                break
            time.sleep(0.05)
        else:
            raise RuntimeError('sshd did not listen')
        BOOT_STAGE = 'ssh_preflight'
        reply = _dispatch(_json({'op': 'identity'}), 'identity')
        if 'error' in reply:
            BOOT_STAGE += ':' + reply['error']
        _require('ok' in reply, 'SSH preflight failed')
        namespace = os.readlink('/proc/self/ns/mnt')
        _send(dict(binding=reply['ok'], namespace=namespace))
        fields = {'install': {'op', 'body', 'digest'}, 'inspect': {'op', 'digest'},
                  'candidate': {'op'}, 'readback': {'op'}}
        while (frame := _frame()) is not None:
            try:
                request = json.loads(frame)
                op = request.get('op') if type(request) is dict else None
                if (type(op) is not str or op not in fields or set(request) != fields[op]
                    or ('digest' in request and (type(request['digest']) is not str or
                        not re.fullmatch('[a-f0-9]{64}', request['digest'])))
                    or ('body' in request and type(request['body']) is not dict)):
                    _send({'error': 'ACTION'})
                elif op == 'readback':
                    _send({'ok': _readback()})
                else:
                    _send(_dispatch(frame, op))
            except (ValueError, RuntimeError, OSError, sp.SubprocessError, RecursionError):
                _send({'error': 'WSL_SEAT_UNAVAILABLE'})
    finally:
        if sshd.poll() is None:
            sshd.terminate()
            try:
                sshd.wait(timeout=5)
            except sp.TimeoutExpired:
                sshd.kill()
                sshd.wait(timeout=5)


if __name__ == '__main__':
    if sys.argv[1:] == ['worker']:
        _worker()
    elif sys.argv[1:] in ([], ['serve']):
        try:
            _serve() if sys.argv[1:] else _bootstrap()
        except Exception as exc:
            # No raw OpenSSH stderr, argv, stdin or key data in error frames.
            _send({'startup_error': BOOT_STAGE + ':' + type(exc).__name__})
            sys.exit(2)
    else:
        sys.exit(2)
