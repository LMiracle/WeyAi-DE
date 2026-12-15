"""Offline standalone exercise. Mount exact files only. Run on Windows with local Docker Desktop."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import secrets
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / 'runtime-bundle'))
from sandbox import sandbox

BASE = ROOT / 'qa/evidence/verify13-bundle-20261208T145408Z-2b6a14'
RUNTIME = BASE / 'artifact/candidate.zip'
EXPECTED = '46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b'
CLI = ROOT / 'de-client/distribution/employee_release.py'

def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replay', metavar='LOCAL_FIXTURE_ISSUANCE', help='reuse the frozen ZIP and pubkey from a previous local QA issuance')
    args = parser.parse_args()
    if args.replay and not re.fullmatch(r'fixture-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{6}', args.replay):
        parser.error('local issuance name required')
    out = HERE / 'evidence' / ('fixture-' + datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3))
    out.mkdir(parents=True)
    origin = (out.parent / args.replay) if args.replay else out
    issued = origin / 'issued'
    if not args.replay:
        issued.mkdir()
    print(out, flush=True)
    fixed = [(CLI, '/trusted/release.py', False), (RUNTIME, '/runtime.zip', False)]
    src = [(HERE / 'fixture' / n, '/inputs/' + n, False) for n in ('employee.py', 'engine.py')]
    receipt = dict(scope='independent-fixture; no employee application or model executed', status='INCOMPLETE', stages={}, runtime_before=sha(RUNTIME), cli_sha256=sha(CLI))
    def stage(name, mounts, args, host='A-test-linux'):
        rc = sandbox(out, name, fixed + mounts, args, hostname=host)
        receipt['stages'][name] = rc
        if rc:
            raise RuntimeError(name + ': ' + (out / (name + '.stdout')).read_text() + (out / (name + '.stderr')).read_text())
    try:
        assert receipt['runtime_before'] == EXPECTED
        receipt['issuance'] = origin.name
        if args.replay:
            assert origin.resolve().parent == out.parent and issued.resolve().parent == origin
            old = json.loads((origin / 'receipt.json').read_bytes())
            assert old['status'] == 'PASS_COMPANION_FIXTURE_ONLY' and old['stages']['issue'] == 0
            for name, key in [('employee.zip', 'employee_sha256'), ('root.der', 'root_sha256')]:
                assert (issued / name).resolve().parent == issued and sha(issued / name) == old[key]
        else:
            stage('issue', src + [(issued, '/issued', True)], ['/trusted/release.py', 'issue', '/runtime.zip', '/inputs', '/issued'], 'qa-issuer')
        assert {p.name for p in issued.iterdir()} == {'root.der', 'employee.zip'}
        receipt.update(employee_sha256=sha(issued / 'employee.zip'), root_sha256=sha(issued / 'root.der'))
        signed = [(issued / n, '/' + n, False) for n in ('employee.zip', 'root.der')]
        checks = [(HERE / 'checks.py', '/checks.py', False)]
        v1 = [(ROOT / 'de-client/distribution/install.py', '/trusted/v1.py', False), (BASE / 'registration/local-test-root.der', '/v1.der', False), (BASE / 'registration/seat.json', '/v1-seat.json', False)]
        with tempfile.TemporaryDirectory(dir=out, prefix='runtime-seat-') as tmp:
            stage('v1', checks + v1 + [(Path(tmp), '/snapshot', True)], ['/checks.py', 'capture-v1'])
            # Flat temporary transport only: the v1 installer and companion both install on Linux tmpfs.
            active = [(Path(tmp), '/snapshot', False)]
            for name, host in [('matrix', 'A-test-linux'), ('replay', 'A-test-linux'), ('other-host', 'B-test-linux')]:
                stage(name, checks + signed + src + (v1 if name == 'replay' else active), ['/checks.py', name], host)
        assert receipt['employee_sha256'] == sha(issued / 'employee.zip') and receipt['root_sha256'] == sha(issued / 'root.der')
        receipt['runtime_after'] = sha(RUNTIME)
        assert receipt['runtime_after'] == EXPECTED
        receipt['status'] = 'PASS_COMPANION_FIXTURE_ONLY'
    finally:
        (out / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt), flush=True)

if __name__ == '__main__':
    run()
