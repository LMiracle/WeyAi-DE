"""Independent, read-only install observer. Does not import any deploy or installer code."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

SEAT = Path('/seat')
RUNNING = Path('/opt/weyai-de/running')
CLI = 'deepseek-harness-sdk-runtime-linux-x64'


def check(predicate, error):
    if not predicate:
        raise ValueError(error)


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def observe(base, expected, worker=False):
    raw = (base / 'release.json').read_bytes()
    release = json.loads(raw)
    check(hashlib.sha256(raw).hexdigest() == expected and
          json.dumps(release, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode() == raw,
          'RELEASE_DIGEST')
    check(release['target']['host'] == 'A-test-linux', 'TARGET_HOST')
    check({p.name for p in base.iterdir()} == {'release.json', 'active', 'app'}, 'ROOT_CONTENT')
    files = {}
    for dirname, kind in (('active', 'runtime'), ('app', 'employee')):
        p = base / dirname
        signed = release[kind + '_files']
        expected_files = {**signed, 'manifest.json': release[kind + '_manifest'], 'manifest.sig': None}
        check({f.relative_to(p).as_posix() for f in p.rglob('*') if f.is_file()} == set(expected_files), 'MEMBERS')
        dirs = {parent.as_posix() for name in expected_files for parent in Path(name).parents if parent != Path('.')}
        check({d.relative_to(p).as_posix() for d in p.rglob('*') if d.is_dir()} == dirs, 'DIRECTORIES')
        for name, pin in expected_files.items():
            path = p / name
            check(path.resolve() == path and stat.S_ISREG(path.lstat().st_mode), 'FILE_TYPE')
            seen = sha256(path)
            check(seen == pin if pin else path.stat().st_size == 64, 'FILE_DIGEST')
            files[dirname + '/' + name] = seen
    files['release.json'] = expected
    identities = {}
    for p in (base, *sorted(base.rglob('*'))):
        s = p.lstat()
        name = p.relative_to(base).as_posix()
        isdir = stat.S_ISDIR(s.st_mode)
        check((s.st_uid, s.st_gid) == (65534, 65534) and
              (isdir or stat.S_ISREG(s.st_mode)) and
              os.access(p, os.R_OK | (os.X_OK if isdir or p.name == CLI else 0)), 'OWNERSHIP_OR_ACCESS')
        identities[name] = {'inode': s.st_ino, 'mtime_ns': s.st_mtime_ns,
                            'mode': f'{stat.S_IMODE(s.st_mode):04o}'}
    version = subprocess.check_output([str(base / 'active' / CLI), '--version'], text=True, timeout=15,
                                      env={'PATH': '/usr/bin:/bin', 'HOME': '/tmp', 'TMPDIR': '/tmp',
                                           'DSH_TELEMETRY_DISABLED': '1'}).strip()
    check(version == release['cli_version'], 'VERSION')
    data = dict(uid=os.getuid(), gid=os.getgid(), digest=expected, target=release['target'],
                binding=release['binding'], cli=version, files=files, tree=identities)
    if worker:
        matches = [s.split() for s in Path('/proc/self/mountinfo').read_text().splitlines() if s.split()[4] == str(base)]
        check(len(matches) == 1 and 'ro' in matches[0][5].split(',') and matches[0][3].endswith('/current'), 'READONLY_SUBPATH')
        data.update(read_only=True, mount_subpath='current', mount_destination=str(base))
    else:
        check({p.name for p in SEAT.iterdir()} == {'current', 'runtime.zip', 'employee.zip'}, 'SEAT_CONTENT')
        data['archives'] = {n: sha256(SEAT / (n + '.zip')) for n in ('runtime', 'employee')}
        check(data['archives'] == {n: release[n + '_sha256'] for n in ('runtime', 'employee')}, 'SEAT_ARCHIVES')
    return data


if __name__ == '__main__':
    check((os.getuid(), os.getgid()) == (65534, 65534), 'EXEC_UID')
    if sys.argv[1:] == ['empty']:
        entries = sorted(p.name for p in SEAT.iterdir())
        check(not entries, 'SEAT_NOT_EMPTY')
        data = {'entries': entries, 'uid': os.getuid(), 'gid': os.getgid()}
    elif len(sys.argv) == 3 and sys.argv[1] in ('seat', 'worker') and re.fullmatch('[a-f0-9]{64}', sys.argv[2]):
        worker = sys.argv[1] == 'worker'
        data = observe(RUNNING if worker else SEAT / 'current', sys.argv[2], worker=worker)
    else:
        sys.exit('usage: observe.py empty | seat DIGEST | worker DIGEST')
    print(json.dumps(data, sort_keys=True))
