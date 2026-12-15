"""Exclusive, input-addressed runner for one offline evidence experiment."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
IMAGE = 'sha256:e06b554e40ed2bc91abea636478ab760911b5d1d8ad10d9335019a4bedd3510e'
DOCKER = ['docker', '--context', 'desktop-linux']
LABEL = 'qa.weyai.de.fence-evidence'


def seal(path, value):
    with path.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(value, f, indent=2, sort_keys=True)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())


def run(mode):
    sources = {
        'guard': 'de-im/retirement-fence/guard.sql',
        'native': 'de-im/retirement-fence/native/isolation.sql',
        'pair': 'de-im/migrations/employee-targeted-pair.sql',
        'rotation_base': 'de-im/.t02-cache/runtime/server/src/db/migrations/0004-agent-runtime-assignment.ts',
        'rotation': 'de-im/.t02-cache/runtime/server/src/db/migrations/0008-agent-provider-profile.ts',
        'consumer': 'de-server/tenant/docker_departure_attestation.py',
        'consumer_stop': 'de-server/tenant/docker_departure_stop.py',
        'consumer_store': 'de-server/tenant/store.py',
        'consumer_transport': 'de-server/tenant/docker_runtime_docker.py',
    }
    sources.update({p.name: p.relative_to(ROOT).as_posix() for folder in
                    (HERE, ROOT/'de-im/retirement-fence/evidence') for p in folder.iterdir()
                    if p.suffix in ('.py', '.sql', '.sh')})

    def inputs():
        return {p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in sorted(sources.values())}

    before = inputs()
    key = hashlib.sha256(json.dumps([mode, IMAGE if mode == 'pg' else None, before], sort_keys=True).encode()).hexdigest()
    folder = HERE/'runs'/key
    try:
        folder.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        print('NO_REPLAY', key)
        return 3
    name = 'weyde-fence-evidence-'+key[:20]
    seal(folder/'claim.json', dict(mode=mode, inputs=before, image=IMAGE if mode == 'pg' else None,
                                   container=name if mode == 'pg' else None, utc=datetime.now(timezone.utc).isoformat()))
    report = dict(mode=mode, commands=[], image=IMAGE if mode == 'pg' else None, claim=key)
    identify = None
    container = None
    rc = 1

    def command(args, timeout=25, env=None):
        entry = dict(argv=args)
        report['commands'].append(entry)
        try:
            p = subprocess.run(args, cwd=ROOT, capture_output=True, env=env, timeout=timeout)
            entry.update(exit=p.returncode, stdout=p.stdout.decode('utf-8', 'backslashreplace'),
                         stderr=p.stderr.decode('utf-8', 'backslashreplace'))
            return p
        except subprocess.TimeoutExpired as exc:
            entry.update(exit='timeout', stdout=(exc.stdout or b'').decode('utf-8', 'backslashreplace'),
                         stderr=(exc.stderr or b'').decode('utf-8', 'backslashreplace'))
            raise RuntimeError('timeout') from None

    def docker(*args):
        p = command(DOCKER+list(args))
        if p.returncode:
            raise RuntimeError('docker_'+args[0]+'_'+args[1])
        return p.stdout.decode('utf-8').strip()

    def expected(ok, code):
        if not ok:
            raise RuntimeError(code)

    try:
        env = {**os.environ}
        if mode == 'pg':
            expected(docker('context', 'inspect', 'desktop-linux', '--format', '{{.Endpoints.docker.Host}}') ==
                     'npipe:////./pipe/dockerDesktopLinuxEngine', 'nonlocal_context')
            info = docker('image', 'inspect', '--format', '{{.Id}} {{.Os}} {{.Architecture}} {{json .Config}}', IMAGE)
            spec, config = info.split(' {', 1)
            expected(spec == IMAGE+' linux amd64' and not json.loads('{'+config).get('Volumes'), 'image_pin')
            ids = lambda: docker('container', 'ls', '-aq', '--no-trunc', '--filter', 'label='+LABEL+'='+key).split()

            def identify(cid):
                settings = docker('container', 'inspect', '--format',
                                  '[{{json .Id}},{{json .Name}},{{json .Image}},{{json .HostConfig.NetworkMode}},'
                                  '{{json .HostConfig.ReadonlyRootfs}},{{json (index .Config.Labels "'+LABEL+'")}}]', cid)
                return re.fullmatch('[0-9a-f]{64}', cid) and json.loads(settings) == [cid, '/'+name, IMAGE, 'none', True, key]

            expected(not ids(), 'container_collision')
            container = docker('container', 'create', '--name', name, '--label', LABEL+'='+key, '--pull=never',
                '--network=none', '--read-only', '--restart=no', '--no-healthcheck', '--cap-drop=ALL',
                '--cap-add=CHOWN', '--cap-add=DAC_OVERRIDE', '--cap-add=SETUID', '--cap-add=SETGID',
                '--security-opt=no-new-privileges:true', '--ulimit=core=0:0', '--pids-limit=48', '--log-driver=local',
                '--log-opt=max-size=64k', '--log-opt=max-file=1', '--log-opt=compress=false',
                '--tmpfs', '/work:mode=0755,size=128m', '--tmpfs', '/tmp:mode=1777,size=16m',
                '--entrypoint=/bin/bash', IMAGE, '-c',
                'set -eu; install -d -m 0700 /work/pg; install -d -m 0755 /work/socket; '
                ': > /work/pg.hba; : > /work/pg.ident; '
                'node -e \'const fs=require("node:fs");for(const p of process.argv.slice(1))fs.chownSync(p,11001,11001)\' '
                '/work/pg /work/socket /work/pg.hba /work/pg.ident; '
                'pg=/usr/lib/postgresql/16/bin; '
                'pguser=(setpriv --reuid=11001 --regid=11001 --clear-groups --no-new-privs); '
                '"${pguser[@]}" "$pg/initdb" -D /work/pg -U fixture_owner --auth-local=peer '
                '--auth-host=scram-sha-256 --encoding=UTF8 --no-locale >/dev/null; '
                'printf "%s\\n" "local all fixture_owner peer map=fixture" "local all all scram-sha-256" > /work/pg.hba; '
                'printf "%s\\n" "fixture im fixture_owner" > /work/pg.ident; '
                'exec "${pguser[@]}" "$pg/postgres" -D /work/pg -h "" -k /work/socket '
                '-c hba_file=/work/pg.hba -c ident_file=/work/pg.ident '
                '-c unix_socket_permissions=0777 -c track_commit_timestamp=on -c max_connections=20 '
                '-c log_statement=none -c log_min_error_statement=panic')
            expected(identify(container), 'container_identity')
            docker('container', 'start', container)
            env['DE_FENCE_EVIDENCE_CONTAINER'] = container
            env['DE_FENCE_EVIDENCE_CLAIM'] = key
        elif mode != 'load':
            raise RuntimeError('mode')
        p = command([sys.executable, '-IB', str(HERE/'test_evidence.py')], timeout=145, env=env)
        report['test_exit'] = p.returncode
        rc = p.returncode
        if mode == 'pg' and rc == 0:
            checks = [x for x in p.stdout.decode().splitlines() if x.startswith('CHECK ')]
            report['checks'] = checks
            expected(len(checks) == 6, 'unreached_checks')
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        rc = 1
    finally:
        if identify is not None:
            try:
                if container and rc and identify(container):
                    command(DOCKER+['container', 'logs', '--tail', '25', container])
                found = ids()
                expected(len(found) <= 1, 'cleanup_scope')
                for cid in found:
                    expected((container is None or cid == container) and identify(cid), 'cleanup_identity')
                    docker('container', 'rm', '-f', cid)
                report['container_absent'] = not ids()
                expected(report['container_absent'], 'cleanup_absence')
            except Exception as exc:
                report['cleanup_error'] = f'{type(exc).__name__}: {exc}'
                rc = 1
        report['inputs_after'] = inputs()
        report['input_bytes_unchanged'] = before == report['inputs_after']
        report['exit'] = rc if report['input_bytes_unchanged'] else 1
        seal(folder/'result.json', report)
    print(json.dumps({'exit': report['exit'], 'test_exit': report.get('test_exit'), 'checks': len(report.get('checks', [])),
                      'path': (folder/'result.json').relative_to(ROOT).as_posix(), 'error': report.get('error')}))
    return report['exit']


if __name__ == '__main__':
    if sys.argv[1:] not in (['pg'], ['load']):
        sys.exit('usage: python -IB run.py {load|pg}')
    sys.exit(run(sys.argv[1]))
