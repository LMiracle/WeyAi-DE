"""Single synthetic gate, recorded append-only. Never invokes Docker or existing suites."""
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import distributions
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
INPUTS = (
    'de-server/tenant/docker_departure_cleanup.py', 'de-server/tenant/docker_runtime_docker.py',
    'de-server/tenant/docker_departure_stop.py', 'de-server/tenant/docker_departure_inspection.py',
    'de-server/tenant/docker_target.py', 'de-server/tenant/store.py',
    'deploy/docker-departure-helper/retire_im.py', 'deploy/docker-employee/candidate.json',
    'deploy/docker-employee/pair-candidate.json',
    'qa/validation/docker-departure-cleanup/test_cleanup.py',
    'qa/validation/docker-departure-cleanup/run_recorded.py',
)


def fingerprint(data):
    return sha256(data).hexdigest()


def inventory(site):
    result = {p: fingerprint((ROOT/p).read_bytes()) if (ROOT/p).is_file() else None for p in INPUTS}
    recorded = {d.metadata['Name']: d.version for d in distributions(path=[str(site)])}
    if recorded != {'cryptography': '46.0.5', 'cffi': '2.1.1', 'pycparser': '3.12'}:
        raise ValueError('use an isolated --target with the three pinned dependency versions')
    for path in sorted(site.rglob('*')):
        if path.is_file() and path.suffix != '.pyc':
            result['dep:'+path.relative_to(site).as_posix()] = fingerprint(path.read_bytes())
    return result


def put(path, value):
    with path.open('xb') as f:
        f.write((json.dumps(value, sort_keys=True, indent=2)+'\n').encode())
        f.flush()
        os.fsync(f.fileno())


def now():
    return datetime.now(timezone.utc).isoformat()


def main(label, site):
    if not re.fullmatch('[a-z0-9][a-z0-9-]{1,59}', label):
        raise ValueError('bad evidence label')
    site = Path(site).resolve(strict=True)
    inputs = inventory(site)
    deps = {p: h for p, h in inputs.items() if p.startswith('dep:')}
    sources = {p: h for p, h in inputs.items() if p in INPUTS}
    signature = fingerprint(json.dumps([sys.version, inputs], sort_keys=True).encode())
    evidence = HERE/'evidence'
    evidence.mkdir(exist_ok=True)
    if any(json.loads(p.read_bytes())['input_set_sha256'] == signature for p in evidence.glob('*/before.json')):
        raise ValueError('duplicate gate inputs; read the existing run without replaying')
    dest = evidence/label
    dest.mkdir()
    test = (HERE/'test_cleanup.py').relative_to(ROOT).as_posix()
    bootstrap = 'import runpy,sys;sys.path.insert(0,sys.argv[1]);sys.argv=sys.argv[2:];runpy.run_path(sys.argv[0],run_name="__main__")'
    cmd = [sys.executable, '-IB', '-c', bootstrap, str(site), test]
    put(dest/'before.json', dict(at=now(), label=label, command=cmd, cwd=ROOT.as_posix(),
                                 input_set_sha256=signature, inputs=sources, dependency_files=len(deps),
                                 dependency_sha256=fingerprint(json.dumps(deps, sort_keys=True).encode()),
                                 scope='synthetic fake host only; no Docker/native commands or existing suites'))
    fault, code = None, None
    try:
        p = subprocess.run(cmd, capture_output=True, cwd=ROOT, timeout=45)
        code, output = p.returncode, p.stdout+p.stderr
    except subprocess.TimeoutExpired as e:
        fault, output = 'timeout', (e.stdout or b'')+(e.stderr or b'')
    except OSError:
        fault, output = 'launch error', b''
    with (dest/'unittest.log').open('xb') as f:
        f.write(output)
        f.flush()
        os.fsync(f.fileno())
    after = inventory(site)
    names = re.findall(rb'^(test_\w+) \(', output, re.M)
    assert len(names) == len(set(names))
    if code and sources[INPUTS[0]] is None and b"ModuleNotFoundError: No module named 'docker_departure_cleanup'" in output:
        fault = 'missing module (capability RED; behavioral assertions not reached)'
    elif code:
        fault = 'nonzero child result; see unittest.log'
    put(dest/'after.json', dict(at=now(), label=label, child_exit=code, failure=fault, unchanged=after == inputs,
                                inputs={p: after[p] for p in INPUTS}, output_sha256=fingerprint(output),
                                test_names=sorted(n.decode() for n in names),
                                docker_calls=0, native_calls=0, existing_suites=0))
    sys.stdout.buffer.write(output)
    return (125 if code is None else code) if after == inputs else 126


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:]))
