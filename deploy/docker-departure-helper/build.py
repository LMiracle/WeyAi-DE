"""Offline image builder: local Docker Desktop daemon and allowlisted WSL runtime only."""
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import subprocess as sp
import sys
import tarfile
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ADAPTER = 'de-client/service/tenant_im_departure.py'
ADAPTER_PIN = 'cc51e4cc2c53fdaab63f507d1b74ef6b41098ae0aab41379d101bbefdf4693f8'
STD = Path('/usr/lib/python3.12')
CRYPTO = Path('/usr/local/lib/python3.12/dist-packages')
PY = Path('/usr/bin/python3.12')
DOCKER = ('docker', '--context', 'desktop-linux')
IMAGE = 'weyai-de-docker-im-departure'
LABEL = 'com.weyai.de.image'
VERSION = 'docker-im-departure-inspect-v2'
ENTRY = ['/usr/bin/python3.12', '-IB', '/helper/retire_im.py']


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canon(o):
    return json.dumps(o, sort_keys=True, separators=(',', ':')).encode()


def require(ok, error):
    if not ok:
        raise SystemExit(error)


def members():
    require(sys.platform == 'linux' and platform.machine() == 'x86_64' and sys.version_info[:2] == (3, 12) and
            os.confstr('CS_GNU_LIBC_VERSION') == 'glibc 2.39', 'OFFLINE_RUNTIME_PLATFORM')
    files = {str(PY).lstrip('/'): PY}
    excludes = {'__pycache__', 'test', 'tests', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip',
                'site-packages', 'dist-packages', 'config-3.12-x86_64-linux-gnu'}
    for p in STD.rglob('*'):
        if p.is_file() and not p.is_symlink() and not excludes.intersection(p.relative_to(STD).parts) and p.suffix in ('.py', '.so', '.pem', '.txt') and not p.name.startswith('_tkinter.'):
            files[str(p).lstrip('/')] = p
    for pattern in ('cryptography/**/*', 'cffi/**/*', '_cffi_backend*.so'):
        for p in CRYPTO.glob(pattern):
            if p.is_file() and p.suffix in ('.py', '.so', '.h', '.pyi') and '__pycache__' not in p.parts:
                require(p.resolve() == p, 'OFFLINE_CRYPTO_SYMLINK')
                files[str(p).lstrip('/')] = p
    elfs = [str(p) for p in files.values() if p == PY or p.suffix == '.so']
    ldd = sp.check_output(['/usr/bin/ldd', *sorted(elfs)], text=True, timeout=45, env={'PATH': '/usr/bin:/bin', 'LANG': 'C'})
    require('not found' not in ldd, 'OFFLINE_ELF_CLOSURE')
    for path in re.findall(r'(?:=>\s+|^\s+)(/\S+)\s+\(', ldd, re.M):
        require(path.startswith(('/lib/', '/lib64/', '/usr/lib/')), 'OFFLINE_ELF_LOCATION')
        p = Path(path)
        name = ('lib64/' if path.startswith('/lib64/') else 'lib/x86_64-linux-gnu/') + p.name
        files[name] = p
    return {name: source.read_bytes() for name, source in files.items()}


def pack():
    data = members()
    closure = sha(canon({name: sha(raw) for name, raw in data.items()}))
    expected = (HERE / 'runtime.sha256').read_text('ascii').strip()
    require(closure == expected, 'OFFLINE_RUNTIME_PIN: ' + closure)
    adapter = (ROOT / ADAPTER).read_bytes()
    require(sha(adapter) == ADAPTER_PIN, 'OFFLINE_ADAPTER_PIN')
    data.update({'helper/retire_im.py': (HERE / 'retire_im.py').read_bytes(),
                 'helper/tenant_im_departure.py': adapter,
                 'etc/nsswitch.conf': b'hosts: files\n'})
    with tarfile.open(fileobj=sys.stdout.buffer, mode='w|', format=tarfile.PAX_FORMAT) as tar:
        dirs = {'.'}
        def directory(name):
            if name not in dirs:
                directory(str(PurePosixPath(name).parent))
                info = tarfile.TarInfo(name)
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
                dirs.add(name)
        for name in ('dev', 'proc', 'sys', 'etc', 'boot-data', 'pair-grant', 'retirement-state',
                     'retirement-grant', 'retirement-secrets', 'stopped-proof', 'qa'):
            directory(name)
        for name, raw in sorted(data.items()):
            directory(str(PurePosixPath(name).parent))
            info = tarfile.TarInfo(name)
            info.size = len(raw)
            info.mode = 0o555 if name.startswith(('usr/bin/', 'lib64/')) else 0o444
            tar.addfile(info, io.BytesIO(raw))


def build():
    require(os.name == 'nt', 'WINDOWS_OFFLINE_BUILD_HOST')
    context = sp.check_output((*DOCKER, 'context', 'inspect', 'desktop-linux', '--format', '{{.Endpoints.docker.Host}}'), timeout=20)
    require(context.strip() == b'npipe:////./pipe/dockerDesktopLinuxEngine', 'DOCKER_DESKTOP_CONTEXT')
    tag = IMAGE + ':isolated-' + uuid4().hex[:16]
    # Complete the local tar before any daemon write; no build/pull/registry resolution.
    archive = sp.check_output(('wsl.exe', '-d', 'Ubuntu-22.04', '--exec', '/usr/bin/python3', '-IB',
                               'deploy/docker-departure-helper/build.py', '_pack'), cwd=ROOT, timeout=100)
    ident = sp.check_output((*DOCKER, 'image', 'import', '--platform', 'linux/amd64',
                            '--change', 'ENTRYPOINT ' + json.dumps(ENTRY), '--change', 'USER 0:0',
                            '--change', f'LABEL {LABEL}={VERSION}', '-', tag), input=archive, timeout=120).decode().strip()
    require(re.fullmatch('sha256:[0-9a-f]{64}', ident), 'IMAGE_ID')
    config, = json.loads(sp.check_output((*DOCKER, 'image', 'inspect', ident), timeout=20))
    c = config['Config']
    require((config['Id'], config['Os'], config['Architecture']) == (ident, 'linux', 'amd64') and
            c['Entrypoint'] == ENTRY and c['User'] == '0:0' and c['Labels'] == {LABEL: VERSION} and
            not any(c.get(k) for k in ('Cmd', 'Env', 'Volumes', 'Healthcheck', 'ExposedPorts')) and tag in config['RepoTags'],
            'IM_HELPER_IMAGE_CONFIG')
    print(json.dumps(dict(image_id=ident, tag=tag, archive_sha256=sha(archive), archive_bytes=len(archive),
                          adapter_sha256=ADAPTER_PIN, helper_sha256=sha((HERE / 'retire_im.py').read_bytes()),
                          runtime_sha256=(HERE / 'runtime.sha256').read_text('ascii').strip(),
                          rootfs_layers=config['RootFS']['Layers']), sort_keys=True))


if __name__ == '__main__':
    args = sys.argv[1:]
    if args == ['_fingerprint']:
        print(sha(canon({name: sha(raw) for name, raw in members().items()})))
    elif args == ['_pack']:
        pack()
    elif not args:
        build()
    else:
        raise SystemExit('OFFLINE_BUILD_ARGUMENTS')
