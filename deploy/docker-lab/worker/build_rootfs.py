"""Build an allowlisted Ubuntu amd64 rootfs tar, offline, inside WSL."""
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import platform
import re
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DEB = ROOT / 'qa/evidence/verify13-hostpkg-4283cfdc96fe931a/weyai-de-worker-host_0.1.0~pilot1-1_amd64.deb'
DEB_SHA = 'b96818d2d4400b87db7c7a9b20bc226a777ab9e3297d05b0c94c95d9f89398bf'
RESIDENT_SHA = '03a77d0b63ce7b5112b5a21d64fc0f300dfc7c4ca95a31c22388f2cbedf14a2c'
RESIDENT = 'opt/weyai-de/service/resident.py'


def need(ok, tag):
    if not ok:
        raise SystemExit(tag)


def frozen_resident():
    need(hashlib.sha256(DEB.read_bytes()).hexdigest() == DEB_SHA, 'HOST_DEB_SHA256')
    payload = subprocess.check_output(['/usr/bin/dpkg-deb', '--fsys-tarfile', DEB])
    with tarfile.open(fileobj=io.BytesIO(payload), mode='r:') as tar:
        entry = tar.getmember('./' + RESIDENT)
        need(entry.isfile(), 'RESIDENT_ENTRY')
        with tar.extractfile(entry) as fd:
            data = fd.read()
    need(hashlib.sha256(data).hexdigest() == RESIDENT_SHA, 'FROZEN_RESIDENT_SHA256')
    source = (ROOT / 'de-client/service/resident.py').read_bytes().replace(b'\r\n', b'\n')
    need(data == source, 'HOST_DEB_SOURCE_DRIFT')
    return data


def build(out):
    need(platform.machine() == 'x86_64' and sys.version_info[:2] == (3, 12), 'REQUIRE_AMD64_UBUNTU_PYTHON_312')
    need(os.confstr('CS_GNU_LIBC_VERSION') == 'glibc 2.39', 'REQUIRE_UBUNTU_GLIBC_239')
    resident = frozen_resident()
    py = Path('/usr/bin/python3.12')
    std = Path('/usr/lib/python3.12')
    bin_names = ('openssl', 'prlimit', 'setpriv', 'sleep', 'stat', 'sha256sum', 'env', 'ls', 'cat')
    programs = {str(py).lstrip('/'): py, 'usr/bin/python3': py, 'bin/sh': Path('/bin/dash')}
    programs.update({f'usr/bin/{n}': Path(f'/usr/bin/{n}') for n in bin_names})
    core = {str(p).lstrip('/'): p for p in std.rglob('*') if p.is_file() and not p.is_symlink()
            and not any(part in {'__pycache__', 'site-packages', 'dist-packages'} for part in p.relative_to(std).parts)}
    elf = set(programs.values()) | set(std.glob('lib-dynload/*.so'))
    elf.add(Path('/usr/lib/x86_64-linux-gnu/libstdc++.so.6'))
    libs = {'lib/x86_64-linux-gnu/libstdc++.so.6': Path('/usr/lib/x86_64-linux-gnu/libstdc++.so.6')}
    listing = subprocess.check_output(['/usr/bin/ldd', *(str(p) for p in sorted(elf))], text=True)
    need('not found' not in listing, 'ELF_DEPENDENCY')
    for name in re.findall(r'(?:=>\s+|^\s+)(/\S+)\s+\(', listing, re.M):
        entry = Path(name)
        dest = ('lib64/' if name.startswith('/lib64/') else 'lib/x86_64-linux-gnu/') + entry.name
        libs[dest] = entry
    for n in ('libdl.so.2', 'libpthread.so.0', 'libresolv.so.2', 'libutil.so.1'):
        libs['lib/x86_64-linux-gnu/' + n] = Path('/usr/lib/x86_64-linux-gnu') / n
    with tarfile.open(out, 'x', format=tarfile.PAX_FORMAT) as tar:
        dirs = {}

        def directory(name, mode=0o755, uid=0, gid=0):
            if name == '.' or name in dirs:
                return
            directory(str(PurePosixPath(name).parent))
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            info.mode, info.uid, info.gid = mode, uid, gid
            tar.addfile(info)
            dirs[name] = True

        def add(name, data, mode=0o644):
            directory(str(PurePosixPath(name).parent))
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))

        for d in ('dev', 'proc', 'sys', 'run/imwire', 'run/wey-boot', 'run/weyai-de', 'opt/weyai-de/running', 'seat'):
            directory(d)
        directory('tmp', 0o1777)
        directory('var/lib/weyai-de-worker', 0o700, 65534, 65534)
        add('etc/passwd', b'root:x:0:0:root:/root:/bin/sh\nnobody:x:65534:65534:nobody:/var/lib/weyai-de-worker:/bin/sh\n')
        add('etc/group', b'root:x:0:\nnogroup:x:65534:\n')
        add('etc/nsswitch.conf', b'passwd: files\ngroup: files\nhosts: files\n')
        for name, path in sorted((programs | libs | core).items()):
            add(name, path.read_bytes(), 0o755 if name in programs or name.startswith('lib64/') else 0o644)
        add(RESIDENT, resident)
        for name in ('launcher.py', 'sidecar.py', 'health.py'):
            add('opt/wey-lab/' + name, (HERE / name).read_bytes())
    print(f'rootfs glibc=2.39 python={platform.python_version()} resident_sha256={RESIDENT_SHA}')


if __name__ == '__main__':
    build(Path(sys.argv[1]))
