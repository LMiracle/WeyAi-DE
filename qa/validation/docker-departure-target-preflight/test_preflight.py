"""Docker target preflight, using synthetic inspect/output records and no daemon."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'de-server' / 'tenant'))
from docker_runtime_docker import BASE_ARGS, ENTRY, LABEL
from docker_target import DockerTarget
from store import Problem

T = dict(tenant='fake-org', workspace='fake-team', employee='fake-worker', host='fake-host', instance='fake-inst')
B = dict(T, context='desktop-linux', engine_id='00000000-abcd-1234-abcd-123456789abc',
         image_id='sha256:' + 'a' * 64, relay_id='b' * 64, boot_volume='fake-boot',
         pair_volume='fake-grant', pair_owner='fake-owner', revision=1, digest='c' * 64)
WORKER, GEN = 'd' * 64, 'e' * 32
AT = '2026-01-01T01:01:01.123456789Z'
ROOT = '/var/lib/docker'
COMPUTER, ROOM = 'fake-device', 'fake-room'
PROBE = ('journal', 'boot_check', 'pair_ready', 'receiver')
FILES = ('onboarding-config.json', 'resources.json', 'SOUL.md', 'AGENT.md', 'MEMORY.md', 'rules.md')


class DesktopRecords:
    def __init__(self, t):
        self.t = t
        self.active = False
        self.calls = []
        self.checks = 0
        self.probes = []
        self.mutations = {}
        self.read_counts = {}
        self.image = dict(Id=B['image_id'], Os='linux', Architecture='amd64',
                          Config=dict(Labels={LABEL + 'image': 'employee-pair-v1'}, Entrypoint=list(ENTRY)))
        self.relay = dict(Id=B['relay_id'], Config=dict(Labels=t._labels('relay')), HostConfig=dict(NetworkMode='none'),
                          State=dict(Status='running', Running=True, Paused=False, Restarting=False, Dead=False, StartedAt=AT),
                          RestartCount=0, Mounts=[dict(Type='volume', Name='outside-departure-scope', Driver='local',
                                                       Destination='/run/wire', RW=False)])
        self.volumes = {name: dict(Name=name, Driver='local', Scope='local', Options=None,
                                   Labels=t._labels(role) | {'synthetic.tag': 'x'}, CreatedAt=AT,
                                   Mountpoint=f'{ROOT}/volumes/{name}/_data') for role, name in t._vol.items()}
        self.worker = dict(Id=WORKER, Image=B['image_id'], Name='/' + t._name, RestartCount=0,
                           State=deepcopy(self.relay['State']),
                           Config=dict(Image=B['image_id'], Labels=t._labels('worker'), User='0:0', Entrypoint=list(ENTRY),
                                       Healthcheck={'Test': ['NONE']}, Env=['PATH=/usr/bin:/bin', 'LANG=C.UTF-8', 'HOME=/state'],
                                       Cmd=['launch', GEN]),
                           HostConfig=dict(NetworkMode='container:' + B['relay_id'], ReadonlyRootfs=True, Init=True,
                                           CapDrop=['ALL'], CapAdd=['CAP_SETUID', 'CAP_SETGID'], SecurityOpt=['no-new-privileges:true'],
                                           LogConfig={'Type': 'none'}, RestartPolicy={'Name': 'no'}, IpcMode='private',
                                           CgroupnsMode='private', PidsLimit=128, Ulimits=[{'Name': 'core', 'Hard': 0, 'Soft': 0}]))
        self.worker['Mounts'] = []
        self.worker['HostConfig']['Mounts'] = []
        for role, path, ro in t._worker_specs():
            name = t._vol[role]
            self.worker['Mounts'].append(dict(Type='volume', Name=name, Driver='local', Destination=path,
                                              Source=self.volumes[name]['Mountpoint'], RW=not ro))
            self.worker['HostConfig']['Mounts'].append(dict(Type='volume', Source=name, Target=path, ReadOnly=ro,
                                                            VolumeOptions={'NoCopy': True}))
        self.consumers = {name: [WORKER] if role != 'pair' else [] for role, name in t._vol.items()}
        self.scoped = {'worker': [WORKER], 'relay': [B['relay_id']]}
        self.relay_storage_check = {'Name': 'outside-departure-scope', 'Driver': 'local', 'Scope': 'local', 'HasOptions': False}
        self.response = {'journal': dict(phase='requested', generation=GEN, container_id=WORKER, old_id=None,
                                         started_at=AT, relay_at=AT), 'pair_ready': {'paired': True},
                         'boot_check': dict(public='1' * 64, computer=COMPUTER, room=ROOM),
                         'receiver': dict(target=T, revision=1, config_sha256=B['digest'], release_sha256='2' * 64,
                                          files=dict.fromkeys(FILES, '3' * 64) | {'onboarding-config.json': B['digest']},
                                          im_online=None)}

    @contextmanager
    def gate(self, key):
        assert key == self.t._seat and not self.active
        self.active = True
        try:
            yield
        finally:
            self.active = False

    def desktop(self, engine):
        assert self.active and engine == B['engine_id']
        self.check()
        return self

    def check(self):
        assert self.active
        self.checks += 1
        self.record(('engine-check',), None)

    def record(self, key, value):
        assert self.active
        self.calls.append(key)
        n = self.read_counts[key] = self.read_counts.get(key, 0) + 1
        if (key, n) in self.mutations:
            return self.mutations[key, n](value)
        return deepcopy(value)

    def obj(self, *args, raw=None, code='TEST', peer=False, allow_missing=False):
        if args[:2] == ('image', 'inspect') and args[2] == B['image_id']:
            return self.record(args, self.image)
        if args[:2] == ('container', 'inspect'):
            if args[2] == B['relay_id']:
                return self.record(args, self.relay)
            if args[2] in (self.t._name, self.worker['Id']):
                return self.record(args, self.worker)
        if args[:2] == ('volume', 'inspect') and args[2] in self.t._vol.values():
            record = self.volumes.get(args[2])
            if record is None and not allow_missing:
                raise Problem(503, code)
            return self.record(args, record)
        if args[:3] == ('volume', 'inspect', '--format') and args[-1] == 'outside-departure-scope':
            assert args[3] == '{"Name":{{json .Name}},"Driver":{{json .Driver}},"Scope":{{json .Scope}},"HasOptions":{{if .Options}}true{{else}}false{{end}}}'
            return self.record(args, self.relay_storage_check)
        if args[:3] == ('run', '--rm', '-i') and args[-1] in PROBE:
            mode = args[-1]
            assert peer and tuple(args[3:3 + len(BASE_ARGS)]) == BASE_ARGS
            assert '--network=none' in args and args[-2] == B['image_id']
            opt = args[3 + len(BASE_ARGS):-2]
            tail = iter(opt)
            mounts = set()
            for flag in tail:
                if flag == '--mount':
                    mounts.add(next(tail))
                elif flag == '--label':
                    assert next(tail).startswith(LABEL)
                else:
                    assert flag == '--network=none', 'unexpected probe option'
            roles = {'boot': '/boot-data'} | ({'pair': '/pair-grant'} if mode == 'pair_ready' else {}) | (
                {'control': '/control'} if mode == 'journal' else
                {'signed': '/signed'} if mode == 'receiver' else {})
            assert mounts == {f'type=bind,source={self.volumes[self.t._vol[role]]["Mountpoint"]},target={p},readonly,bind-recursive=disabled' for role, p in roles.items()}
            req = dict(target=T, revision=1, digest=B['digest'])
            req.update({'op': 'status'} if mode == 'journal' else {'op': 'inspect'} if mode == 'receiver'
                       else {'owner': B['pair_owner']} if mode == 'pair_ready' else {})
            assert json.loads(raw) == req
            self.probes.append(mode)
            return self.record(('probe', mode), self.response[mode])
        raise AssertionError('non-allowlisted Docker object operation')

    def exec(self, *args, code='TEST'):
        if args==('container','ls','-aq','--no-trunc'):
            return self.record(args, (WORKER+'\n'+B['relay_id']+'\n').encode())
        if args[:3]==('container','inspect','--format'):
            assert '.Mounts' in args[3] and '.Config' not in args[3] and '.HostConfig' not in args[3]
            rows={WORKER:[[m['Type'],m['Name'],m['Source'],m['Destination']] for m in self.worker['Mounts']],
                  B['relay_id']:[['volume','outside-departure-scope',ROOT+'/volumes/outside-departure-scope/_data','/run/wire']]}
            return self.record(args,b''.join(json.dumps([i,rows[i]]).encode()+b'\n' for i in args[4:]))
        if args == ('info', '--format', '{{.DockerRootDir}}'):
            return self.record(args, ROOT.encode() + b'\n')
        assert args[:4] == ('container', 'ls', '-aq', '--no-trunc'), 'non-allowlisted Docker operation'
        filters = args[4:]
        assert len(filters) % 2 == 0 and all(x == '--filter' for x in filters[::2])
        values = set(filters[1::2])
        key = args[-1]
        if key.startswith('volume='):
            assert len(values) == 1
            ids = self.consumers[key[7:]]
        else:
            role = key.split('=')[-1]
            assert values == {'label=' + k + '=' + v for k, v in self.t._prefix.items()} | {'label=' + LABEL + 'role=' + role}
            ids = self.scoped[role]
        return self.record(args, ''.join(i + '\n' for i in ids).encode())


class Snapshot(unittest.TestCase):
    def new(self):
        self.t = DockerTarget(B)
        self.d = DesktopRecords(self.t)

    def snap(self, target=T, revision=1, sha=B['digest'], *, computer=COMPUTER, room=ROOM):
        with patch('docker_target.Desktop', side_effect=self.d.desktop), patch('docker_target.gate', self.d.gate), \
             patch('subprocess.run', side_effect=AssertionError('real subprocess forbidden')):
            return self.t.departure_snapshot(target, revision, sha, computer=computer, room=room, expected_public='1' * 64)

    def refuse(self, code, **kwargs):
        with self.assertRaises(Problem) as e:
            self.snap(**kwargs)
        self.assertEqual(e.exception.code, code)
        self.assertFalse(self.d.active)

    def setUp(self):
        self.new()

    def test_exact_output_and_repeatability(self):
        a = self.snap()
        self.assertEqual(a, dict(container_id=WORKER, image_id=B['image_id'], generation=GEN,
                                 resources_sha256=a['resources_sha256']))
        self.assertRegex(a['resources_sha256'], r'^[0-9a-f]{64}$')
        self.assertEqual(self.d.checks, 4)
        self.assertEqual(self.d.probes, list(PROBE) * 2)
        self.assertEqual(a['resources_sha256'], self.expected_digest())
        self.d.worker['Mounts'].reverse()
        self.d.worker['HostConfig']['Mounts'].reverse()
        self.d.volumes[B['boot_volume']]['Labels'] = dict(reversed(list(self.d.volumes[B['boot_volume']]['Labels'].items())))
        self.assertEqual(a, self.snap())

    @staticmethod
    def expected_digest():
        prefix = {LABEL + k: T[k] for k in ('tenant', 'employee', 'instance')}
        deployment = {LABEL + k: str(B[k]) for k in ('workspace', 'host', 'engine_id', 'image_id', 'relay_id', 'revision', 'digest')}
        seat_id = hashlib.sha256(json.dumps([B['engine_id'], T['tenant'], T['employee'], T['instance']],
                                           separators=(',', ':')).encode()).hexdigest()[:32]
        name = 'weyde-' + seat_id
        volumes = {}
        for role, volume in [('boot', 'fake-boot'), ('pair', 'fake-grant'),
                             *((r, name + '-' + r) for r in ('signed', 'control', 'state'))]:
            owners = prefix | {LABEL + 'role': role}
            if role not in ('boot', 'pair'):
                owners |= deployment
            volumes[role] = {'name': volume, 'driver': 'local', 'scope': 'local', 'created_at': AT,
                             'source': '/var/lib/docker/volumes/' + volume + '/_data', 'owner': owners}
        mounts = {r: {'destination': p, 'readonly': ro, 'nocopy': True} for r, p, ro in (
            ('boot', '/boot-data', True), ('signed', '/signed', True),
            ('control', '/control', False), ('state', '/state', False))}
        envelope = {'format': 'de-docker-departure-resources/1', 'target': T, 'revision': 1, 'digest': 'c' * 64,
                    'context': 'desktop-linux', 'engine_id': B['engine_id'], 'volumes': volumes,
                    'worker': {'id': WORKER, 'name': '/' + name, 'image': B['image_id'],
                               'started_at': AT, 'generation': GEN, 'mounts': mounts},
                    'relay': {'id': B['relay_id'], 'started_at': AT},
                    'seat': {'pair_owner': 'fake-owner', 'boot': {'public': '1' * 64, 'computer': COMPUTER, 'room': ROOM},
                             'release_sha256': '2' * 64, 'files': dict.fromkeys(FILES, '3' * 64) |
                             {'onboarding-config.json': 'c' * 64}}}
        return hashlib.sha256(json.dumps(envelope, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

    def test_all_volume_generations_are_bound(self):
        a = self.snap()
        for name in sorted(self.d.volumes):
            with self.subTest(name=name):
                self.new()
                self.d.volumes[name]['CreatedAt'] = '2026-01-01T01:02:03Z'
                self.assertNotEqual(self.snap(), a)

    def test_worker_and_relay_identity_changes_the_digest(self):
        a = self.snap()['resources_sha256']
        for side in ('worker', 'relay'):
            with self.subTest(side=side):
                self.new()
                getattr(self.d, side)['State']['StartedAt'] = '2026-01-01T01:02:03Z'
                self.d.response['journal']['started_at' if side == 'worker' else 'relay_at'] = getattr(self.d, side)['State']['StartedAt']
                self.assertNotEqual(self.snap()['resources_sha256'], a)

    def test_prepaired_is_unsupported_before_docker(self):
        self.t = DockerTarget({k: v for k, v in B.items() if k not in ('pair_owner', 'pair_volume')})
        self.refuse('DOCKER_DEPARTURE_UNSUPPORTED')
        self.refuse('DOCKER_DEPARTURE_UNSUPPORTED', target=None)
        self.assertEqual(self.d.calls, [])

    def test_invalid_target_input_refused_before_docker(self):
        for bad in (dict(target=T | {'host': 'other'}), dict(revision=True), dict(sha='0' * 64), dict(sha=None)):
            self.refuse('TARGET_MISMATCH', **bad)
        for bad in (dict(computer='/device'), dict(room=None)):
            self.refuse('DEPARTURE_BINDING', **bad)
        self.assertEqual(self.d.calls, [])

    def test_rejected_live_worker_or_journal(self):
        for field, value in (('Running', False), ('Status', 'exited'), ('Paused', True), ('Restarting', True),
                             ('Dead', True), ('StartedAt', '0001-01-01T00:00:00Z')):
            self.new()
            self.d.worker['State'][field] = value
            with self.subTest(field=field):
                self.refuse('DOCKER_CONTAINER_DRIFT')
                self.assertEqual(self.d.probes, [])
        self.new()
        self.d.worker['RestartCount'] = 1
        self.refuse('DOCKER_CONTAINER_DRIFT')
        for delta in (dict(phase='pending'), dict(phase='armed'), dict(container_id='4' * 64), dict(generation='0' * 32),
                      dict(started_at='2026-01-01T02:00:00Z'), dict(relay_at='2026-01-01T02:00:00Z'),
                      dict(old_id='7' * 64), dict(unexpected='bad')):
            self.new()
            self.d.response['journal'].update(delta)
            with self.subTest(keys=set(delta)):
                self.refuse('DOCKER_CONTAINER_DRIFT')
                self.assertEqual(self.d.probes, ['journal'])

    def test_boot_pair_install_must_match_exact_scope(self):
        changes = [('boot_check', {'computer': 'other'}, 'BOOT_BINDING'), ('boot_check', {'room': 'other'}, 'BOOT_BINDING'),
                   ('boot_check', {'public': 'unPinned'}, 'BOOT_BINDING'),
                   ('pair_ready', {'paired': False}, 'PAIR_RECONCILE_REQUIRED'),
                   ('pair_ready', {'paired': 1}, 'PAIR_RECONCILE_REQUIRED'),
                   ('receiver', {'target': T | {'instance': 'another'}}, 'TARGET_DRIFT'),
                   ('receiver', {'revision': True}, 'TARGET_DRIFT'),
                   ('receiver', {'config_sha256': '0' * 64}, 'TARGET_DRIFT'),
                   ('receiver', {'im_online': True}, 'TARGET_DRIFT'), ('receiver', {'files': {}}, 'TARGET_DRIFT')]
        for mode, delta, code in changes:
            self.new()
            self.d.response[mode].update(delta)
            with self.subTest(mode=mode, keys=set(delta)):
                self.refuse(code)
                self.assertEqual(self.d.probes[-1], mode)
        for mode, code in (('journal', 'ACTIVATION_RECONCILE'), ('receiver', 'TARGET_NOT_ACTIVE'),
                           ('pair_ready', 'PAIR_APPROVAL'), ('boot_check', 'BOOT_BINDING')):
            self.new()
            def fail(_):
                raise Problem(409, code)
            self.d.mutations[(('probe', mode), 1)] = fail
            with self.subTest(peer=mode):
                self.refuse(code)
                self.assertEqual(self.d.probes[-1], mode)

    def test_volume_metadata_and_mount_pins_required(self):
        for role, delta in [('boot', {'CreatedAt': None}), ('pair', {'Mountpoint': '/host/socket'}),
                            ('signed', {'Scope': 'global'}), ('control', {'Options': {'type': 'nfs'}}),
                            ('state', {'Labels': {}}), ('state', {'CreatedAt': '2026-02-31T00:00:00Z'}),
                            ('pair', {'CreatedAt': '0001-01-01T00:00:00Z'}),
                            ('pair', {'CreatedAt': '2026-01-01T00:00:00+00:99'})]:
            self.new()
            self.d.volumes[self.t._vol[role]].update(delta)
            with self.subTest(role=role, keys=set(delta)):
                self.refuse('DOCKER_VOLUME')
                self.assertEqual(self.d.probes, [])
        self.new()
        self.d.volumes.pop(self.t._vol['pair'])
        self.refuse('DOCKER_VOLUME')
        self.assertEqual(self.d.probes, [])
        for inst, field, val in [('Mounts', 'Source', '/other'), ('Mounts', 'RW', 0),
                                 ('HostConfig', 'VolumeOptions', {'NoCopy': True, 'Subpath': 'other'})]:
            self.new()
            m = self.d.worker[inst][0] if inst == 'Mounts' else self.d.worker[inst]['Mounts'][0]
            m[field] = val
            with self.subTest(field=field):
                self.refuse('DOCKER_CONTAINER_DRIFT')
                self.assertEqual(self.d.probes, [])

    def test_ambiguous_consumers_and_nonreciprocal_membership(self):
        for role, ids in [('boot', []), ('signed', [WORKER, '4' * 64]), ('control', [WORKER, WORKER]),
                          ('pair', [WORKER]), ('state', ['short'])]:
            self.new()
            self.d.consumers[self.t._vol[role]] = ids
            with self.subTest(role=role):
                self.refuse('DOCKER_VOLUME_IN_USE' if role not in ('control', 'state') else 'DOCKER_CONTAINER')
                self.assertEqual(self.d.probes, [])
        for role in ('worker', 'relay'):
            self.new()
            self.d.scoped[role].append('4' * 64)
            with self.subTest(role=role):
                self.refuse('DOCKER_CONTAINER_DRIFT' if role == 'worker' else 'DOCKER_RELAY')
                self.assertEqual(self.d.probes, [])

    def test_changes_after_first_read_do_not_issue_proof(self):
        def change_time(d):
            return d | {'CreatedAt': '2026-01-01T00:00:00Z'}
        self.d.mutations[(('volume', 'inspect', self.t._vol['state']), 2)] = change_time
        self.refuse('DOCKER_DEPARTURE_CHANGED')
        self.new()
        self.d.mutations[(('probe', 'boot_check'), 2)] = lambda b: b | {'public': '4' * 64}
        self.refuse('DOCKER_DEPARTURE_CHANGED')
        self.new()
        self.d.mutations[(('container', 'inspect', self.t._name), 2)] = lambda c: c | {'Id': '5' * 64}
        self.refuse('DOCKER_CONTAINER_DRIFT')
        self.new()
        def drift(_):
            raise Problem(409, 'DOCKER_ENGINE')
        self.d.mutations[(('engine-check',), 3)] = drift
        self.refuse('DOCKER_ENGINE')
        self.new()
        self.d.mutations[(('engine-check',), 4)] = drift
        self.refuse('DOCKER_ENGINE')
        self.assertEqual(self.d.probes, list(PROBE) * 2)

    def test_no_image_alias_relay_restart_or_missing_volume_owner(self):
        self.d.image['Id'] = 'fake:latest'
        self.refuse('DOCKER_IMAGE')
        self.assertEqual(self.d.probes, [])
        self.new()
        self.d.relay['RestartCount'] = 1
        self.refuse('DOCKER_RELAY')
        self.assertEqual(self.d.probes, [])
        self.new()
        a = self.snap()
        self.d.volumes[B['boot_volume']]['Labels'][LABEL + 'host'] = T['host']
        self.assertNotEqual(self.snap(), a)
        self.d.volumes[B['boot_volume']]['Labels'][LABEL + 'host'] = 'foreign-host'
        self.refuse('DOCKER_VOLUME')

    def test_relay_storage_is_not_claimed_and_only_safety_metadata_is_read(self):
        self.snap()  # Fake Docker refuses raw inspection of the relay attachment.
        self.new()
        self.d.relay_storage_check['HasOptions'] = True
        self.refuse('DOCKER_RELAY')
        self.assertEqual(self.d.probes, [])
        self.new()
        self.d.relay['Mounts'][0]['Name'] = self.t._vol['pair']
        self.refuse('DOCKER_RELAY')
        self.assertEqual(self.d.probes, [])

    def test_bad_record_never_leaks_raw_error(self):
        self.d.worker['Mounts'] = [{'private': 'DO_NOT_PRINT'}]
        self.refuse('DOCKER_CONTAINER_DRIFT')
        self.new()
        self.d.worker['Config']['Labels'] = 'DO_NOT_PRINT'
        self.refuse('DOCKER_DEPARTURE_PROOF_INVALID')
        self.assertEqual(self.d.probes, [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
