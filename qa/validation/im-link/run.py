"""Launch one offline, disposable WSL2 run and retain an independently named receipt."""
import hashlib
import json
import os
import secrets
import subprocess as sp
import sys
from pathlib import Path

H = Path(__file__).resolve().parent
R = H.parents[2]
PRODUCT = 'de-client/transport/im-link/im_link.py'
FROZEN = (
    'qa/evidence/verify13-hostpkg-4283cfdc96fe931a/weyai-de-worker-host_0.1.0~pilot1-1_amd64.deb',
    'qa/evidence/verify13-bundle-20261208T145408Z-2b6a14/artifact/candidate.zip',
    'qa/evidence/verify13-bundle-20261208T145408Z-2b6a14/registration/local-test-root.der',
    'qa/evidence/verify13-installed-211004c2b9c85815/layer/employee.zip',
    'qa/evidence/verify13-installed-211004c2b9c85815/layer/root.der',
)
SOURCES = (PRODUCT, 'de-client/service/resident.py', 'qa/validation/im-link/scenario.py',
           'qa/validation/im-link/tls_fixture.py', 'qa/validation/im-link/run.py',
           'qa/validation/resident/scenario.py', 'qa/validation/resident/im-start.sh',
           'qa/validation/systemd-worker/isolated_manager.py', 'qa/validation/host-package/isolated.py',
           'qa/spikes/t03-im-bridge/host.ts', 'qa/spikes/t03-im-bridge/materialize.py')
CLEAN = ['/usr/bin/env', '-i', 'PATH=/usr/sbin:/usr/bin:/sbin:/bin', 'LANG=C.UTF-8']
EXPECTED = ['isolated', 'installed', 'cumora_ready', 'isolated_routes', 'tls_negative', 'tls_negative', 'tls_negative',
            'resident_ready', 'user_history', 'resident_stopped', 'device_revoked', 'sql_readback', 'complete']


def inventory(names):
    result = {}
    for name in names:
        with (R / name).open('rb') as f:
            s = os.fstat(f.fileno())
            result[name] = dict(sha256=hashlib.file_digest(f, 'sha256').hexdigest(),
                                size=s.st_size, mtime_ns=s.st_mtime_ns)
    return result


def wsl(args, timeout):
    env = {k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','PATH','USERPROFILE','LOCALAPPDATA','WINDIR','COMSPEC'}}
    return sp.run(['wsl.exe', '-d', 'Ubuntu-22.04', '-u', 'root', '--exec', *args], cwd=R, env=env,
                  timeout=timeout, capture_output=True)


def host():
    code = """import json,os,subprocess as s
from pathlib import Path as P

def ip(*a):
    return json.loads(s.check_output(['/usr/sbin/ip','-j',*a]))

print(json.dumps(dict(ns=[os.readlink('/proc/self/ns/'+k) for k in ('mnt','uts','net','pid')],
      interfaces=[dict(index=x['ifindex'],name=x['ifname']) for x in ip('link','show')],
      routes_v4=ip('-4','route','show','table','all'),routes_v6=ip('-6','route','show','table','all'),
      hostname=os.uname().nodename,unit=P('/usr/lib/systemd/system/weyai-de-worker.service').exists(),
      pkg=s.run(['dpkg-query','-W','weyai-de-worker-host'],capture_output=True).returncode)))"""
    p = wsl([*CLEAN, '/usr/bin/python3', '-IB', '-c', code], 25)
    if p.returncode:
        raise RuntimeError('WSL_HOST_PROBE_EXIT_'+str(p.returncode))
    return json.loads(p.stdout)


def main():
    if sys.platform != 'win32' or not __debug__ or len(sys.argv) != 1:
        raise SystemExit('Run with Windows Python, without -O.')
    out = R/'qa/evidence'/('verify13-imlink-'+secrets.token_hex(8))
    out.mkdir()
    print(out.relative_to(R).as_posix(), flush=True)
    receipt = dict(status='FAIL', exit=None, launcher_exit=2, stages=[], first_error=None)
    rows = []
    try:
        frozen, sources = inventory(FROZEN), inventory(SOURCES)
        receipt.update(frozen_inputs=frozen, source_inputs=sources, product_sha256=sources[PRODUCT]['sha256'])
        before = host()
        cmd = [*CLEAN, '/usr/bin/timeout', '-k', '5', '260', '/usr/bin/unshare', '--mount', '--propagation', 'private',
               '--uts', '--net', '--pid', '--fork', '--kill-child', '--mount-proc', '/usr/bin/python3', '-IB',
               'qa/validation/im-link/scenario.py', 'scenario', receipt['product_sha256'], *before['ns']]
        receipt['command'] = ['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec',*cmd]
        p = wsl(cmd, 280)
        receipt['exit'] = p.returncode
        # Only retain the scenario's structured public events, plus known pre-instrumentation OS diagnostics.
        for line in p.stdout.splitlines():
            if not line.startswith(b'{'):
                continue
            row = json.loads(line)
            if sorted(row) == ['data', 'stage']:
                rows.append(row)
        receipt['stages'] = [r['stage'] for r in rows]
        receipt['bootstrap_diagnostics'] = [s[:400] for s in p.stderr.decode(errors='replace').splitlines()
                                            if s.startswith(('unshare:', 'timeout:', 'nsenter:', 'setpriv:', 'chroot:'))]
        receipt['first_error'] = next((r for r in rows if r['stage'] in {'failure','command_error','cumora_http_error'}), None)
        receipt['host_unchanged'] = host() == before
        receipt['frozen_inputs_unchanged'] = inventory(FROZEN) == frozen
        receipt['sources_unchanged'] = inventory(SOURCES) == sources
        if (p.returncode == 0 and receipt['host_unchanged'] and receipt['frozen_inputs_unchanged'] and
                receipt['sources_unchanged'] and receipt['stages'] == EXPECTED and receipt['first_error'] is None and
                rows[-1]['data']['status'] == 'PASS_LOCAL_ISOLATED_IM_LINK' and
                rows[-1]['data']['product_sha256'] == receipt['product_sha256']):
            receipt.update(status=rows[-1]['data']['status'], launcher_exit=0)
    except Exception as exc:
        if receipt['first_error'] is None:
            receipt['first_error'] = dict(stage='launcher', data=dict(type=type(exc).__name__, errno=getattr(exc, 'errno', None)))
    finally:
        (out/'events.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=True)+'\n' for r in rows), encoding='utf-8')
        (out/'receipt.json').write_text(json.dumps(receipt, ensure_ascii=True, indent=2)+'\n', encoding='utf-8')
        print(receipt['status'], 'scenario_exit', receipt['exit'], 'stages', receipt['stages'], flush=True)
        if receipt['first_error'] or receipt.get('bootstrap_diagnostics'):
            print(json.dumps(dict(first_error=receipt['first_error'], bootstrap=receipt.get('bootstrap_diagnostics')), ensure_ascii=True), flush=True)
    return receipt['launcher_exit']


if __name__ == '__main__':
    sys.exit(main())
