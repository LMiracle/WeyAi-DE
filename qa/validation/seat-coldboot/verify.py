"""Read back a sealed public receipt without launching a guest or accessing credentials."""
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORKER = 'weyai-de-worker.service'
LINK = 'weyai-de-im-link.service'
SOCKET = 'weyai-de-im-link.socket'
PREP = 'weyai-de-seat-network.service'
PASS = 'PASS_LOCAL_ISOLATED_SEAT_COLDBOOT'
MAC = '02:00:00:ab:cd:01'
WRONG_MAC = '02:00:00:ab:cd:02'
SRC = '203.0.113.1'
END = '203.0.113.2'
HOST = 'im.qa.invalid'
CASES = ('cold-1', 'missing-ca', 'wrong-parent-mac', 'cold-2')
HOST_DEB = 'qa/evidence/verify13-hostpkg-4283cfdc96fe931a/weyai-de-worker-host_0.1.0~pilot1-1_amd64.deb'
LINK_DEB = 'de-client/dist/pilot1/weyai-de-im-link_0.1.0~pilot1-1_amd64.deb'
PINS = {HOST_DEB: 'b96818d2d4400b87db7c7a9b20bc226a777ab9e3297d05b0c94c95d9f89398bf',
        LINK_DEB: '1e9ef4d181ce159f49b64537f4bf216eca0008fb75a11e8b0e7ee8bf3e45e6ca'}
SEAT_SRC = 'de-client/transport/seat-boot/'
UNIT_DIR = '/usr/lib/systemd/system/'
MODULES = {'prepare.py': '/usr/libexec/weyai-de-seat/prepare.py', PREP: UNIT_DIR+PREP,
           'worker.conf': UNIT_DIR+WORKER+'.d/20-seat-network.conf',
           'socket.conf': UNIT_DIR+SOCKET+'.d/20-seat-network.conf',
           'link.conf': UNIT_DIR+LINK+'.d/20-seat-network.conf'}
COUNTERS = ('tcp_accepts', 'tls_handshakes', 'http_requests', 'sse', 'heartbeat')


def need(ok, tag):
    if not ok:
        raise RuntimeError(tag)


def digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def check_rows(rows, inputs):
    stages = ['isolated', 'installed', 'paired', *[item for _ in CASES for item in ('cold_gate', 'boot', 'teardown')], 'final']
    need([r['stage'] for r in rows] == stages, 'STAGES')
    iso, installed, pair, *tail, final = [r['data'] for r in rows]
    need(iso['initial_interfaces'] == ['lo'] and iso['mount_private'] and iso['provider_requests'] == 0, 'ISOLATION')
    need(installed['debs'] == PINS and all(inputs[k]['sha256'] == v for k,v in PINS.items()) and
         installed['enabled_once'] == [WORKER, SOCKET] and installed['zip_installs'] == 2 and
         installed['published_once'] and installed['dpkg_verified'] and
         installed['modules'] == {v: inputs[SEAT_SRC+k]['sha256'] for k,v in MODULES.items()}, 'INSTALL')
    need(pair['pair_calls'] == pair['assignment_calls'] == pair['tenant_devices_after'] == 1 and
         pair['tenant_devices_before'] == 0 and re.fullmatch('comp-[0-9a-f-]+', pair['device']) and
         pair['release'] == installed['release'], 'PAIR')
    markers, invocations, workers, pid_epochs = set(), set(), set(), set()
    original_scope = None
    previous_counters = None
    previous_seen = None
    for i, case in enumerate(CASES):
        gate, boot, ended = tail[3*i:3*i+3]
        fresh = gate['fresh']
        for data in (gate, boot, ended):
            need(data['case'] == case and data['marker'] == fresh['marker'], 'BOOT_ORDER')
        need(fresh['run_fs'] == 'tmpfs' and fresh['run_shared'] and fresh['preboot_pins_absent'] and
             gate['parent'] == dict(name='deuplink0', kind='veth', up=True, mac=MAC, ipv4=[], default=[], master=None) and
             gate['manager_interfaces'] == ['deuplink0', 'lo'] and gate['peer_address'] == END+'/32' and
             gate['peer_return'] == SRC+'/32' and gate['outer_no_default'], 'BOOT_GATE_'+case)
        need(fresh['ns']['net'] != iso['ns']['net'] and fresh['ns']['mnt'] != iso['ns']['mnt'] and
             fresh['ns']['pid'] != iso['ns']['pid'] and fresh['marker'] not in markers and
             gate['pid_epoch'] not in pid_epochs and gate['fresh_cgroup'], 'BOOT_EPOCH_'+case)
        markers.add(fresh['marker']); pid_epochs.add(gate['pid_epoch'])
        need(gate['ca_present'] == (case != 'missing-ca') and gate['registration'] == dict(
            release=pair['release'], parent='deuplink0', parent_mac=WRONG_MAC if case=='wrong-parent-mac' else MAC,
            source=SRC, endpoint=END) and gate['registration_owner_mode'] == [0, 0, '0600'], 'FAULT_INPUT_'+case)
        if i == 0:
            need(gate['sqlite_inode'] is None, 'PRISTINE_SQLITE')
        else:
            need(gate['sqlite_inode'] == original_scope['inode'], 'SQLITE_REPLACED_'+case)
        need(boot['manager_pid'] == 1 and boot['boot_targets'] == ['active', 'active', 'active'] and
             boot['registration_preserved'] and boot['credential_preserved'] and boot['install_preserved'], 'BOOT_STATE_'+case)
        need(boot['device']['computer'] == pair['device'] and boot['device']['assignment'] == pair['assignment'] and
             boot['device']['employee'] == 'A-sales' and boot['device']['org'] == 'A' and
             boot['device']['tenant_devices'] == 1 and boot['device']['active'], 'PLACEMENT_'+case)
        if previous_counters is not None:
            need(all(boot['im_before'][key] >= previous_counters[key] for key in COUNTERS) and
                 boot['last_seen_before'] == previous_seen, 'IM_BASELINE_'+case)
        need(isinstance(boot['device']['last_seen'], str), 'SQL_TIMESTAMP_'+case)
        delta = {key: boot['im_after'][key] - boot['im_before'][key] for key in COUNTERS}
        need(delta == boot['im_delta'] and boot['im_after']['tls_failures'] == boot['im_before']['tls_failures'], 'IM_DELTA_'+case)
        unit = boot['units']; preparation = unit[PREP]
        need(preparation['MainPID'] == '0' and preparation['ExecMainCode'] == '1' and
             preparation['FragmentPath'] == UNIT_DIR+PREP and preparation['InvocationID'] != '', 'PREP_EXEC_'+case)
        if case in ('cold-1', 'cold-2'):
            need(preparation['Result'] == 'success' and preparation['ExecMainStatus'] == '0' and
                 boot['device']['last_seen'] > boot['last_seen_before'] and
                 boot['device']['status'] == 'online' and boot['device']['version'] == 'weyai-de-resident/1' and
                 delta['sse'] >= 1 and delta['heartbeat'] >= 1 and delta['tcp_accepts'] > 0 and delta['tls_handshakes'] > 0 and
                 boot['im_after']['source_ips'] == [SRC] and boot['im_after']['server_names'] == [HOST] and
                 boot['peer_im_packets'] > 0, 'FRESH_HEARTBEAT_'+case)
            runtime = boot['live']; sqlite = boot['sqlite']
            need(runtime['listener_inode'] == runtime['fd3_inode'] > 0 and runtime['pid1_socket'] and
                 runtime['worker_uid'] > 0 and runtime['link_uid'] > 0 and
                 runtime['link_hardening'] and runtime['worker_ro'] and runtime['link_credentials_ro_match'] and
                 runtime['presence_running'] and runtime['worker_invocation'] not in invocations and
                 runtime['worker_generation'] not in workers and unit[SOCKET]['SubState'] == 'running' and
                 unit[SOCKET]['Triggers'] == LINK and
                 all(unit[key]['ActiveState'] == 'active' and int(unit[key]['MainPID']) > 1 and
                     unit[key]['NRestarts'] == '0' for key in (LINK, WORKER)) and
                 all(unit[key]['FragmentPath'] == UNIT_DIR+key for key in (SOCKET, LINK, WORKER)), 'LIVE_IDENTITY_'+case)
            need(boot['net']['worker_interfaces'] == ['lo'] and boot['net']['worker_routes'] == [] and
                 boot['net']['egress_macvlan'] and boot['net']['egress_v4'] == [SRC+'/32'] and
                 boot['net']['egress_routes'] == [END+'/32'] and boot['net']['no_defaults'] and
                 boot['net']['distinct_namespaces'] and boot['net']['pins_match_pids'] and
                 boot['net']['parent_preserved'], 'NETWORK_'+case)
            need(sqlite['scope_rows'] == 1 and sqlite['exact_assignment'] and sqlite['origin_rows'] == 0, 'SQLITE_'+case)
            invocations.add(runtime['worker_invocation']); workers.add(runtime['worker_generation'])
            if original_scope is None:
                original_scope = sqlite
        else:
            need(preparation['ActiveState'] == 'failed' and preparation['Result'] == 'exit-code' and
                 int(preparation['ExecMainStatus']) > 0 and
                 all(unit[key]['MainPID'] == '0' and unit[key]['ActiveState'] == 'inactive' and
                     unit[key]['ExecMainStartTimestampMonotonic'] == '0' and unit[key]['InvocationID'] == ''
                     for key in (WORKER, LINK)) and
                 unit[SOCKET]['ActiveState'] != 'active' and
                 boot['no_listeners'] and boot['no_product_pins'] and boot['parent_preserved'] and boot['peer_im_packets'] == 0 and
                 not any(delta.values()) and boot['device']['last_seen'] == boot['last_seen_before'] and
                 boot['sqlite'] == original_scope, 'FAIL_CLOSED_'+case)
        if i:
            need(boot['sqlite'] == original_scope, 'SQLITE_SCOPE_DRIFT_'+case)
        previous_seen = boot['device']['last_seen']
        previous_counters = boot['im_after']
        need(ended['manager_gone'] and ended['cgroup_empty'] and ended['runtime_mount_gone'] and
             ended['peer_removed'] and ended['cumora_same_pid'], 'TEARDOWN_'+case)
    need(final['device'] == pair['device'] and final['release'] == pair['release'] and final['approved_registration_restored'] and
         final['registration_same_inode'] and final['ca_restored'] and final['all_installed_unchanged'] and
         final['original_credential_unchanged'] and final['provider_requests'] == 0 and
         final['fixture_processes_gone'] and final['published_tree_unchanged'] and final['seat_tree_unchanged'], 'FINAL_STATE')
    return {'status': PASS, 'boots': len(CASES), 'device': pair['device'], 'release': pair['release']}


def readback(directory):
    directory = Path(directory)
    receipt = json.loads((directory/'receipt.json').read_bytes())
    events = directory/'events.jsonl'
    need(receipt['status'] == PASS and receipt['exit'] == 0 and receipt['scope_collected'] and
         receipt['host_unchanged'] and receipt['inputs_unchanged'] and digest(events) == receipt['events_sha256'], 'RECEIPT')
    for path, record in receipt['inputs'].items():
        need(digest(ROOT/path) == record['sha256'], 'INPUT_DRIFT')
    return check_rows([json.loads(line) for line in events.read_bytes().splitlines()], receipt['inputs'])


if __name__ == '__main__':
    if len(sys.argv) != 2 or not __debug__:
        raise SystemExit('usage: python -B verify.py <evidence-directory>')
    print(json.dumps(readback(sys.argv[1]), sort_keys=True))
