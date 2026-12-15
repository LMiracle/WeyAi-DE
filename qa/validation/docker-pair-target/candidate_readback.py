"""Read back the published immutable image and bind it to the retained build and checks."""
import hashlib
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CANDIDATE = ROOT / 'deploy/docker-employee/pair-candidate.json'
OLD = ROOT / 'deploy/docker-employee/candidate.json'
LEDGER = HERE / 'verification.jsonl'
DOCKER = ('docker', '--context', 'desktop-linux')


def readback(*args):
    return subprocess.check_output((*DOCKER, *args), timeout=15, stderr=subprocess.PIPE).decode().strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    c = json.loads(CANDIDATE.read_bytes())
    old = json.loads(OLD.read_bytes())
    rows = [json.loads(x) for x in LEDGER.read_bytes().splitlines()]
    for field, check in [('build_run', 'candidate-build-a'), ('helper_invariants_run', 'image-helper-delta')]:
        before, after = (r for r in rows if r['run'] == c[field])
        assert before['phase'] == 'before' and after['phase'] == 'after'
        assert before['check'] == after['check'] == check and after['expected_exit'] == after['actual_exit'] == 0
        if field == 'build_run':
            receipt, = (json.loads(line) for line in after['result'].splitlines() if line.startswith('{"image_id"'))
            assert receipt == {k: c[k] for k in ('image_id', 'tag')}
        for f, expected in after['inputs'].items():
            # Publishing promotes the manifest (not the image) from built to smoke_passed.
            if f != CANDIDATE.relative_to(ROOT).as_posix():
                assert sha(ROOT / f) == expected, f
    assert c['state'] == 'smoke_passed' and c['context'] == 'desktop-linux'
    assert readback('context', 'inspect', 'desktop-linux', '--format', '{{.Endpoints.docker.Host}}') == 'npipe:////./pipe/dockerDesktopLinuxEngine'
    assert readback('info', '--format', '{{.ID}}') == c['engine_id']
    fmt = '{{json .Id}} {{json .Os}} {{json .Architecture}} {{json (index .Config.Labels "com.weyai.de.image")}}'
    expected = ' '.join(json.dumps(v) for v in (c['image_id'], 'linux', 'amd64', c['image_version']))
    for ref in (c['image_id'], c['tag']):
        assert readback('image', 'inspect', '--format', fmt, ref) == expected
    assert readback('image', 'inspect', '--format', '{{.Id}}', old['tag']) == old['image_id']
    print(json.dumps(dict(image=c['image_id'], tag=c['tag'], manifest_sha256=sha(CANDIDATE),
                          original_manifest_sha256=sha(OLD), state=c['state'])))


if __name__ == '__main__':
    main()
