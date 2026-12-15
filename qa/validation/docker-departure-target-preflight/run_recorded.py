"""Record an append-only isolated gate attempt. Run from the project root with -IB."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
SOURCES = ('de-server/tenant/docker_target.py', 'de-server/tenant/docker_departure_inspection.py',
           'de-server/tenant/docker_runtime_docker.py', 'de-server/tenant/store.py',
           'deploy/docker-employee/seat.py', 'deploy/docker-employee/seat_pairing.py',
           'deploy/docker-employee/candidate.json', 'deploy/docker-employee/pair-candidate.json',
           'de-client/distribution/tenant_profile_receiver.py')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory():
    return {rel: sha((ROOT / rel).read_bytes()) if (ROOT / rel).is_file() else None
            for rel in SOURCES + tuple(f.relative_to(ROOT).as_posix() for f in sorted(HERE.glob('*.py')))}


def now():
    return datetime.now(timezone.utc).isoformat()


def record(directory, name, proof):
    with (directory / name).open('x', encoding='utf-8', newline='\n') as file:
        json.dump(proof, file, indent=2, sort_keys=True)
        file.write('\n')


def main(label):
    reasons = {
        '01-contract-red': 'Check the same public contract before adding the snapshot method; absence is capability RED, not behavioral RED.',
        '02-target-green': 'Exercise the target implementation with the frozen synthetic Docker contract; no live daemon.',
        '03-target-refinement': 'Verify tightened constraints and independent digest oracle on synthetic records only.',
        '04-target-final': 'Recheck after final source refinement on the same synthetic preflight gate only.',
    }
    target = (HERE / 'test_preflight.py').relative_to(ROOT).as_posix()
    command = [sys.executable, '-IB', target]
    directory = HERE / 'evidence' / label
    directory.mkdir(parents=True, exist_ok=False)
    before = inventory()
    record(directory, 'before.json', dict(at=now(), command=command, scope='synthetic records only',
                                         cwd=ROOT.as_posix(), reason=reasons[label], inputs=before,
                                         cleanup_plan='No real Docker calls; -B disables bytecode creation; retain evidence.'))
    fail = None
    try:
        completed = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=45)
        output = completed.stdout + completed.stderr
        code = completed.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        fail = type(exc).__name__
        output, code = b'', 125
    with (directory / 'unittest.log').open('xb') as file:
        file.write(output)
    after = inventory()
    unchanged = before == after
    if fail is None and code != 0:
        fail = ('method absent' if b"'DockerTarget' object has no attribute 'departure_snapshot'" in output and
                label == '01-contract-red' else 'see unittest.log')
    record(directory, 'after.json', dict(at=now(), exit=code, failure=fail, inputs=after, unchanged=unchanged,
                                         output_sha256=sha(output), evidence_cleanup='Retained; no fixture resources created or cleaned.'))
    print(output.decode('utf-8', errors='replace'), end='')
    return code if unchanged else 126


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))
