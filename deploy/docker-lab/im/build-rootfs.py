"""Pack an offline linux/amd64 rootfs from explicitly selected public assets.

Run from the project root in Ubuntu 24.04 WSL. Pass a work directory
below Hermes scratch for the output tar. WSL-local staging is ephemeral RAM
because extracting npm onto Windows-mounted disk is prohibitively slow.
No WSL config, user files, Docker metadata, or environment files are packed.
"""
from pathlib import Path
import re
import platform
import subprocess as sp
import sys
import tarfile
import tempfile

work = Path(sys.argv[1]).resolve()
work.mkdir(parents=True, exist_ok=True)
assert sys.platform == 'linux' and platform.machine() == 'x86_64'
lab = Path('deploy/docker-lab/im').resolve()
local_staging = tempfile.TemporaryDirectory(prefix='weyai-de-lab-r1-im-', dir='/dev/shm')
staged = Path(local_staging.name)
app = staged / 'app'
redis = staged / 'redis'
sp.run([sys.executable, '-I', '-B', 'qa/spikes/t03-im-bridge/materialize.py', app, redis], check=True)

pg = Path('/usr/lib/postgresql/16')
node = Path('/root/.nvm/versions/node/v24.14.1/bin/node')
files = {str(p): p for p in [*(pg / 'bin' / item for item in ('postgres','initdb','pg_isready','psql')), *(Path('/usr/bin') / item for item in ('setpriv','flock','install','locale','chmod','sleep','env')), Path('/bin/bash')]}
files['/bin/sh'] = Path('/bin/bash')
files['/usr/bin/node'] = node
for name in ('redis-server', 'redis-cli'):
    files[f'/usr/bin/{name}'] = redis / 'usr/bin' / name
for name in ('dict_snowball', 'pg_trgm', 'plpgsql'):
    p = pg / 'lib' / f'{name}.so'
    files[str(p)] = p

# Extracted Redis and its private libs come from the checked cache, otherwise
# ELF runtime libs come from the selected Ubuntu userspace, never host identity.
libsdir = redis / 'usr/lib/x86_64-linux-gnu'
for p in list(set(files.values())):
    result = sp.check_output(['env', '-i', f'LD_LIBRARY_PATH={libsdir}', '/usr/bin/ldd', p], text=True)
    for line in result.splitlines():
        if 'not found' in line:
            raise RuntimeError(f'{p.name}: {line.strip()}')
        m = re.match(r'\s*(?:\S+ => )?(/\S+)\s+\(', line)
        if not m:
            continue
        source = Path(m[1]); name = f'/usr/lib/x86_64-linux-gnu/{source.name}' if source.is_relative_to(redis) else str(source)
        files[name] = source

with tarfile.open(work / 'rootfs.tar', 'w', dereference=True) as t:
    def add(source, name, mode=0o644):
        def public(info):
            info.uid = info.gid = 0
            info.uname = info.gname = 'root'
            info.mode = 0o755 if info.isdir() else mode
            return info
        t.add(source, name.lstrip('/'), recursive=False, filter=public)

    def tree(source, dest):
        add(source, dest)
        for p in sorted(source.rglob('*')):
            rel = p.relative_to(source)
            if any('.env' in part for part in rel.parts):
                continue
            mode = 0o755 if p.name == 'esbuild' and p.parent.name == 'bin' else 0o644
            add(p, f'{dest}/{rel.as_posix()}', mode)

    for name, p in sorted(files.items()):
        mode = 0o755 if '/bin/' in name or '.so' in p.name else 0o644
        add(p, name, mode)
    # Public PostgreSQL share assets, not /etc/postgresql or any cluster data.
    tree(Path('/usr/share/postgresql/16'), '/usr/share/postgresql/16')
    add(Path('/usr/share/zoneinfo/Etc/UTC'), '/usr/share/zoneinfo/Etc/UTC')
    add(Path('/usr/share/zoneinfo/Etc/UTC'), '/usr/share/zoneinfo/UTC')
    path = Path('/usr/lib/locale/C.utf8')
    if path.is_dir():
        tree(path, str(path))
    tree(app, '/app')
    for name in ('run.sh', 'im-client', 'client.mjs', 'audit.sql'):
        add(lab / name, '/lab/' + name, 0o755 if name == 'im-client' else 0o644)
    add(lab / 'host.ts', '/app/lab-host.ts')
    import io
    for name, text in {
        'etc/passwd':'root:x:0:0:root:/root:/bin/sh\nim:x:11001:11001:IM sandbox:/state/app:/bin/sh\n',
        'etc/group':'root:x:0:\nim:x:11001:\n',
        'etc/nsswitch.conf':'passwd: files\ngroup: files\nhosts: files\n',
    }.items():
        data = text.encode(); info = tarfile.TarInfo(name); info.size = len(data); info.mode = 0o644
        t.addfile(info, io.BytesIO(data))
    for name in ('state','run','tmp','imwire','root'):
        info = tarfile.TarInfo(name); info.type = tarfile.DIRTYPE; info.mode = 0o755
        t.addfile(info)
print('offline rootfs:', work / 'rootfs.tar')
