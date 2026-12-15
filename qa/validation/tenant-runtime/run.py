"""Windows entry point for one private, offline tenant runtime acceptance scope."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
QA = HERE.parent
sys.path.insert(0, str(QA/'release-web'))
from seat_fixture import WSL_ENV, _check_cleanup

ENTRY = 'qa/validation/a02-web/scenario.py "$1"'
SOURCES = (
    'de-client/service/tenant_worker.py', 'de-client/distribution/tenant_profile_receiver.py',
    'de-client/employee/engine.py', 'de-client/employee/employee.py',
    'de-server/tenant/tenant_delivery.py', 'de-server/tenant/employees.py',
    'de-server/tenant/store.py', 'de-server/release/tenant_signer.mjs',
    'de-im/upstream.lock.json', 'de-im/patches/employee-conditional-send.patch',
    'de-im/migrations/group-clock.sql', 'qa/validation/a04-owner/people.py',
    'qa/validation/g01/g_im.py', 'qa/validation/g01/g_seats.py',
    'qa/validation/resident/im-start.sh', 'qa/validation/release-web/seat_fixture.py',
    'qa/spikes/t03-im-bridge/materialize.py', 'qa/spikes/weekly-ui/overlay.py',
)


def namespace_script(source, nonce):
    if not re.fullmatch('[a-f0-9]{16}', nonce) or source.count(ENTRY) != 1:
        raise ValueError('NAMESPACE_TEMPLATE')
    return source.replace(ENTRY, f'qa/validation/tenant-runtime/scenario.py "$1" {nonce}').encode('utf-8')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['accept'])
    mode = parser.parse_args().mode
    if os.name != 'nt' or not __debug__:
        parser.error('run on Windows with Python 3.11+ and without -O')
    paths = [ROOT/p for p in SOURCES]
    paths += [p for d in (HERE, QA/'a02-web') for p in d.iterdir()
              if p.is_file() and p.suffix in ('.py', '.sh', '.ts')]
    for path in paths:
        if not path.is_file():
            parser.error(f'missing {path.relative_to(ROOT).as_posix()}')
    nonce = secrets.token_hex(8)
    unit = f'weyai-tenant-runtime-{nonce}.scope'
    script = namespace_script((QA/'a02-web/namespace.sh').read_text(encoding='utf-8'), nonce)
    wsl = [str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'), '-d', 'Ubuntu-22.04',
           '-u', 'root', '--cd', str(ROOT), '--exec', *WSL_ENV]
    command = [*wsl, '/usr/bin/systemd-run', '--quiet', '--scope', '--unit='+unit,
               '--property=MemorySwapMax=0', '--property=RuntimeMaxSec=360s',
               '--property=TimeoutStopSec=5s', '--', '/usr/bin/unshare', '--mount',
               '--uts', '--pid', '--fork', '--kill-child', '--ipc', '--net', '--mount-proc',
               '--', '/bin/bash', '-s', '--', mode]
    dest = HERE/'evidence'/nonce
    dest.mkdir(parents=True)
    print(dest.relative_to(ROOT).as_posix(), flush=True)
    hashes = {p.relative_to(ROOT).as_posix(): sha(p) for p in paths}
    record = dict(scope=unit, source_sha256=hashes, phases=[], observations={}, cleanup_verified=False)
    namespace = None
    proc = None
    try:
        proc = sp.run(command, input=script, cwd=ROOT, capture_output=True, timeout=390)
        record['scope_exit'] = proc.returncode
    except sp.TimeoutExpired as exc:
        record['supervisor_error'] = 'SCOPE_TIMEOUT'
        # Recover the mount namespace receipt even if the WSL subprocess times out.
        proc = exc
    except KeyboardInterrupt:
        record['supervisor_error'] = 'INTERRUPTED'
    except OSError as exc:
        record['supervisor_error'] = type(exc).__name__
    finally:
        try:
            for line in (getattr(proc, 'stdout', None) or b'').decode('utf-8', errors='replace').splitlines():
                if re.fullmatch(r'@namespace mnt:\[\d+\]', line):
                    namespace = line.split()[1]
                    record['mount_namespace'] = namespace
                elif re.fullmatch(r'@phase [a-z_]{1,50}', line):
                    record['phases'].append(line.split()[1])
                elif line.startswith(('@error ', '@result ', '@observation ')) and len(line) <= 32768:
                    tag, raw = line.split(' ', 1)
                    try:
                        data = json.loads(raw)
                        if type(data) is not dict:
                            raise ValueError('NOT_OBJECT')
                    except ValueError:
                        record['supervisor_error'] = record.get('supervisor_error', 'RECEIPT_FORMAT')
                        continue
                    if tag == '@observation':
                        record['observations'].update(data)
                    else:
                        record[tag[1:]] = data
            if not record.get('result') and not record.get('error'):
                record['shell_error'] = [line for line in (getattr(proc, 'stderr', None) or b'').decode(errors='replace').splitlines()
                                         if re.fullmatch(r'a02-namespace line=\d+ exit=\d+', line)]
            record['sources_unchanged'] = all((ROOT/p).is_file() and sha(ROOT/p) == h for p, h in hashes.items())
        finally:
            try:
                _check_cleanup(wsl, unit, namespace)
                record['cleanup_verified'] = True
            except (RuntimeError, OSError, sp.TimeoutExpired) as exc:
                record['cleanup_error'] = type(exc).__name__
            (dest/'receipt.json').write_text(json.dumps(record, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    passed = bool(namespace and not record.get('supervisor_error') and record.get('scope_exit') == 0 and
                  record.get('sources_unchanged') and record['cleanup_verified'] and
                  record.get('result', {}).get('status') == 'PASS')
    print(json.dumps(dict(status='PASS' if passed else 'FAIL', cleanup=record['cleanup_verified'],
                          phases=record['phases'], error=record.get('error') or record.get('supervisor_error'))))
    return 0 if passed else 2


if __name__ == '__main__':
    sys.exit(main())
