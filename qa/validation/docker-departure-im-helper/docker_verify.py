"""Fresh disposable Docker-only verification; all wire requests go to the inert peer."""
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess as sp
import sys
import threading
import uuid

from run_ledger import append

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ID = re.compile(r'[0-9a-f]{64}').fullmatch
SHA = re.compile(r'sha256:[0-9a-f]{64}').fullmatch
ENTRY = '/usr/bin/python3.12'
STATE = 'retirement-state'
BASE = ('--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges:true', '--ulimit=core=0:0', '--ipc=private',
        '--cgroupns=private', '--log-driver=none', '--no-healthcheck', '--restart=no', '--pids-limit=64', '--user=0:0')
LOCAL_MAP = ('boot-data', 'pair-grant', 'retirement-state', 'retirement-grant', 'retirement-secrets', 'stopped-proof')
CHECKS = ('agent_stopped', 'device_revoked', 'employee_departed', 'history_preserved', 'workspace_removed', 'install_removed')
OLD = {'candidate.json': 'f1eb05a873494553bfeb82aa39784628b2ca95789ba9eed591a3c7258f7593d5',
       'pair-candidate.json': '4d6a833df864a47a95da4323ef622a997037a21db49ec586a269502847c08f10'}
CTX = ('docker', '--context', 'desktop-linux')
MATRIX = {
    'positive': (None, 4, 2), 'pair-only': (None, None, 0), 'pair-incomplete': (None, None, 0),
    'boot-drift': (None, None, 0), 'missing-stop': ('STOP_PROOF', 0, 0), 'running': ('STOP_PROOF', 0, 0),
    'no-fence': ('STOP_PROOF', 0, 0), 'mismatched-worker': ('STOP_PROOF', 0, 0),
    'wrong-stop-signer': ('STOP_PROOF', 0, 0), 'expired-stop': ('STOP_PROOF', 0, 0),
    'bad-controller-signature': ('TICKET_SIGNATURE', 0, 0), 'pair-sessions': ('RETIREMENT_GRANT', 0, 0),
    'bad-mode': ('PRIVATE_FILE', 0, 0), 'symlink-proof': ('IM_HELPER_REFUSED', 0, 0),
    'writable-boot': ('MOUNT', 0, 0), 'busy': ('IM_WORKSPACE_BUSY', None, 0),
    'torn-claim': ('IM_RETIRE_USED', None, 0), 'wrong-owner': ('EXACT_PRINCIPAL', 1, 0),
    'swapped-owner': ('EXACT_PRINCIPAL', 1, 0), 'wrong-manager': ('EXACT_PRINCIPAL', 1, 0),
    'wrong-dm': ('IM_ROOM', 1, 0), 'stale-device': ('IM_DEVICE', 1, 0),
    'device-assigned-twice': ('IM_ASSIGNMENT', 1, 0), 'lost-device-response': ('IM_REVOKE_UNKNOWN', 1, 1),
    'device-still-listed': ('IM_REVOKE_UNPROVEN', 1, 1), 'lost-agent-response': ('IM_DEPART_UNKNOWN', 2, 2),
    'tombstone-missing': ('IM_DEPART_UNPROVEN', 2, 2), 'history-changed': ('IM_HISTORY_CHANGED', 3, 2),
    'dm-still-visible': ('IM_ROOM_VISIBLE', 3, 2), 'crash-after-revoke': (None, 1, 1),
}


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def safe(proc, *exits):
    assert proc.returncode in exits, (proc.args[:5], proc.returncode, proc.stdout[:300], proc.stderr[:800])
    return proc.stdout


def docker(*args, raw=None):
    return sp.run((*CTX, *args), input=raw, stdin=sp.DEVNULL if raw is None else None,
                  stdout=sp.PIPE, stderr=sp.PIPE, timeout=25)


def obj(*a):
    return json.loads(safe(docker(*a), 0))


def baseline():
    return {n: sha((ROOT / 'deploy/docker-employee' / n).read_bytes()) for n in OLD}


class Room:
    def __init__(self, image):
        self.image = image
        self.run_id = uuid.uuid4().hex[:16]
        self.volume = 'de-im-x-' + self.run_id
        self.label = 'com.weyai.de.im-helper-fixture=' + self.run_id
        self.pod = None
        self.start = None
        self.backing = None
        self.prefix = '--label=' + self.label
        self.network = ('--network=none',)
        self.created = False

    def setup(self):
        have = safe(docker('volume', 'ls', '-q', '--filter', 'name=^' + self.volume + '$'), 0)
        assert not have.strip()
        assert safe(docker('volume', 'create', '--driver=local', self.prefix, self.volume), 0).strip().decode() == self.volume
        self.created = True
        v, = obj('volume', 'inspect', self.volume)
        assert v['Name'] == self.volume and v['Driver'] == v['Scope'] == 'local' and v['Labels'] == dict([self.label.split('=', 1)]) and not v['Options']
        raw_root = safe(docker('info', '--format', '{{.DockerRootDir}}'), 0).decode().strip()
        assert re.fullmatch(r'(?:/[A-Za-z0-9_.-]+)+', raw_root)
        self.backing = v['Mountpoint']
        assert self.backing == raw_root + '/volumes/' + self.volume + '/_data'

    def cleanup(self):
        assert not self.pod
        assert not safe(docker('ps', '-aq', '--no-trunc', '--filter', 'label=' + self.label), 0).strip()
        if self.created:
            v, = obj('volume', 'inspect', self.volume)
            assert v['Mountpoint'] == self.backing and v['Labels'] == dict([self.label.split('=', 1)])
            safe(docker('volume', 'rm', self.volume), 0)
            assert not safe(docker('volume', 'ls', '-q', '--filter', 'label=' + self.label), 0).strip()

    def fix_mount(self):
        return '--mount=type=bind,source=' + HERE.as_posix() + '/fixture.py,target=/qa/fixture.py,readonly,bind-recursive=disabled'

    def cmd_fixture(self, mode, variant, *more):
        return ['--rm', '-i', '--pull=never', *BASE, *self.network, self.prefix, self.fix_mount(), *more,
                '--entrypoint=' + ENTRY, self.image, '-IB', '/qa/fixture.py', mode, variant]

    def seed(self, variant):
        fixture = json.loads(safe(docker('run', *self.cmd_fixture('make', variant)), 0))
        files = fixture.pop('files')
        m = '--mount=type=bind,source=' + self.backing + ',target=/fixture-root,bind-recursive=disabled'
        safe(docker('run', *self.cmd_fixture('seed', variant, m), raw=canon(files)), 0)
        return fixture, sha(canon(files))

    def mounts(self, variant, names, execute=False):
        return [f'--mount=type=bind,source={self.backing}/{variant}/{n},target=/{n},bind-recursive=disabled' +
                ('' if execute and (n == STATE or (n == 'boot-data' and variant == 'writable-boot')) else ',readonly')
                for n in names]

    def verify_pod(self):
        ins, = obj('container', 'inspect', self.pod)
        c, h, s = ins['Config'], ins['HostConfig'], ins['State']
        assert ins['Id'] == self.pod and ins['Image'] == self.image and s['Running'] is True and not s['Restarting']
        assert c['Labels'][self.label.split('=')[0]] == self.run_id and h['NetworkMode'] == 'none' and not h['Privileged'] and not h['PortBindings']
        assert not (ins['NetworkSettings'].get('Ports') or {}) and all(x.startswith('PATH=') for x in (c.get('Env') or []))
        if self.start is None: self.start = s['StartedAt']
        assert self.start == s['StartedAt']

    def start_peer(self, variant):
        name = self.volume + '-' + variant
        args = self.cmd_fixture('peer', variant, *self.mounts(variant, LOCAL_MAP, execute=variant == 'crash-after-revoke'))
        args.remove('--rm')  # explicit cleanup of only the labeled exact container after graceful peer exit
        raw = safe(docker('create', '--name='+name, *args), 0)
        self.pod = raw.strip().decode()
        assert ID(self.pod)
        self.start = None
        proc = sp.Popen((*CTX, 'start', '-ai', self.pod), stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE)
        self.p = proc
        self.messages = queue.Queue()
        def source():
            for msg in proc.stdout:
                self.messages.put(msg)
            self.messages.put(None)
        threading.Thread(target=source, daemon=True).start()
        assert self.receive() == {'ready': True}
        self.verify_pod()

    def receive(self):
        msg = self.messages.get(timeout=20)
        assert msg is not None, (self.p.returncode, self.p.stderr.read(800))
        return json.loads(msg)

    def message(self, command=None):
        self.p.stdin.write(canon(command or {'op': 'state'}) + b'\n')
        self.p.stdin.flush()
        if command is None or command['op'] != 'exit':
            return self.receive()

    def end_peer(self):
        if not self.pod:
            return
        if self.p.poll() is None:
            self.message({'op': 'exit'})
        self.p.wait(timeout=20)
        ins, = obj('container', 'inspect', self.pod)
        assert ins['Id'] == self.pod and ins['Config']['Labels'][self.label.split('=')[0]] == self.run_id and ins['State']['Running'] is False
        safe(docker('container', 'rm', self.pod), 0)
        self.pod = None

    def helper(self, mode, variant, value):
        expose = {'status': (STATE, 'retirement-grant'), 'admission': LOCAL_MAP[:4], 'execute': LOCAL_MAP}[mode]
        net = '--network=none'
        if mode == 'execute':
            self.verify_pod()
            net = '--network=container:' + self.pod
        p = docker('run', '--rm', '-i', '--pull=never', *BASE, net, self.prefix,
                   *self.mounts(variant, expose, execute=mode == 'execute'), self.image, mode, raw=canon(value))
        assert not p.stderr, p.stderr[:300]
        return p.returncode, json.loads(safe(p, 0, 1))


def verify_one(room, variant):
    error, prefix, writes = MATRIX[variant]
    f, payload_sha = room.seed(variant)
    room.start_peer(variant)
    run = dict(stage='docker-fixture-case', id=room.run_id + '-' + variant, case=variant, image_id=room.image,
               peer_id=room.pod, fixture_files_sha256=payload_sha,
               prepared_frames_sha256={k: sha(canon(f[k])) for k in ('action', 'replay', 'status', 'foreign_status', 'admission')})
    append(dict(run, phase='pre'))
    try:
        before = room.message()
        assert before['calls'] == [] and not before['revoked'] and not before['departed']
        assert bool(before['records']) is (variant == 'torn-claim')
        exits = {}
        ticket_fingerprints = {}
        def call(mode, data, name=None):
            n = name or mode
            ticket_fingerprints[n] = sha(canon(data))
            rc, response = room.helper(mode, variant, data)
            exits[n] = {'exit': rc, 'result': response}
            return rc, response
        if variant in ('pair-only', 'pair-incomplete', 'boot-drift'):
            refused = (1, {'error': 'RETIREMENT_GRANT' if variant == 'pair-only' else 'PAIR_UNPROVEN'})
            assert call('admission', f['admission']) == refused
            assert call('execute', f['action']) == refused
        elif variant == 'crash-after-revoke':
            ticket_fingerprints['execute'] = sha(canon(f['action']))
            proc = room.message({'op': 'crash', 'frame': f['action']})
            exits['execute'] = proc
            assert proc == {'exit': -9, 'stdout': '', 'stderr': ''}
        elif variant == 'positive':
            expected_admission = (0, {k: f[k] for k in ('grant_id', 'snapshot_sha256')})
            assert call('admission', f['admission']) == expected_admission
            assert call('admission', f['admission'], 'same_admission') == expected_admission
            assert room.message() == before
            assert call('execute', f['action'])[0] == 0
        else:
            assert call('execute', f['action']) == (1, {'error': error}), (variant, exits)
        post_execute = room.message()
        if prefix is not None:
            expected_report = dict(request_id=f['request_id'], snapshot_sha256=f['snapshot_sha256'], state='pending_reconcile',
                                   checks={k: i < prefix for i, k in enumerate(CHECKS)})
            assert call('status', f['status']) == (0, expected_report), (variant, exits)
            if variant == 'positive':
                assert exits['execute']['result'] == expected_report
            if prefix > 0:
                assert call('status', f['foreign_status'], 'foreign_status') == (1, {'error': 'IM_RECONCILE'})
                assert call('execute', f['replay'], 'new_request') == (1, {'error': 'IM_RETIRE_USED'})
                assert call('admission', f['admission'], 'occupied_admission') == (1, {'error': 'IM_RETIRE_USED'})
        if variant == 'torn-claim':
            assert call('status', f['status'])[0] == 1
            assert call('execute', f['replay'], 'new_request') == (1, {'error': 'IM_RETIRE_USED'})
        if variant == 'busy':
            assert call('status', f['status']) == (1, {'error': 'IM_WORKSPACE_BUSY'})
        after = room.message()
        assert after == post_execute  # independently proves status/replay/additional admission sent nothing and changed zero files
        assert all(row['workspace_ok'] and row['role'] in ('manage', 'member') and row['method'] in ('GET', 'DELETE') for row in after['calls'])
        mutations = [row for row in after['calls'] if row['method'] == 'DELETE']
        assert [r['path'] for r in mutations] == ['/api/computers/fixture-device', '/api/agents/fixture-employee'][:writes]
        assert all(r['role'] == 'manage' for r in mutations)
        assert not after['calls'] if prefix in (None, 0) else bool(after['calls'])
        assert after['revoked'] is (writes > 0) and after['departed'] is (writes > 1)
        slot = sha(canon(['fixture-workspace', 'fixture-employee']))
        stage_names = [slot + '.' + k + '.json' for k in CHECKS]
        expected_records = {}
        if variant == 'torn-claim': expected_records[stage_names[0]] = None
        for i in range(prefix or 0):
            expected_records[stage_names[i]] = dict({k: f[k] for k in ('grant_id', 'request_id', 'snapshot_sha256')}, stage=CHECKS[i])
            if i == 0: expected_records[stage_names[0]]['stop_frame_sha256'] = f['proof_sha256']
        assert after['records'] == expected_records
        for i, row in enumerate(mutations):
            assert row['stages'] == sorted(stage_names[:i+1])
        row = dict(exit_results=exits, native_wire=after['calls'], observed_records=after['records'],
                   input_frames_sha256=ticket_fingerprints, stop_frame_sha256=f['proof_sha256'])
        append(dict(run, phase='post', exit=0, result='PASS', **row))
        return dict(case=variant, exit=0, peer_id=room.pod, native_wire=len(after['calls']), fixture_delete_calls=len(mutations))
    except BaseException:
        append(dict(run, phase='post', exit=1, result='FAIL', exit_results=exits, input_frames_sha256=ticket_fingerprints))
        raise
    finally:
        room.end_peer()


def main():
    image, *selected = sys.argv[1:]
    assert SHA(image) and safe(docker('context', 'inspect', 'desktop-linux', '--format', '{{.Endpoints.docker.Host}}'), 0).strip() == b'npipe:////./pipe/dockerDesktopLinuxEngine'
    ins, = obj('image', 'inspect', image)
    assert ins['Id'] == image and ins['Config']['Labels'] == {'com.weyai.de.image': 'docker-im-departure-v1'}
    assert ins['Config']['Entrypoint'] == [ENTRY, '-IB', '/helper/retire_im.py'] and baseline() == OLD
    room = Room(image)
    print(json.dumps(dict(phase='fixture-scope', image_id=image, run_label=room.label, volume=room.volume, base_pins=baseline())), flush=True)
    try:
        room.setup()
        invalid = docker('run', '--rm', '-i', '--pull=never', *BASE, '--network=none', room.prefix, image, 'arbitrary', raw=b'{}')
        assert json.loads(safe(invalid, 1)) == {'error': 'FORMAT'} and not invalid.stderr
        cases = selected or list(MATRIX)
        assert cases and set(cases) <= MATRIX.keys() and len(set(cases)) == len(cases)
        out = []
        for variant in cases:
            row = verify_one(room, variant)
            out.append(row)
            print(json.dumps(row, sort_keys=True), flush=True)
    finally:
        room.cleanup()
    assert baseline() == OLD
    print(json.dumps(dict(phase='fixture-done', image_id=image, run_label=room.label, cases=len(out), cleanup=True,
                          candidate_pins_unchanged=True, fixture_native_wire=sum(r['native_wire'] for r in out),
                          fixture_delete_calls=sum(r['fixture_delete_calls'] for r in out),
                          live_native_calls=0, model_calls=0, existing_seat_operations=0)), flush=True)


if __name__ == '__main__':
    main()
