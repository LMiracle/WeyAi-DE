"""Local DE-Node reporter installation. Run with python3 -IB."""
import argparse
import fcntl
import grp
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
import re
import ssl
import stat
import subprocess
import sys
import tempfile
import time

UNIT = 'de-node.service'
FILES = {'de-node', UNIT, 'ca.pem', 'server.env'}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def regular(path, limit, private=False):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        info = os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit, 'invalid input file')
        if private:
            require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o600
                    and info.st_nlink == 1, 'require private operator-owned enrollment (0600)')
        data = f.read(limit + 1)
        require(len(data) == info.st_size, 'input changed')
        return data


def verify(bundle, digest):
    # Install the same bytes we hashed. Never pass manifest-controlled paths to a tool.
    manifest = regular(bundle / 'SHA256SUMS', 4096)
    require(hashlib.sha256(manifest).hexdigest() == digest, 'manifest digest mismatch')
    files = {}
    for line in manifest.splitlines():
        match = re.fullmatch(rb'([a-f0-9]{64})  ([a-z0-9.-]+)', line)
        if not match:
            raise RuntimeError('invalid manifest record')
        name = match[2].decode()
        require(name in FILES | {'enroll.json'} and name not in files, 'unexpected manifest entry')
        data = regular(bundle / name, 128 << 20 if name == 'de-node' else 65536, name == 'enroll.json')
        require(hashlib.sha256(data).hexdigest() == match[1].decode(), 'payload digest mismatch')
        files[name] = data
    require(FILES <= files.keys(), 'incomplete manifest')
    require(files[UNIT] == (Path(__file__).resolve().parents[1] / UNIT).read_bytes(),
            'expected trusted reporting-only unit')
    elf = files['de-node']
    require(platform.machine() == 'x86_64' and elf.startswith(b'\x7fELF\x02\x01')
            and elf[18:20] == b'\x3e\x00', 'expected Linux amd64 ELF')
    origin = re.fullmatch(rb'DE_NODE_SERVER=https://([A-Za-z0-9.-]+)(?::([0-9]{1,5}))?\n?',
                          files['server.env'])
    require(origin and 0 < int(origin[2] or 443) <= 65535 and all(
        re.fullmatch(rb'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
        for label in origin[1].split(b'.')), 'expected one HTTPS origin')
    ca = files['ca.pem']
    require(b'PRIVATE KEY' not in ca, 'unexpected private key')
    ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=ca.decode('ascii'))
    if 'enroll.json' in files:
        invite = json.loads(files['enroll.json'].decode('utf8'))
        require(isinstance(invite, dict) and set(invite) == {'tenantId', 'nodeId', 'token'}
                and all(isinstance(v, str) and v.strip() for v in invite.values()), 'invalid enrollment')
    return files


def publish(path, data, mode, owner=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.flush()
            if owner:
                os.fchown(tmp.fileno(), *owner)
            os.fchmod(tmp.fileno(), mode)
            os.fsync(tmp.fileno())
            if owner:
                os.link(tmp.name, path)  # never replace service state
            else:
                os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def ctl(*args):
    subprocess.run(['/usr/bin/systemctl', *args], check=True, timeout=60)


def activate(live, changed):
    if not live:
        return
    ctl('daemon-reload')
    ctl('enable', UNIT)
    ctl('restart' if changed else 'start', UNIT)
    time.sleep(3)
    ctl('is-active', '--quiet', UNIT)


def install(root, files, live, dry_run):
    operator = os.geteuid()
    owner = (operator, os.getegid())
    if live:
        require(operator == 0 and Path('/run/systemd/system').is_dir(), 'need root and systemd')
        user = pwd.getpwnam('de-node')
        owner = (user.pw_uid, grp.getgrnam('de-node').gr_gid)
        require(all(owner) and user.pw_gid == owner[1] and set(os.getgrouplist('de-node', owner[1])) == {owner[1]},
                'need dedicated unprivileged de-node user/group')
        ctl('--version')
    state = root / 'var/lib/de-node'
    targets = {'de-node': root / 'usr/local/bin/de-node', UNIT: root / 'etc/systemd/system' / UNIT,
               'ca.pem': root / 'etc/de-node/ca.pem', 'server.env': root / 'etc/de-node/server.env'}
    dirs = set()
    for path in [*targets.values(), state / 'identity.json', state / 'enroll.json']:
        for parent in path.parents:
            if parent == root:
                break
            dirs.add(parent)
        require(not path.is_symlink(), 'symlink destination refused')
    for directory in dirs:
        require(not directory.is_symlink(), 'symlink directory refused')
        if directory.exists():
            info = directory.stat()
            require(directory.is_dir() and info.st_uid == (owner[0] if directory == state else operator)
                    and not info.st_mode & 0o022, 'unsafe destination directory')
            if directory == state:
                require(stat.S_IMODE(info.st_mode) == 0o700, 'unsafe state permissions')
    for path in (state / 'identity.json', state / 'enroll.json'):
        if path.exists():
            info = path.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_uid == owner[0]
                    and stat.S_IMODE(info.st_mode) == 0o600, 'unsafe state file')
    seed = not (state / 'identity.json').exists() and not (state / 'enroll.json').exists()
    require(not seed or 'enroll.json' in files, 'first installation requires enrollment')
    changes = {}
    for name, path in targets.items():
        mode = 0o755 if name == 'de-node' else 0o644
        old = None
        if path.exists():
            info = path.lstat()
            require(info.st_uid == operator and stat.S_IMODE(info.st_mode) == mode,
                    'unsafe installed file permissions')
            old = regular(path, 128 << 20)
            if old == files[name]:
                continue
            require(name not in ('server.env', 'ca.pem'), 'refusing trust or server change')
        changes[path] = (files[name], old, mode)
    if dry_run:
        print('preflight OK; managed files to change:', len(changes), 'seed enrollment:', seed)
        return
    for directory in sorted(dirs, key=lambda d: len(d.parts)):
        if not directory.exists():
            directory.mkdir(mode=0o700 if directory == state else 0o755)
            if directory == state and live:
                os.chown(directory, *owner)
    if seed:
        publish(state / 'enroll.json', files['enroll.json'], 0o600, owner)
    written = []
    activating = False
    try:
        for path, (data, old, mode) in changes.items():
            publish(path, data, mode)
            written.append(path)
        activating = True
        activate(live, bool(changes) or seed)
    except (Exception, KeyboardInterrupt):
        first_binary = targets['de-node'] in written and changes[targets['de-node']][1] is None
        if activating and first_binary and live:
            # No known-good version: prevent restart of the failed candidate.
            try:
                ctl('stop', UNIT)
            except (OSError, subprocess.SubprocessError):
                print('stop failed; check service manually', file=sys.stderr)
        for path in written:
            _, old, mode = changes[path]
            if old is not None:
                publish(path, old, mode)
            elif path == targets['de-node']:
                path.unlink()
        if activating and written and not first_binary:
            activate(live, True)
        raise
    print('installed' if live else 'staged (no systemd)', 'managed files changed:', len(changes))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--root', type=Path, help='existing private staging directory')
    mode.add_argument('--live', action='store_true', help='explicit local system installation')
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    root = Path('/') if args.live else args.root
    if not args.live:
        require(root.is_absolute() and root.resolve(strict=True) == root and root != Path('/')
                and root.stat().st_uid == os.geteuid() and stat.S_IMODE(root.stat().st_mode) == 0o700,
                'use an absolute private staging root, not /')
    lock = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        install(root, verify(args.bundle, args.manifest_sha256), args.live, args.dry_run)
    finally:
        os.close(lock)


if __name__ == '__main__':
    os.umask(0o022)
    try:
        main()
    except RuntimeError as err:
        sys.exit(str(err))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as err:
        sys.exit('installation failed: ' + type(err).__name__)
