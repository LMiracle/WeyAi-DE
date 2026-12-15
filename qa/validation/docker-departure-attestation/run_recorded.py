"""Record actual subprocess exits and per-check receipts without overwriting old runs."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TEST = 'qa/validation/docker-departure-attestation/test_attestation.py'
PRODUCT = 'de-server/tenant/docker_departure_attestation.py'
INPUTS = (TEST, PRODUCT, 'de-server/tenant/docker_departure_stop.py', 'de-server/tenant/store.py',
          'deploy/docker-departure-helper/retire_im.py', 'deploy/docker-departure-helper/README.md',
          'qa/validation/docker-departure-stop/evidence/6c1ba31470635a99aca34c446a9669e02779a5da4d37f4b4a021715ab87120d9/result.json')


def utc():
    return datetime.now(timezone.utc).isoformat()


def inputs():
    return {f: sha256((ROOT / f).read_bytes()).hexdigest() if (ROOT / f).is_file() else None for f in INPUTS}


def run(label):
    evidence = HERE / 'evidence'
    evidence.mkdir(exist_ok=True)
    command = [sys.executable, '-IB', TEST]
    with (evidence / f'{label}.json').open('x', encoding='utf-8') as report:
        start, source = utc(), inputs()
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=90)
        records = [json.loads(line) for line in proc.stdout.splitlines()]
        names = {r['check'] for r in records}
        assert len(names) == len(records)
        for row in records:
            row['assertion_exit'] = 0 if row['status'] == 'PASS' else 1
        passes = sum(r['status'] == 'PASS' for r in records)
        result = dict(label=label, started_at=start, ended_at=utc(), command=command, cwd=str(ROOT), python=platform.python_version(),
                      exit=proc.returncode, inputs=source, inputs_unchanged=source==inputs(), checks=records,
                      pass_count=passes, fail_count=len(records)-passes, stderr=proc.stderr.decode('utf-8', 'replace'),
                      status='PASS' if records and proc.returncode==0 and passes==len(records) else 'FAIL',
                      note='No Docker or IM calls; no enforcing lease. Per-check exit is assertion status inside one child.')
        report.write(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('label','exit','pass_count','fail_count','status','inputs_unchanged')}))
    if not records or not result['inputs_unchanged'] or (passes==len(records)) != (proc.returncode==0):
        return 2
    return proc.returncode


if __name__ == '__main__':
    if len(sys.argv)!=2 or not sys.argv[1].replace('-', '').isalnum():
        raise SystemExit(2)
    raise SystemExit(run(sys.argv[1]))
