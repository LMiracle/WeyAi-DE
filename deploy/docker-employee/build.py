"""Build offline from the exact cached Linux/amd64 Python/glibc substrate."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess as sp
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = 'sha256:77262629b92463a917a160877f2a20212455866052a78536ef411f1cf2ad8d6d'
DOCKER = ('docker', '--context', 'desktop-linux')
PIN = dict(
    exe='ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8',
    native='23048ee9bb5ee3bc20bce334b2fc7d3b5ad9c6b17028d0d40c2c54e199f0b826',
    system='dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487',
)


def stage(tar, name, data, mode=0o444):
    info = tarfile.TarInfo(name)
    info.size, info.mode = len(data), mode
    tar.addfile(info, io.BytesIO(data))


def run(*args, **kwargs):
    return sp.check_output(args, timeout=240, **kwargs)


def build(tag, *, targeted_pair=False):
    inspect = lambda ref: json.loads(run(*DOCKER, 'image', 'inspect', ref))[0]
    base = inspect(BASE)
    if (base['Id'], base['Os'], base['Architecture']) != (BASE, 'linux', 'amd64'):
        raise SystemExit('OFFLINE_BASE_PIN')
    tags = run(*DOCKER, 'image', 'ls', '--format', '{{.Repository}}:{{.Tag}}').decode().splitlines()
    if tag in tags:
        raise SystemExit('OUTPUT_TAG_EXISTS')
    if run(*DOCKER, 'context', 'inspect', 'desktop-linux', '--format', '{{.Endpoints.docker.Host}}').strip() != b'npipe:////./pipe/dockerDesktopLinuxEngine':
        raise SystemExit('OFFLINE_BUILD_CONTEXT')
    crypto = run('wsl.exe', '-d', 'Ubuntu-22.04', '--exec', '/usr/bin/python3', '-IB', '-', input=(HERE / 'offline_crypto.py').read_bytes())
    cache = ROOT / 'qa/validation/runtime-bundle/input'
    dsh = cache / 'm0-linux-runtime-20261208-010324/dist'
    exe = 'deepseek-harness-sdk-runtime-linux-x64'
    native = 'immutable-native/node-addon-require-builtin-linux-x64-gnu/0.1.10/linux-x64-gnu/linux-x64-gnu-napi-v9.node'
    system = PIN['system'] + '/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'
    sources = ('de-client/service/tenant_worker.py', 'de-client/service/retained_turn.py', 'de-client/distribution/tenant_profile_receiver.py',
               'de-client/employee/engine.py', 'de-client/employee/employee.py', 'deploy/docker-employee/seat.py')
    version = 'employee-pair-v1' if targeted_pair else 'employee-v1'
    scratch = Path(os.environ['LOCALAPPDATA']) / 'hermes/cache/scratch'
    scratch.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='de-docker-build-', dir=scratch) as work:
        context = Path(work) / 'context.tar'
        with tarfile.open(context, 'w') as tar:
            stage(tar, 'Dockerfile', (HERE / 'Dockerfile').read_bytes())
            for path in map(Path, sources):
                stage(tar, 'service/' + path.name, (ROOT / path).read_bytes().replace(b'\r\n', b'\n'))
            if targeted_pair:
                stage(tar, 'service/seat_pairing.py', (HERE / 'seat_pairing.py').read_bytes().replace(b'\r\n', b'\n'))
                native_source = (ROOT / 'de-client/service/tenant_pairing_im.py').read_bytes().replace(b'\r\n', b'\n')
                upstream = b'from tenant_activation import canon, ident, unique_object\n'
                if native_source.count(upstream) != 1:
                    raise SystemExit('OFFLINE_PAIR_ADAPTER_IMPORT')
                # Reuse the exact fixed-route client. Do not ship the WSL
                # activation broker or any of its process/namespace plumbing.
                stage(tar, 'service/tenant_pairing_im.py', native_source.replace(
                    upstream, b'from seat import enc as canon, ident, unique as unique_object\n'))
            with tarfile.open(fileobj=io.BytesIO(crypto)) as deps:
                for member in deps:
                    if not member.isfile() or not re.fullmatch(r'[A-Za-z0-9_/.-]+', member.name) or '..' in Path(member.name).parts:
                        raise SystemExit('OFFLINE_DEPENDENCY_LAYOUT')
                    stage(tar, 'crypto/' + member.name, deps.extractfile(member).read())
            for key, path, source in [('exe', exe, dsh / exe), ('native', native, dsh / native),
                                       ('system', 'pkg/' + system, cache/'wey-de-sdk-system-aa3'/system)]:
                data = source.read_bytes()
                if hashlib.sha256(data).hexdigest() != PIN[key]:
                    raise SystemExit('OFFLINE_DSH_PIN')
                stage(tar, 'runtime/' + path, data, 0o555 if key == 'exe' else 0o444)
        # Classic builder consumes only the local image store. BuildKit's
        # FROM resolution can open a registry request even with --pull=false.
        env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'PATH', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP') if k in os.environ}
        with context.open('rb') as raw:
            sp.run((*DOCKER, 'build', '--pull=false', '--network=none', '--build-arg', 'BASE=' + BASE,
                    '--build-arg', 'EMPLOYEE_IMAGE=' + version, '--tag', tag, '-'),
                   env=dict(env, DOCKER_BUILDKIT='0'), stdin=raw, check=True, timeout=300)
    image = inspect(tag)
    if (image['Os'], image['Architecture'], image['Config']['Labels'].get('com.weyai.de.image')) != ('linux', 'amd64', version):
        raise SystemExit('OFFLINE_IMAGE_LAYOUT')
    return image['Id']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag', default='weyai-de-docker-employee:local-' + uuid4().hex[:12])
    parser.add_argument('--targeted-pair', action='store_true')
    args = parser.parse_args()
    if not re.fullmatch('weyai-de-docker-employee:local-[a-z0-9][a-z0-9.-]{0,45}', args.tag):
        raise SystemExit('UNSAFE_BUILD_TAG')
    print(json.dumps(dict(image_id=build(args.tag, targeted_pair=args.targeted_pair), tag=args.tag)))
