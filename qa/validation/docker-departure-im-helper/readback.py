"""Read-only cross-check of retained Docker helper proof and isolation receipts."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    ledger = HERE / 'verification.jsonl'
    by_id = defaultdict(list)
    for row in map(json.loads, ledger.read_bytes().splitlines()):
        # This reader may itself be wrapped; do not require its unwritten post row.
        if row['stage'] != 'evidence-readback':
            by_id[row['id']].append(row)
    for rows in by_id.values():
        assert [r['phase'] for r in rows] == ['pre', 'post'], [r['id'] for r in rows]
        a, b = rows
        assert a['stage'] == b['stage']
        if 'inputs_sha256' in a: assert a['inputs_sha256'] == b['inputs_sha256']
    posts = [pair[-1] for pair in by_id.values()]
    def latest(stage):
        return [r for r in posts if r['stage'] == stage and r['exit'] == 0][-1]
    verify = latest('docker-fixture-matrix')
    build = latest('scratch-image-build')
    artifact = json.loads(build['stdout'].splitlines()[-1])
    assert re.fullmatch(r'sha256:[0-9a-f]{64}', artifact['image_id'])
    assert digest(ROOT / 'deploy/docker-departure-helper/retire_im.py') == artifact['helper_sha256']
    assert digest(ROOT / 'de-client/service/tenant_im_departure.py') == artifact['adapter_sha256']
    assert (ROOT / 'deploy/docker-departure-helper/runtime.sha256').read_text().strip() == artifact['runtime_sha256']
    summary = json.loads(verify['stdout'].splitlines()[-1])
    assert summary['phase'] == 'fixture-done' and summary['image_id'] == artifact['image_id'] and summary['cleanup']
    assert summary['existing_seat_operations'] == summary['live_native_calls'] == summary['model_calls'] == 0
    cases = [r for r in posts if r['stage'] == 'docker-fixture-case' and r['id'].startswith(summary['run_label'].split('=', 1)[1] + '-')]
    assert len(cases) == summary['cases'] == len({r['case'] for r in cases}) and all(r['exit'] == 0 for r in cases)
    assert summary['fixture_native_wire'] == sum(len(r['native_wire']) for r in cases)
    assert summary['fixture_delete_calls'] == sum(sum(x['method'] == 'DELETE' for x in r['native_wire']) for r in cases)
    for a in cases:
        pre = by_id[a['id']][0]
        assert a['fixture_files_sha256'] == pre['fixture_files_sha256'] and a['peer_id'] == pre['peer_id']
        valid = set(pre['prepared_frames_sha256'].values())
        assert set(a['input_frames_sha256'].values()) <= valid
        assert a['image_id'] == artifact['image_id']
    original = next(r for r in posts if r['stage'] == 'wire-red')
    green = latest('wire-green')
    key = 'qa/validation/docker-departure-im-helper/test_contract.py'
    assert original['exit'] == 1 and original['inputs_sha256'][key] == green['inputs_sha256'][key] == digest(ROOT / key)
    for leaf in ('candidate.json', 'pair-candidate.json'):
        path = 'deploy/docker-employee/' + leaf
        assert original['inputs_sha256'][path] == verify['inputs_sha256'][path] == digest(ROOT / path)
    print(json.dumps(dict(build_id=build['id'], matrix_id=verify['id'], wire_red_id=original['id'],
                          wire_green_id=green['id'], image=artifact, **{k: v for k, v in summary.items() if k != 'image_id'}), sort_keys=True))


if __name__ == '__main__':
    main()
