"""Isolated Docker smoke. Uses no real project volumes, credentials, or Cumora traffic."""
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
E = ROOT / 'qa/evidence'
IMAGE = 'weyai-de-lab-r1-worker:local'
D = ['docker', '--context', 'desktop-linux']
PY = ['/usr/bin/python3', '-IB']


def docker(*args, data=None):
    return subprocess.run(D + list(args), input=data, stdout=subprocess.PIPE, check=True, timeout=120).stdout.decode().strip()


def bind(p, dest):
    return ['--mount', f'type=bind,source={p.as_posix()},target={dest},readonly']


def volume(name, dest):
    return ['--mount', f'type=volume,source={name},target={dest}']


def main():
    project = 'weyai-de-worker-smoke-' + secrets.token_hex(4)
    volumes = {key: project + '-' + key for key in ('release', 'imwire', 'boot')}
    smoke = '/opt/wey-lab/smoke_container.py'
    source = bind(HERE / 'smoke_container.py', smoke)
    wire = None
    scratch = Path(os.environ['LOCALAPPDATA']) / 'hermes/cache/scratch'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=project, dir=scratch) as directory:
        overlay = Path(directory) / 'compose.smoke.json'
        overlay.write_text(json.dumps({'volumes': {k: {'name': v} for k, v in volumes.items()},
                                       'services': {'worker': {'restart': 'no'}}}), encoding='ascii')
        compose = ('compose', '--env-file', str(HERE / 'compose.env.empty'), '-p', project,
                   '-f', str(HERE / 'compose.yml'), '-f', str(overlay))
        allocated = []
        try:
            for v in volumes.values():
                docker('volume', 'create', v)
                allocated.append(v)
            bundle = E / 'verify13-bundle-20261208T145408Z-2b6a14'
            receipt = E / 'verify13-server-release-d5260fe4235df04d'
            inputs = {'receiver.py': ROOT / 'de-server/release/receiver.py',
                      'install.py': ROOT / 'de-client/distribution/install.py',
                      'employee_release.py': ROOT / 'de-client/distribution/employee_release.py',
                      'approved.json': receipt / 'admin-readback.json',
                      'runtime.zip': bundle / 'artifact/candidate.zip',
                      'employee.zip': E / 'verify13-installed-211004c2b9c85815/layer/employee.zip',
                      'runtime.der': bundle / 'registration/local-test-root.der',
                      'employee.der': receipt / 'enrolled-employee-public.der',
                      'registration.json': bundle / 'registration/seat.json'}
            mounts = []
            for name, path in inputs.items():
                # Copy bytes, not restrictive DrvFS metadata on archived public test artifacts.
                staged = Path(directory) / name
                shutil.copyfile(path, staged)
                mounts.extend(bind(staged, '/trusted/' + name))
            safe_run = ['run', '--rm', '--pull=never', '--read-only', '--network', 'none', '--cap-drop', 'ALL',
                        '--security-opt', 'no-new-privileges', '--entrypoint', PY[0]]
            print(docker(*safe_run, '--hostname', 'A-test-linux', '--tmpfs', '/tmp:rw,nosuid,nodev,noexec,mode=1777',
                         *volume(volumes['release'], '/seat'), *source, *mounts, IMAGE, '-IB', smoke, 'prepare'), flush=True)
            digest = json.loads(inputs['approved.json'].read_bytes())['digest']
            fixture = json.dumps(dict(release=digest, computer='smoke-device', device_token='intentionally-invalid-fixture',
                                      im_base='http://127.0.0.1:18443', model_base='http://127.0.0.1:18444/v1')).encode()
            docker(*safe_run, '-i', *volume(volumes['boot'], '/run/wey-boot'), IMAGE, '-IB', '-c',
                   'import os,sys; os.umask(0o077); open("/run/wey-boot/boot.json", "xb").write(sys.stdin.buffer.read())', data=fixture)
            wire = docker('run', '--detach', '--pull=never', '--read-only', '--network', 'none', '--cap-drop', 'ALL',
                          '--security-opt', 'no-new-privileges', *volume(volumes['imwire'], '/run/imwire'), *source,
                          '--entrypoint', PY[0], IMAGE, '-IB', smoke, 'wire')
            docker(*compose, 'up', '--detach', '--pull', 'never', '--wait', '--wait-timeout', '20', 'relay')
            print(docker(*compose, 'run', '--no-deps', '--rm', '-T', '--user', '65534:65534',
                         '--entrypoint', PY[0], '-v', HERE.joinpath('smoke_container.py').as_posix() + ':' + smoke + ':ro',
                         'worker', '-IB', smoke, 'probe'), flush=True)
            docker(*compose, 'up', '--no-start', '--no-deps', '--pull', 'never', 'worker')
            worker = docker(*compose, 'ps', '-aq', 'worker')
            assert len(worker.splitlines()) == 1 and worker
            config = json.loads(docker('inspect', worker))[0]
            assert config['HostConfig']['ReadonlyRootfs'] and config['HostConfig']['NetworkMode'].startswith('container:')
            assert {m['Destination'] for m in config['Mounts'] if not m['RW']} == {'/run/wey-boot', '/opt/weyai-de/running'}
            state, = [m['Name'] for m in config['Mounts'] if m['Destination'] == '/var/lib/weyai-de-worker']
            read_state = ('import os,sqlite3; p="/state/origins.sqlite"; st=os.stat(p); '
                          'db=sqlite3.connect("file:"+p+"?mode=ro", uri=True); '
                          'assert db.execute("select count(*) from origin").fetchone()==(0,); print(st.st_ino)')
            visits = []
            for command in ('start', 'restart'):
                docker(command, worker)
                assert docker('wait', worker) == '2'
                visits.append(docker(*safe_run, '--user', '65534:65534', '--mount',
                                     f'type=volume,source={state},target=/state,readonly', IMAGE,
                                     '-IB', '-c', read_state))
            assert visits[0].isdigit() and visits[0] == visits[1]
            stopped = [json.loads(line) for line in docker('logs', worker).splitlines()]
            assert stopped == [{'event': 'stopped', 'code': 'IM_HTTP_403'}] * 2, stopped
            print('worker_start_and_restart=expected_IM_refusal_after_boot state_inode_preserved=1', flush=True)
        finally:
            docker(*compose, 'down', '--volumes')
            if wire:
                docker('rm', '-f', wire)
            if allocated:
                docker('volume', 'rm', *allocated)


if __name__ == '__main__':
    main()
