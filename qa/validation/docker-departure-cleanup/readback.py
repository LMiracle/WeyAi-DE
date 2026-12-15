"""Read retained gate evidence without invoking the tests or touching Docker/native state."""
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = 'de-server/tenant/docker_departure_cleanup.py'
TEST = 'qa/validation/docker-departure-cleanup/test_cleanup.py'


def h(data):
    return sha256(data).hexdigest()


def read(directory):
    before, after = (json.loads((directory/name).read_bytes()) for name in ('before.json', 'after.json'))
    output = (directory/'unittest.log').read_bytes()
    assert before['label'] == after['label'] == directory.name, directory
    assert after['unchanged'] and before['inputs'] == after['inputs'], directory
    assert after['output_sha256'] == h(output), directory
    assert all(after[k] == 0 for k in ('docker_calls', 'native_calls', 'existing_suites')), directory
    names = [n.decode() for n in re.findall(rb'^(test_\w+) \(', output, re.M)]
    assert sorted(set(names)) == sorted(names) == after['test_names'], directory
    return before, after, output


def main():
    traces = {p.name: read(p) for p in sorted((HERE/'evidence').iterdir()) if p.is_dir()}
    assert len(traces) == len({before['input_set_sha256'] for before, _, _ in traces.values()})
    pairs = (('07-backing-drift-red', '08-backing-drift-green', b'test_rejects_same_metadata_backing_replacement_since_preflight'),
             ('09-fence-lineage-red', '10-fence-lineage-green', b'test_frozen_backing_is_bound_to_signed_durable_fence'))
    for low, high, name in pairs:
        red, green = traces[low], traces[high]
        assert red[1]['child_exit'] == 1 and green[1]['child_exit'] == 0
        assert red[0]['dependency_sha256'] == green[0]['dependency_sha256']
        assert b'FAIL: '+name in red[2] and name.decode() in green[1]['test_names']
        assert {p for p, value in red[0]['inputs'].items() if green[0]['inputs'][p] != value} == {SOURCE}
    before, after, output = traces[pairs[-1][1]]
    assert all(h((ROOT/p).read_bytes()) == sha for p, sha in before['inputs'].items())
    count = int(re.search(rb'Ran (\d+) tests', output).group(1))
    assert count == len(after['test_names']) and output.rstrip().endswith(b'OK')
    tenant = ROOT/'de-server/tenant'
    assert not any('docker_departure_cleanup' in p.read_text(encoding='utf-8') for p in tenant.glob('*.py')
                   if p.name != Path(SOURCE).name)
    assert 'docker_departure_protocol' not in (tenant/'docker_target.py').read_text(encoding='utf-8')
    print(json.dumps(dict(unique_attempts=len(traces), final_tests=count, exit=after['child_exit'],
                          source_sha256=before['inputs'][SOURCE], assertion_sha256=before['inputs'][TEST],
                          output_sha256=after['output_sha256'], behavioral_pairs=len(pairs),
                          production_wiring=False), sort_keys=True))


if __name__ == '__main__':
    main()
