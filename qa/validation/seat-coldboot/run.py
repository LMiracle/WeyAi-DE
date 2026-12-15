"""Launch only the local WSL namespace test; store a fresh public receipt per run."""
import argparse
import importlib.util
import json
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify as v

H, R = v.HERE, v.ROOT
Q = H.parent
E = R/'qa/evidence'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


old = load('verified_package', Q/'im-link-package/run.py')
c = old.c


def host():
    paths = ('/run/netns/weyai-de', '/run/netns/weyai-de-im-egress', '/etc/weyai-de/seat-network.json',
             *v.MODULES.values(), *('/etc/systemd/system/'+x for x in
             ('multi-user.target.wants/'+v.WORKER, 'sockets.target.wants/'+v.SOCKET)))
    probe = '''import json,os,subprocess,sys
r=subprocess.check_output(['findmnt','-n','-o','TARGET,SOURCE,PROPAGATION','-T','/run'])
n=subprocess.check_output(['ip','-j','link','show']); print(json.dumps([r.decode(),[os.path.lexists(x) for x in sys.argv[1:]],any(x['ifname']=='deuplink0' for x in json.loads(n))]))'''
    p = c.wsl([*c.CLEAN, '/usr/bin/python3', '-IB', '-c', probe, *paths], 25)
    v.need(p.returncode == 0, 'HOST_PROBE')
    return old.host(), json.loads(p.stdout)


def inventory(probe=False):
    prior = E/'verify13-imlinkpkg-9ca2a5f4f92283c7/receipt.json'
    frozen = json.loads(prior.read_bytes())['inputs']
    more = {v.HOST_DEB, v.LINK_DEB, *c.FROZEN, prior.relative_to(R).as_posix(),
            'qa/evidence/verify13-hostpkg-4283cfdc96fe931a/receipt.json',
            'qa/evidence/verify13-ssh-release-1b2d216b31233c33/receipt.json',
            'qa/evidence/verify13-server-release-d5260fe4235df04d/review.json',
            'qa/validation/im-link-package/run.py', 'qa/validation/im-link-package/scenario.py',
            'qa/validation/im-link-package/test_deb.py',
            'de-client/service/packaging/build_host.py'}
    more |= {(H/n).relative_to(R).as_posix() for n in ('run.py','verify.py','guest.py','scenario.py','README.md')}
    if not probe:
        more |= {v.SEAT_SRC+n for n in v.MODULES}
    files = c.inventory(sorted(set(frozen)|more))
    v.need(all(files[path]['sha256'] == rec['sha256'] for path,rec in frozen.items()), 'OLD_VERIFIED_INPUT_CHANGED')
    v.need(all(files[path]['sha256'] == pin for path,pin in v.PINS.items()), 'PACKAGE_SHA256')
    return files


def run(probe):
    v.need(sys.platform == 'win32' and __debug__, 'NEED_WINDOWS_PYTHON')
    nonce = secrets.token_hex(8)
    scope = 'weyai-qa-'+nonce
    out = E/('verify13-seatboot-'+nonce)
    out.mkdir()
    print(out.relative_to(R).as_posix(), flush=True)
    before = inputs = None
    rows = []
    report = dict(status='FAIL', mode='guest-probe' if probe else 'coldboot', scope=scope, exit=None)
    try:
        before, inputs = host(), inventory(probe)
        report['inputs'] = inputs
        oldhost, extra = before
        v.need(oldhost[1] == [1, False, False, False, False] and oldhost[0][0]['worker'] != 0 and
               oldhost[0][0]['observer'] != 0 and not oldhost[0][0]['unit'] and
               oldhost[0][0]['package'] != 0 and not any(extra[1]) and not extra[2], 'HOST_NOT_CLEAN')
        args = ['/usr/bin/systemd-run', '--scope', '--quiet', '--collect', '--unit='+scope,
                '--property=Delegate=yes', '--property=TasksMax=384', '--property=MemoryMax=3G',
                *c.CLEAN, '/usr/bin/timeout', '-k', '5', '250', '/usr/bin/unshare', '--mount', '--propagation',
                'private', '--uts', '--net', '--pid', '--fork', '--kill-child', '--mount-proc',
                '/usr/bin/python3', '-IB', 'qa/validation/seat-coldboot/scenario.py', scope,
                'probe' if probe else 'full', *oldhost[0][0]['ns']]
        if not probe:
            args.extend(inputs[v.SEAT_SRC+n]['sha256'] for n in v.MODULES)
        p = c.wsl(args, 270)
        report['exit'] = p.returncode
        for line in p.stdout.splitlines():
            if line.startswith(b'{'):
                row = json.loads(line)
                v.need(type(row) is dict and set(row) == {'stage', 'data'}, 'EVENT_SCHEMA')
                rows.append(row)
        report['bootstrap'] = [line[:240] for line in p.stderr.decode(errors='replace').splitlines()
                               if line.startswith(('unshare:', 'systemd-run:', 'timeout:', 'Failed to start transient'))]
        if p.returncode == 0 and not probe:
            v.check_rows(rows, inputs)
    except Exception as exc:
        tag = str(exc) if type(exc) is RuntimeError and re.fullmatch('[A-Za-z0-9_-]{1,100}', str(exc)) else None
        report['error'] = dict(type=type(exc).__name__, tag=tag, errno=getattr(exc,'errno',None))
    finally:
        if before is not None and inputs is not None:
            try:
                deadline = time.monotonic()+10
                while True:
                    p = c.wsl(['/usr/bin/systemctl','show','--property=LoadState','--value',scope+'.scope'], 12)
                    report['scope_collected'] = p.returncode == 0 and p.stdout.strip() == b'not-found'
                    if report['scope_collected'] or time.monotonic() >= deadline:
                        break
                    time.sleep(.25)
                report.update(host_unchanged=before==host(), inputs_unchanged=inputs==inventory(probe))
            except Exception as exc:
                report['cleanup_error'] = dict(type=type(exc).__name__, errno=getattr(exc,'errno',None))
        raw = b''.join((json.dumps(row, sort_keys=True)+'\n').encode() for row in rows)
        events = out/'events.jsonl'
        events.write_bytes(raw)
        report['events_sha256'] = v.digest(events)
        report['stages'] = [row['stage'] for row in rows]
        if (report['exit'] == 0 and all(report.get(k) for k in ('scope_collected','host_unchanged','inputs_unchanged'))
                and not report.get('error')):
            if not probe:
                report['status'] = v.PASS
            elif report['stages'] == ['isolated','cold_gate','probe','teardown','cold_gate','probe','teardown']:
                report['status'] = 'PASS_GUEST_PREREQUISITES_ONLY'
        (out/'receipt.json').write_text(json.dumps(report, indent=2, sort_keys=True)+'\n', encoding='utf-8')
        print(report['status'], 'exit', report['exit'], 'stages', report['stages'], flush=True)
        if report['status'] == 'FAIL':
            print('error', report.get('error'), 'bootstrap', report.get('bootstrap'), 'scenario',
                  [row['data'] for row in rows if row['stage'] in ('failure','boot_error')], flush=True)
    if report['status'] == v.PASS:
        print(json.dumps(v.readback(out), sort_keys=True))
    return 2 if report['status'] == 'FAIL' else 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--probe', action='store_true', help='Only boot two bare fixture managers; never run product')
    mode.add_argument('--verify', type=Path, help='Read back a completed cold-boot receipt without WSL')
    a = parser.parse_args()
    if a.verify:
        print(json.dumps(v.readback(a.verify), sort_keys=True))
    else:
        sys.exit(run(a.probe))
