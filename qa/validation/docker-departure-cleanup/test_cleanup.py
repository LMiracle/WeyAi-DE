"""Synthetic contract gate. No subprocess, Docker endpoint, native client, or employee data."""
from contextlib import closing, contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest import TestCase, main, mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'de-server/tenant'))
import docker_departure_cleanup as cleanup

ORIGIN = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
EXECUTOR = Ed25519PrivateKey.from_private_bytes(bytes(range(32, 64)))
NOW = 1797050000
ROLES = ('state', 'control', 'signed', 'pair', 'boot')
STEPS = ('container', *ROLES)
NATIVE = ('agent_stopped', 'device_revoked', 'employee_departed', 'history_preserved')
CHECKS = (*NATIVE, 'workspace_removed', 'install_removed')
START = '2026-12-12T00:00:02.000000001Z'
FINISH = '2026-12-12T00:00:02.000000002Z'
RELAY = '2026-12-12T00:00:01Z'
CID, DONOR, IMG, GEN, ENGINE = 'a'*64, 'b'*64, 'sha256:'+'c'*64, 'd'*32, 'synth-daemon'
SCRATCH = Path.home() / 'AppData/Local/hermes/cache/scratch'


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def pin(value):
    return hashlib.sha256(value).hexdigest()


def signed(field, value, key):
    return raw({field: value, 'signature': key.sign(raw(value)).hex()})


class Fixture:
    def __init__(self, path):
        self.path = path
        self.generation = GEN
        self.depth = 0
        self.calls = []
        self.readbacks = 0
        self.in_flight = []
        self.fault = lambda *args: None
        self.coverage = ('seat', 'native-writers', 'docker-provisioning-and-daemon-writers')
        self.fence_id = 'f'*64
        self.lease_id = 'e'*32
        self.scope = None
        self.dep = dict(tenant='t', workspace='ws', employee='employee', host='host', instance='instance',
                        computer='computer', room='room', revision=19, digest='9'*64)
        dest = dict(boot=('/boot-data', True), signed=('/signed', True), control=('/control', False), state=('/state', False))
        name = 'weyde-' + pin(raw([ENGINE, 't', 'employee', 'instance']))[:32]
        worker = dict(id=CID, name='/'+name, image=IMG, generation=GEN, started_at=START,
                      mounts={k: dict(destination=v[0], readonly=v[1], nocopy=True) for k, v in dest.items()})
        relay = dict(id=DONOR, started_at=RELAY)
        req = dict(target={k: self.dep[k] for k in ('tenant', 'workspace', 'employee', 'host', 'instance')},
                   revision=19, digest=self.dep['digest'])
        self.origin = ORIGIN.public_key().public_bytes_raw().hex()
        self.executor = EXECUTOR.public_key().public_bytes_raw().hex()
        seat = dict(pair_owner='owner', boot=dict(public=self.origin, computer='computer', room='room'), release_sha256='8'*64,
                    files={k: self.dep['digest'] if k == 'onboarding-config.json' else '8'*64 for k in
                           ('AGENT.md', 'MEMORY.md', 'SOUL.md', 'onboarding-config.json', 'resources.json', 'rules.md')})
        volumes = {}
        for role in ROLES:
            n = name+'-'+role if role not in ('pair', 'boot') else 'synthetic-'+role
            owner = dict(tenant='t', employee='employee', instance='instance', role=role)
            if role not in ('pair', 'boot'):
                owner.update(workspace='ws', host='host', engine_id=ENGINE, image_id=IMG, relay_id=DONOR,
                             revision='19', digest=self.dep['digest'])
            volumes[role] = dict(name=n, driver='local', scope='local', created_at=RELAY, source='/engine/volumes/'+n+'/_data',
                                 owner={'com.weyai.de.'+k: v for k, v in owner.items()})
        self.resources = dict(req, format='de-docker-departure-resources/1', context='desktop-linux', engine_id=ENGINE,
                              worker=worker, relay=relay, seat=seat, volumes=volumes)
        self.snapshot = dict(deployment=self.dep, container_id=CID, image_id=IMG, generation=GEN,
                             resources_sha256=pin(raw(self.resources)))
        self.grant = dict(format='de-docker-im-grant/1', snapshot_sha256=pin(raw(self.snapshot)), grant_id='1'*32,
                          public=self.origin, executor_public=self.executor, owner='owner', manager='manager',
                          engine_id=ENGINE, relay_id=DONOR, relay_started_at=RELAY, sessions_sha256='2'*64)
        self.live = dict(engine_id=ENGINE, worker=deepcopy(worker), relay=deepcopy(relay), volumes=deepcopy(volumes),
                         seat=deepcopy(seat), process=dict(status='exited', running=False, paused=False, restarting=False, dead=False,
                                      restarts=0, restart_policy='no', started_at=START, finished_at=FINISH),
                         workers=[CID], relays=[DONOR], consumers={k: [CID] if k != 'pair' else [] for k in ROLES},
                         backing={k: pin(k.encode()) for k in ROLES}, protected_backing=[pin(b'relay'), pin(b'host-journal')],
                         overlaps=[])
        self.preflight_backing = (deepcopy(self.live['backing']), sorted(self.live['protected_backing']))
        self.history_reads=[]
        original=['question',1,'owner','text',pin(b'synthetic question')]
        self.history_rows=[original+[None], ['answer',2,'employee','text',pin(b'synthetic answer'),original.copy()]]
        self.bind()

    def bind(self, request='3'*32):
        self.ticket = dict(format='de-docker-retire/1', request_id=request, grant_id=self.grant['grant_id'],
                           snapshot=self.snapshot, expires=NOW+80)
        self.status_ticket = dict(self.ticket, format='de-docker-retire-status/1')
        ref = dict(snapshot_sha256=self.grant['snapshot_sha256'], grant_id=self.grant['grant_id'], request_id=request)
        self.before_history=raw(dict(ref,format='de-docker-native-observation/1',messages=2,quoted_messages=1,
            history_sha256=pin(raw(self.history_rows))))
        self.fence_evidence=raw(dict(format='de-docker-cleanup-fence/2',engine_id=ENGINE,container_id=CID,
            snapshot_sha256=ref['snapshot_sha256'],exclusions_sha256=pin(b'inert fixture, not real enforcement'),
            backing_sha256=pin(raw(self.preflight_backing)),pre_stop_history_sha256=pin(self.before_history)))
        self.realm=pin(b'synthetic native realm and workspace')
        self.fence_key=Ed25519PrivateKey.from_private_bytes(bytes([90])*32)
        binding={k:self.dep[k] for k in ('tenant','workspace','employee','host','instance')}
        binding.update({k:self.snapshot[k] for k in ('container_id','image_id','generation','resources_sha256')})
        binding.update({k:self.grant[k] for k in ('engine_id','relay_id','relay_started_at','grant_id','snapshot_sha256','executor_public')})
        binding.update(request_id=request,action_sha256=pin(signed('ticket',self.ticket,ORIGIN)),grant_sha256=pin(raw(self.grant)),started_at=START,fence_scope_sha256=self.realm)
        self.durable_fence=signed('evidence',dict(format='de-docker-native-fence/1',policy='exclusive-native-writers/1',binding=binding,
            lease_id=self.lease_id,epoch='a9'*16,acquired_at=RELAY,committed_at=START,expires=NOW+76,receipt_sha256=pin(self.fence_evidence)),self.fence_key)
        self.fence_id=pin(self.durable_fence)
        self.proof = dict(ref, format='de-docker-im-stopped/1', engine_id=ENGINE, container_id=CID, image_id=IMG,
                          generation=GEN, resources_sha256=self.snapshot['resources_sha256'], started_at=START,
                          finished_at=FINISH, relay_id=DONOR, relay_started_at=RELAY, worker_state='exited',
                          native_fence='exclusive-native-writers/1', native_fence_sha256=self.fence_id, expires=NOW+75)
        self.stop_frame = signed('proof', self.proof, EXECUTOR)
        self.stop_bytes = self.stop_frame
        self.stop_row = dict(ref, state='stopped', container_id=CID, started_at=START, finished_at=FINISH)
        self.leaves = {k: raw(dict(ref, stage=k, **({'stop_frame_sha256': pin(self.stop_frame)} if i == 0 else {})))
                       for i, k in enumerate(NATIVE)}
        self.report = dict(request_id=request, snapshot_sha256=ref['snapshot_sha256'], state='pending_reconcile',
                           checks={k: k in NATIVE for k in CHECKS})

    def trust(self):
        return self.origin, self.executor, raw(self.grant)

    def execute(self, **kw):
        args = dict(action_frame=signed('ticket', self.ticket, ORIGIN), status_frame=signed('ticket', self.status_ticket, ORIGIN),
                    stop_frame=self.stop_frame, host=self)
        args.update(kw)
        return cleanup.cleanup_once(self.path, **args)

    def status(self):
        return cleanup.status(self.path, signed('ticket', self.status_ticket, ORIGIN), trust=self.trust())

    @contextmanager
    def hold(self, scope):
        assert type(scope) is bytes
        old = self.scope
        self.scope = scope
        self.depth += 1
        try:
            yield self
        finally:
            self.depth -= 1
            self.scope = old

    def frozen_history(self):
        assert self.depth
        return self.before_history

    def read_history(self, source, ctx):
        assert self.depth and source in ('member','sql')
        self.history_reads.append(source)
        return dict(ctx, source=source, rows=deepcopy(self.history_rows))

    def frozen_backing(self):
        assert self.depth
        return deepcopy(self.preflight_backing)

    def fence_record(self):
        assert self.depth
        return self.durable_fence, self.fence_evidence

    def fence_trust(self):
        assert self.depth
        return self.fence_key.public_key().public_bytes_raw().hex(), self.realm

    def authority(self):
        assert self.depth
        return self.trust(), self.stop_bytes, deepcopy(self.stop_row), raw(self.resources)

    def check(self):
        assert self.depth
        return dict(scope_sha256=pin(self.scope), engine_id=ENGINE, native_fence_sha256=self.fence_id, expires=NOW+76,
                    lease_id=self.lease_id, coverage=list(self.coverage), journal_path=str(self.path))

    def native_status(self, request):
        assert self.depth and request == signed('ticket', self.status_ticket, ORIGIN)
        self.readbacks += 1
        return deepcopy(self.report), dict(self.leaves)

    def observe(self):
        assert self.depth
        return deepcopy(self.live)

    def remove(self, command, *, expires):
        assert self.depth and expires == NOW+75
        kind, action, flag, identity = command
        assert action == 'rm' and flag == '--'
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True)) as db:
            self.in_flight.extend(db.execute('select verified, dispatched from cleanup_claims').fetchall())
        self.calls.append((kind, identity))
        self.fault('before', kind, identity)
        if kind == 'container':
            assert identity == CID and self.live['worker']['id'] == CID
            self.live.update(worker=None, process=None, seat=None, workers=[], consumers={k: [] for k in ROLES})
        else:
            assert kind == 'volume'
            role, = [r for r, v in self.live['volumes'].items() if v and v['name'] == identity]
            self.live['volumes'][role] = None
            self.live['backing'][role] = None
        late = self.fault('after', kind, identity)
        return identity if late is None else late


class CleanupGate(TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(cleanup.time, 'time', return_value=NOW).start()

    @contextmanager
    def fixture(self):
        with tempfile.TemporaryDirectory(prefix='weyde-cleanup-', dir=SCRATCH) as td:
            p = Path(td) / 'host-cleanup.sqlite3'
            cleanup.provision_journal(p)
            yield Fixture(p)

    def refuse(self, f, code, **kw):
        before = f.path.read_bytes()
        with self.assertRaisesRegex(cleanup.Problem, '^'+code+'$'):
            f.execute(**kw)
        self.assertEqual(f.path.read_bytes(), before)
        self.assertEqual(f.calls, [])

    def test_missing_authority_snapshot_or_grant_refuses_before_claim(self):
        with self.fixture() as f:
            self.refuse(f, 'DOCKER_CLEANUP_NOT_AUTHORIZED', host=None)
        with self.fixture() as f:
            self.refuse(f, 'DOCKER_CLEANUP_NOT_AUTHORIZED', action_frame=signed('ticket', f.ticket, EXECUTOR))
        with self.fixture() as f:
            f.grant['public'] = f.executor
            self.refuse(f, 'DOCKER_CLEANUP_NOT_AUTHORIZED')
        with self.fixture() as f:
            f.resources['seat']['files']['AGENT.md'] = '0'*64
            self.refuse(f, 'DOCKER_CLEANUP_DRIFT')
        with self.fixture() as f:
            f.snapshot['resources_sha256'] = '0'*64
            f.status_ticket['snapshot'] = deepcopy(f.snapshot)
            self.refuse(f, 'DOCKER_CLEANUP_NOT_AUTHORIZED')
        with self.fixture() as f:
            f.ticket['expires'] = NOW
            self.refuse(f, 'DOCKER_CLEANUP_NOT_AUTHORIZED')

    def test_matched_durable_stop_and_exact_offline_prefix_are_required(self):
        for label, mutate, answer in (
            ('different bytes', lambda f: setattr(f, 'stop_bytes', b'not the stop frame'), 'STOP'),
            ('lost durable stop', lambda f: f.stop_row.update(state='unknown'), 'STOP'),
            ('untrusted stop signature', lambda f: [setattr(f, k, signed('proof', f.proof, ORIGIN)) for k in ('stop_bytes', 'stop_frame')], 'STOP'),
            ('execute not status', lambda f: f.status_ticket.update(format='de-docker-retire/1'), 'NOT_AUTHORIZED'),
            ('prefix three', lambda f: f.report['checks'].update(history_preserved=False), 'NATIVE'),
            ('forged final', lambda f: f.report['checks'].update(workspace_removed=True, install_removed=True), 'NATIVE'),
            ('truthy not bool', lambda f: f.report['checks'].update(device_revoked=1), 'NATIVE'),
            ('missing independent leaf', lambda f: f.leaves.pop('history_preserved'), 'NATIVE'),
            ('other stop leaf', lambda f: f.leaves.update(agent_stopped=raw(dict(f.stop_row, stop_frame_sha256='0'*64))), 'NATIVE'),
            ('other request', lambda f: f.report.update(request_id='0'*32), 'NATIVE'),
        ):
            with self.subTest(label=label), self.fixture() as f:
                mutate(f)
                self.refuse(f, 'DOCKER_CLEANUP_'+answer)

    def test_requires_enforcing_writer_window_and_exact_current_resources(self):
        for label, mutate, answer in (
            ('seat only', lambda f: setattr(f, 'coverage', ('seat',)), 'FENCE'),
            ('engine writer not held', lambda f: setattr(f, 'coverage', ('seat', 'native-writers')), 'FENCE'),
            ('generation drift', lambda f: f.live['worker'].update(generation='0'*32), 'DRIFT'),
            ('restarted', lambda f: f.live['process'].update(restarts=1), 'DRIFT'),
            ('installed registration drift', lambda f: f.live['seat'].update(release_sha256='0'*64), 'DRIFT'),
            ('relay epoch', lambda f: f.live['relay'].update(started_at=FINISH), 'DRIFT'),
            ('daemon change', lambda f: f.live.update(engine_id='other-daemon'), 'DRIFT'),
            ('extra worker', lambda f: f.live['workers'].append('e'*64), 'DRIFT'),
            ('siblings using volume', lambda f: f.live['consumers']['pair'].append('e'*64), 'DRIFT'),
            ('provisioning generation', lambda f: f.live['volumes']['state'].update(created_at=FINISH), 'DRIFT'),

            ('volume absent', lambda f: f.live['volumes'].update(state=None), 'DRIFT'),
            ('backing alias', lambda f: f.live['backing'].update(pair=f.live['backing']['boot']), 'DRIFT'),
            ('protected alias', lambda f: f.live['protected_backing'].append(f.live['backing']['boot']), 'DRIFT'),
            ('nested/bind alias', lambda f: f.live['overlaps'].append('detected'), 'DRIFT'),
            ('name collision in signed projection', self.signed_collision, 'DRIFT'),
        ):
            with self.subTest(label=label), self.fixture() as f:
                mutate(f)
                self.refuse(f, 'DOCKER_CLEANUP_'+answer)

    @staticmethod
    def signed_collision(f):
        f.resources['volumes']['pair']['name'] = f.resources['volumes']['boot']['name']
        f.snapshot['resources_sha256'] = pin(raw(f.resources))
        f.grant['snapshot_sha256'] = pin(raw(f.snapshot))
        f.bind()

    def test_rejects_same_metadata_backing_replacement_since_preflight(self):
        for changed in ('state', 'protected'):
            with self.subTest(changed=changed), self.fixture() as f:
                if changed == 'state':
                    f.live['backing']['state'] = pin(b'new inode')
                else:
                    f.live['protected_backing'].append(pin(b'other'))
                self.refuse(f, 'DOCKER_CLEANUP_DRIFT')

    def test_complete_removes_only_pinned_targets_and_retains_one_receipt(self):
        with self.fixture() as f:
            old = deepcopy(f.live)
            want = [('container', CID), *(('volume', old['volumes'][k]['name']) for k in ROLES)]
            self.assertEqual(f.status(), {'state': 'not_started'})
            receipt = f.execute()
            self.assertEqual(f.calls, want)
            self.assertEqual(f.in_flight, list(enumerate(range(1, 7))))
            self.assertIsNone(f.live['worker'])
            self.assertEqual(f.live['volumes'], dict.fromkeys(ROLES))
            self.assertEqual(f.live['relay'], old['relay'])
            self.assertEqual(f.live['protected_backing'], old['protected_backing'])
            self.assertEqual(receipt['state'], 'complete')
            self.assertEqual(receipt['verified'], list(STEPS))
            self.assertIsNone(receipt['uncertain'])
            self.assertEqual(receipt['report'], dict(f.report, state='departed', checks=dict.fromkeys(CHECKS, True)))
            before = f.path.read_bytes()
            self.assertEqual(f.status(), receipt)
            self.assertEqual(f.execute(), receipt)
            self.assertEqual(f.path.read_bytes(), before)
            self.assertEqual(f.calls, want)
            self.assertEqual(f.readbacks, 1)
            f.bind('4'*32)
            with self.assertRaisesRegex(cleanup.Problem, 'DOCKER_CLEANUP_OCCUPIED'):
                f.execute()
            self.assertEqual(f.calls, want)

    def test_lost_ack_guard_loss_and_no_absence_stop_at_durable_prefix(self):
        for fault, persisted, uncertain, calls in (
            ('lost ACK', [], 'container', 1), ('fence lost', ['container'], 'state', 2),
            ('replacement', ['container'], 'state', 2), ('still present', ['container'], 'state', 2),
            ('unexpected sibling', [], 'container', 1), ('expiry', [], 'container', 1),
        ):
            with self.subTest(fault=fault), self.fixture() as f:
                def inject(when, kind, identity):
                    if when != 'after':
                        return
                    if fault == 'lost ACK':
                        raise TimeoutError('simulated lost response after effect')
                    if fault == 'fence lost' and kind == 'volume':
                        f.coverage = ('seat',)
                    if fault in ('replacement', 'still present') and kind == 'volume':
                        f.live['volumes']['state'] = dict(f.resources['volumes']['state'])
                        if fault == 'replacement':
                            f.live['volumes']['state']['created_at'] = FINISH
                        f.live['backing']['state'] = pin(b'state')
                    if fault == 'unexpected sibling':
                        f.live['consumers']['pair'] = ['e'*64]
                    if fault == 'expiry':
                        cleanup.time.time.return_value = NOW+80
                f.fault = inject
                try:
                    receipt = f.execute()
                finally:
                    cleanup.time.time.return_value = NOW
                self.assertEqual((receipt['verified'], receipt['uncertain']), (persisted, uncertain))
                self.assertEqual(receipt['report'], f.report)
                self.assertEqual(len(f.calls), calls)
                self.assertEqual(f.status(), receipt)
                self.assertEqual(f.execute(), receipt)
                self.assertEqual(len(f.calls), calls)

    def test_crash_after_effect_and_reentrant_attempt_remain_spent(self):
        with self.fixture() as f:
            def crash(when, kind, identity):
                if when == 'after':
                    # Distinct read connections see the claimed intent before readback.
                    self.assertEqual(f.status()['uncertain'], 'container')
                    self.assertEqual(f.execute()['uncertain'], 'container')
                    raise KeyboardInterrupt()
            f.fault = crash
            with self.assertRaises(KeyboardInterrupt):
                f.execute()
            self.assertIsNone(f.live['worker'])
            self.assertEqual(f.status()['verified'], [])
            self.assertEqual(f.execute()['uncertain'], 'container')
            self.assertEqual(f.calls, [('container', CID)])
            self.assertEqual(f.readbacks, 1)

    def test_frozen_backing_is_bound_to_signed_durable_fence(self):
        with self.fixture() as f:
            # A current, internally consistent inventory cannot replace the proof-bound one.
            f.live['backing']['state'] = pin(b'new object')
            f.preflight_backing[0]['state'] = f.live['backing']['state']
            self.refuse(f, 'DOCKER_CLEANUP_FENCE')
        with self.fixture() as f:
            f.fence_evidence += b'\n'
            self.refuse(f, 'DOCKER_CLEANUP_FENCE')

    def test_journal_damage_is_not_an_empty_slot(self):
        with self.fixture() as f:
            f.path.write_bytes(b'not SQLite')
            self.refuse(f, 'DOCKER_CLEANUP_JOURNAL')
        with self.fixture() as f:
            f.path.unlink()
            with self.assertRaisesRegex(cleanup.Problem, 'DOCKER_CLEANUP_JOURNAL'):
                f.execute()
            self.assertFalse(f.path.exists())
            self.assertEqual(f.calls, [])

    def test_no_production_wiring(self):
        tenant = ROOT / 'de-server/tenant'
        for path in tenant.glob('*.py'):
            if path.name != 'docker_departure_cleanup.py':
                self.assertNotIn('docker_departure_cleanup', path.read_text(encoding='utf-8'), path.name)
        self.assertNotIn('docker_departure_protocol', (tenant/'docker_target.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    main(verbosity=2)
