"""Append-only, fingerprinted verifier for this lane; never log private inputs."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
JOURNAL = HERE / 'verification.jsonl'


def write(row):
    row['time'] = datetime.now(timezone.utc).isoformat()
    with JOURNAL.open('a', encoding='utf-8') as f:
        f.write(json.dumps(row, sort_keys=True) + '\n')
        f.flush()
        os.fsync(f.fileno())


def sha(path):
    p = ROOT / path
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('check')
    parser.add_argument('--reason', required=True)
    parser.add_argument('--expected', type=int, default=0)
    parser.add_argument('--limitation', required=True)
    parser.add_argument('--input', action='append', default=[])
    parser.add_argument('--artifact', action='append', default=[])
    i = sys.argv.index('--')
    args = parser.parse_args(sys.argv[1:i])
    cmd = sys.argv[i + 1:]
    inputs = sorted(set(args.input + [HERE.relative_to(ROOT).as_posix() + '/verify.py']))
    common = dict(check=args.check, command=cmd, expected_exit=args.expected, reason=args.reason,
                  limitation=args.limitation, inputs={p: sha(p) for p in inputs})
    rows = [json.loads(line) for line in JOURNAL.read_text(encoding='utf-8').splitlines()] if JOURNAL.exists() else []
    run = uuid.uuid4().hex
    for row in reversed(rows):
        if (row['phase'] == 'after' and row.get('actual_exit') == args.expected == 0 and
                all(row[k] == v for k, v in common.items()) and
                row.get('artifacts') == {p: sha(p) for p in args.artifact}):
            write(dict(common, phase='skipped', run=run, reused=row['run']))
            return 0
    write(dict(common, phase='before', run=run))
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, check=False)
        result = (p.stdout + p.stderr).decode('utf-8', 'replace')
        actual = p.returncode
    except OSError as exc:
        result, actual = str(exc), 127
    # Only pass commands that independently guarantee no credential-bearing output.
    write(dict(common, phase='after', run=run, actual_exit=actual, result=result,
               artifacts={p: sha(p) for p in args.artifact}))
    print(result, end='')
    return 0 if actual == args.expected else 1


if __name__ == '__main__':
    raise SystemExit(main())
