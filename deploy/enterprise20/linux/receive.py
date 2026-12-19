"""Operator-installed receiver. Invoke with /usr/bin/python3 -IB and exactly one mode.

Live: a locally authorized, fixed wrapper runs this as root with --live and a
clean environment. Keep linux/{receive,install}.py and ../de-node.service in
an operator-controlled tree. No privilege transition is performed here.
/etc/weyai-node-install.json (root:0600) must independently pin inboxUser
(non-root staging account), agentSha256 (binary), caSha256 (single cert DER),
and server (exact HTTPS origin). Test: --root DIR uses DIR/etc/... and
DIR/.weyai-node-inbox for the invoking user; no systemd.
"""
import argparse
import base64
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import re
import stat
import sys
import tempfile


def require(ok):
    if not ok:
        raise ValueError('refused')


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def trusted(path, live):
    require(path.is_absolute() and path.resolve(strict=True) == path)
    if live:
        for item in (path, *path.parents):
            info = item.lstat()
            require(info.st_uid == 0 and not info.st_mode & 0o022)


def installer_module(live):
    script = Path(__file__)
    installer = script.with_name('install.py')
    for path in (script, installer, script.parents[1] / 'de-node.service'):
        trusted(path, live)
        require(path.is_file())
    spec = importlib.util.spec_from_file_location('installer', installer)
    if spec is None or spec.loader is None:
        raise ValueError('installer unavailable')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def policy(root, live, installer):
    path = root / 'etc/weyai-node-install.json'
    trusted(path, live)
    pins = json.loads(installer.regular(path, 4096, private=True), object_pairs_hook=unique)
    require(isinstance(pins, dict) and set(pins) == {'inboxUser', 'server', 'agentSha256', 'caSha256'})
    require(all(isinstance(v, str) and v for v in pins.values()))
    for key in ('agentSha256', 'caSha256'):
        require(re.fullmatch('[0-9a-f]{64}', pins[key]))
    require(re.fullmatch(r'https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?', pins['server']))
    user = pwd.getpwnam(pins['inboxUser'])
    require(user.pw_uid != 0 if live else user.pw_uid == os.geteuid())
    home = Path(user.pw_dir) if live else root
    require(home.is_absolute() and home.anchor == '/' and '..' not in home.parts)
    return pins, home, user.pw_uid


def snapshot(home, uid, digest, dest, installer):
    # Anchor every untrusted lookup to an open directory, including home ancestors.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with contextlib.ExitStack() as stack:
        def directory(name, parent=None):
            fd = os.open(name, flags, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd
        fd = directory('/')
        for name in home.parts[1:]:
            fd = directory(name, fd)
        for name in ('.weyai-node-inbox', digest):
            fd = directory(name, fd)
            info = os.fstat(fd)
            require(info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o700)
        names = installer.FILES | {'enroll.json', 'SHA256SUMS'}
        require(set(os.listdir(fd)) == names)
        for name in names:
            limit = {'de-node': 128 << 20, 'SHA256SUMS': 4096}.get(name, 65536)
            flags_in = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY
            with os.fdopen(os.open(name, flags_in, dir_fd=fd), 'rb') as src:
                info = os.fstat(src.fileno())
                require(stat.S_ISREG(info.st_mode) and info.st_uid == uid and info.st_nlink == 1
                        and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= limit)
                with (dest / name).open('xb') as out:
                    os.fchmod(out.fileno(), 0o600)
                    remaining = info.st_size
                    while remaining:
                        chunk = src.read(min(65536, remaining))
                        require(chunk)
                        out.write(chunk)
                        remaining -= len(chunk)
                    require(not src.read(1))
    files = installer.verify(dest, digest)
    require('enroll.json' in files)
    json.loads(files['enroll.json'].decode('utf8'), object_pairs_hook=unique)
    return files


def check_pins(files, pins):
    # Never authenticate only the first certificate of a multi-CA trust store.
    pem = re.fullmatch(rb'-----BEGIN CERTIFICATE-----\r?\n([a-zA-Z0-9+/=\r\n]+)-----END CERTIFICATE-----\r?\n?', files['ca.pem'])
    if not pem:
        raise ValueError('single certificate required')
    der = base64.b64decode(b''.join(pem[1].splitlines()), validate=True)
    require(hashlib.sha256(der).hexdigest() == pins['caSha256'])
    require(hashlib.sha256(files['de-node']).hexdigest() == pins['agentSha256'])
    require(files['server.env'] == ('DE_NODE_SERVER=' + pins['server'] + '\n').encode('ascii'))


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument('--root', type=Path)
    mode.add_argument('--live', action='store_true')
    args = cli.parse_args()
    error = 'INSTALL_REQUEST_INVALID'
    try:
        wire = sys.stdin.buffer.read(66)
        require(re.fullmatch(rb'[0-9a-f]{64}\n', wire))
        digest = wire[:-1].decode('ascii')
        error = 'INSTALL_POLICY_INVALID'
        require(sys.flags.isolated and sys.dont_write_bytecode)
        root = Path('/') if args.live else args.root
        if args.live:
            require(os.geteuid() == 0)
            os.environ.clear()
            os.environ['PATH'] = '/usr/bin:/bin'
        else:
            trusted(root, False)
            info = root.stat()
            require(root != Path('/') and info.st_uid == os.geteuid()
                    and stat.S_IMODE(info.st_mode) == 0o700)
        installer = installer_module(args.live)
        pins, home, uid = policy(root, args.live, installer)
        error = 'INSTALL_FAILED'
        with contextlib.ExitStack() as stack:
            lock = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, lock)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            error = 'INSTALL_PAYLOAD_INVALID'
            with tempfile.TemporaryDirectory(dir=root / 'etc', prefix='.receive-') as copy:
                files = snapshot(home, uid, digest, Path(copy), installer)
            error = 'INSTALL_PIN_MISMATCH'
            check_pins(files, pins)
            error = 'INSTALL_FAILED'
            # Include systemctl child output, not only Python's print calls.
            with os.fdopen(os.dup(1), 'wb') as reply, os.fdopen(os.dup(2), 'wb') as errors, \
                    open(os.devnull, 'wb') as sink:
                os.dup2(sink.fileno(), 1)
                os.dup2(sink.fileno(), 2)
                try:
                    installer.install(root, files, args.live, False)
                finally:
                    sys.stdout.flush()
                    sys.stderr.flush()
                    os.dup2(reply.fileno(), 1)
                    os.dup2(errors.fileno(), 2)
    except Exception:
        sys.exit(error)
    print(json.dumps({'stage': 'installed', 'manifest': digest}, separators=(',', ':')))


if __name__ == '__main__':
    os.umask(0o022)
    main()
