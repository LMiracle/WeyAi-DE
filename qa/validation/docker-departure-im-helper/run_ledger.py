"""Append pre/post verification receipts; never records private input contents."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LEDGER = HERE / 'verification.jsonl'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def append(row):
    with LEDGER.open('ab', buffering=0) as f:
        f.write(json.dumps(dict(row, utc=datetime.now(timezone.utc).isoformat()), sort_keys=True,
                           ensure_ascii=True, separators=(',', ':')).encode() + b'\n')
        os.fsync(f.fileno())


def run(stage, command, paths):
    handle = uuid.uuid4().hex
    root = dict(id=handle, stage=stage)
    def fingerprint():
        return {p: sha((ROOT / p).read_bytes()) if (ROOT / p).is_file() else None for p in paths}
    append(dict(root, phase='pre', inputs_sha256=fingerprint(), argv=list(command)))
    try:
        proc = subprocess.run(command, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=540)
        stdout, stderr = proc.stdout, proc.stderr
        code = proc.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        stdout = getattr(exc, 'stdout', None) or b''
        stderr = (getattr(exc, 'stderr', None) or b'') + type(exc).__name__.encode()
        code = 124 if isinstance(exc, subprocess.TimeoutExpired) else 127
    # Only run allowlisted-by-lane QA commands that produce safe output. Keep exact identities
    # even if the human display limit is hit; Docker/test manifests are non-secret.
    append(dict(root, phase='post', exit=code, result='PASS' if code == 0 else 'FAIL',
                inputs_sha256=fingerprint(), stdout_sha256=sha(stdout), stderr_sha256=sha(stderr),
                stdout=stdout.decode('utf8', 'replace')[-22000:], stderr=stderr.decode('utf8', 'replace')[-10000:]))
    print(json.dumps(dict(root, exit=code)))
    sys.stdout.buffer.write(stdout)
    sys.stderr.buffer.write(stderr)
    return code


if __name__ == '__main__':
    stop = sys.argv.index('--')
    raise SystemExit(run(sys.argv[1], sys.argv[stop+1:], sys.argv[2:stop]))
