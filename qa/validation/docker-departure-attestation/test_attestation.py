"""Isolated facts + real cryptography; does not invoke Docker or IM."""
from ast import FunctionDef, Module, parse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'de-server/tenant'))
import docker_departure_stop as stop
from store import Problem

RETAINED = HERE.parent / 'docker-departure-stop/evidence/6c1ba31470635a99aca34c446a9669e02779a5da4d37f4b4a021715ab87120d9/result.json'
SECONDS = 1_000_000_000
BASE = 1_800_000_000
NODE = """const c = require('node:crypto');
const fs = require('node:fs');
const raw = fs.readFileSync(0);
const k = c.createPrivateKey({key:Buffer.concat([Buffer.from('302e020100300506032b657004220420','hex'),Buffer.alloc(32,12)]), format:'der', type:'pkcs8'});
process.stdout.write(JSON.stringify({public:c.createPublicKey(k).export({format:'der',type:'spki'}).subarray(-32).toString('hex'),signature:c.sign(null,raw,k).toString('hex')}));"""


def utc():
    return datetime.now(timezone.utc).isoformat()


def raw(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def pin(data):
    return sha256(data).hexdigest()


def stamp(ns):
    s, frac = divmod(ns, SECONDS)
    return datetime.fromtimestamp(s, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S') + f'.{frac:09d}Z'


def key(byte):
    # Deliberately public fixture seed; these identities must never be trusted by deployment.
    return Ed25519PrivateKey.from_private_bytes(bytes([byte]) * 32)


CONTROLLER, EXECUTOR, FENCE, OTHER = (key(b) for b in (11, 12, 13, 14))


def public(k):
    return k.public_key().public_bytes_raw().hex()


def signed(name, obj, k):
    return raw({name: obj, 'signature': k.sign(raw(obj)).hex()})


def retained_input():
    contents = RETAINED.read_bytes()
    report = json.loads(contents)
    assert report['outcome'] == 'PASS' and report['cleanup_verified'] is True
    event, = [e for e in report['events'] if e['op'] == 'stop_receipt']
    saved = {k: v for k, v in event.items() if k not in ('op', 'at')}
    nonce = report['run']
    prefix = 'weyde-qa-stop-' + nonce
    target = dict(cid=saved['container_id'], name='/' + prefix + '-target', image=report['image'], nonce=nonce,
                  role='target', started=saved['started_at'], running=True, status='running', net='none',
                  ro=True, mounts=[], restarts=0)
    snapshot = dict(deployment=dict(tenant=prefix, workspace='isolated', employee='target', host='local',
                                    instance=nonce, revision=1, digest=pin(prefix.encode()), computer='fixture', room='fixture'),
                    container_id=target['cid'], image_id=target['image'], generation=nonce + '0' * 8,
                    resources_sha256=pin(raw(target)))
    assert saved['snapshot_sha256'] == pin(raw(snapshot))
    finish = saved['finished_at']
    floor = int(datetime.fromisoformat(finish.split('.')[0] + '+00:00').timestamp())
    return snapshot, saved, report['engine'], floor + 1, pin(contents)


class Fixture:
    def __init__(self, folder, *, retained=False):
        self.journal = folder / 'stop.sqlite'
        self.clock_calls, self.live_calls, self.fence_calls = [], [], []
        self.hashes = {}
        self.fence_override = None
        self.durable_signer, self.live_signer = FENCE, FENCE
        base = BASE
        if retained:
            self.snapshot, self.receipt, engine, base, self.hashes['retained_file'] = retained_input()
        else:
            self.snapshot = dict(deployment=dict(tenant='fixture-t', workspace='fixture-w', employee='fixture-e',
                                                 host='fixture-h', instance='fixture-i', revision=7, digest='5'*64,
                                                 computer='fixture-c', room='fixture-r'),
                                 container_id='1'*64, image_id='sha256:'+'2'*64, generation='3'*32, resources_sha256='4'*64)
            self.receipt = dict(state='stopped', container_id='1'*64, started_at=stamp((base-1)*SECONDS+1),
                                finished_at=stamp((base-1)*SECONDS+3), snapshot_sha256=pin(raw(self.snapshot)),
                                request_id='6'*32, grant_id='7'*32)
            engine = 'engine-isolated'
        self.base = base
        self.time = base * SECONDS + 100
        self.pre_stop = stamp((base-2)*SECONDS+500_000_000 if retained else (base-1)*SECONDS+2)
        self.original_started = self.receipt['started_at']
        self.scope = pin(raw(['fixture-native-realm', self.snapshot['deployment']['workspace']]))
        self.grant = dict(format='de-docker-im-grant/1', grant_id=self.receipt['grant_id'],
                          snapshot_sha256=self.receipt['snapshot_sha256'], public=public(CONTROLLER),
                          executor_public=public(EXECUTOR), owner='fixture-owner', manager='fixture-manager',
                          engine_id=engine, relay_id='8'*64, relay_started_at=stamp((base-10)*SECONDS), sessions_sha256='9'*64)
        self.ticket = dict(format='de-docker-retire/1', snapshot=self.snapshot,
                           request_id=self.receipt['request_id'], grant_id=self.receipt['grant_id'], expires=base+60)
        self.ticket_signer = CONTROLLER
        self.live = {k:self.snapshot[k] for k in ('container_id','image_id','generation','resources_sha256')}
        self.live.update({k:self.grant[k] for k in ('engine_id','relay_id','relay_started_at')})
        self.live.update(started_at=self.receipt['started_at'], finished_at=self.receipt['finished_at'], status='exited',
                         running=False, restarting=False, paused=False, dead=False, restart_count=0,
                         restart_policy='no', worker_ids=[self.snapshot['container_id']], relay_ids=[self.grant['relay_id']])
        self.fence_changes, self.live_fence_changes = {}, {}
        self.mutation = None
        self.node_receipt = None
        self.action_override = None
        self.fence_transport = None
        self.jump_after_fence = None
        self.authority = True
        self.write_stop()

    def write_stop(self, state='stopped'):
        seat, snapshot_pin = stop.scope(self.snapshot, self.receipt['request_id'], self.receipt['grant_id'])
        assert snapshot_pin == self.receipt['snapshot_sha256']
        if not self.journal.exists():
            stop.provision_journal(self.journal)
        with closing(sqlite3.connect(self.journal)) as db:
            db.execute('DELETE FROM stop_claims')
            if state != 'not_started':
                db.execute('INSERT INTO stop_claims VALUES(?,?,?,?,?,?,?)', (seat, self.receipt['request_id'], self.receipt['grant_id'],
                           snapshot_pin, self.receipt['container_id'], self.receipt['started_at'],
                           self.receipt['finished_at'] if state == 'stopped' else None))
            db.commit()

    def now(self):
        self.clock_calls.append(self.time)
        self.time += 4
        return self.clock_calls[-1]

    def observe(self, container_id):
        self.live_calls.append(container_id)
        assert container_id == self.receipt['container_id']
        if self.mutation:
            self.mutation()
        observation = {'observed_at': stamp(self.time-2), **self.live}
        self.hashes['physical_observation'] = pin(raw(observation))
        return observation

    def fence(self, binding_bytes, challenge):
        self.fence_calls.append(challenge)
        if self.fence_transport == 'timeout':
            raise TimeoutError('fixture boundary unavailable')
        binding = dict(json.loads(binding_bytes))
        assert binding['engine_id'] == self.grant['engine_id']
        evidence = dict(format='de-docker-native-fence/1', policy='exclusive-native-writers/1', binding=binding,
                        lease_id='ab'*16, epoch='bc'*16, acquired_at=stamp((self.base-8)*SECONDS),
                        committed_at=stamp((self.base-4)*SECONDS), expires=self.base+40,
                        receipt_sha256=pin(b'isolated durable assertion, not real enforcement'))
        evidence.update(self.fence_changes)
        if 'binding_change' in evidence:
            k,v = evidence.pop('binding_change')
            evidence['binding'][k] = v
        durable = signed('evidence', evidence, self.durable_signer)
        if self.fence_override:
            durable = self.fence_override(durable)
        live = dict(format='de-docker-native-fence-live/1', evidence_sha256=pin(durable), challenge=challenge,
                    state='held', observed_at=stamp(self.time-2))
        live.update(self.live_fence_changes)
        live_bytes = signed('live', live, self.live_signer)
        self.hashes.update(binding=pin(binding_bytes), durable_fence=pin(durable), live_fence=pin(live_bytes))
        return durable, live_bytes

    def clock(self):
        # First check after the reader is still inside the lease; final check can expire.
        if self.jump_after_fence is not None and self.fence_calls and len(self.clock_calls) % 5 == 4:
            self.time = self.jump_after_fence
        return self.now()

    def start(self, mod, *, issue=True, **override):
        journal = self.journal.stat()
        settings = dict(stop_journal=self.journal, journal_device=journal.st_dev, journal_inode=journal.st_ino,
                        snapshot_bytes=raw(self.snapshot), grant_bytes=raw(self.grant), controller_public=public(CONTROLLER),
                        executor_public=public(EXECUTOR), fence_public=public(FENCE), fence_scope_sha256=self.scope,
                        worker_started_at=self.original_started, pre_stop_observed_at=self.pre_stop)
        self.hashes.update(snapshot=pin(settings['snapshot_bytes']), grant=pin(settings['grant_bytes']),
                           journal_before=pin(self.journal.read_bytes()))
        settings.update(override)
        self.attestor = mod.ValidationAttestor(mod.Anchors(**settings), observe_stopped=self.observe,
                                              read_fence=self.fence if self.authority else None, now_ns=self.clock)
        if not issue:
            return
        self.action = signed('ticket', self.ticket, self.ticket_signer)
        if self.action_override:
            self.action = self.action_override(self.action)
        self.hashes['action'] = pin(self.action)

    def expected(self, prepared):
        return dict(format='de-docker-im-stopped/1', snapshot_sha256=self.receipt['snapshot_sha256'],
                    grant_id=self.receipt['grant_id'], request_id=self.receipt['request_id'], engine_id=self.grant['engine_id'],
                    container_id=self.receipt['container_id'], image_id=self.snapshot['image_id'], generation=self.snapshot['generation'],
                    resources_sha256=self.snapshot['resources_sha256'], started_at=self.receipt['started_at'],
                    finished_at=self.receipt['finished_at'], relay_id=self.grant['relay_id'], relay_started_at=self.grant['relay_started_at'],
                    worker_state='exited', native_fence='exclusive-native-writers/1',
                    native_fence_sha256=pin(prepared.fence_evidence_bytes),
                    expires=min(self.ticket['expires'], self.fence_changes.get('expires', self.base+40)))


def helper_wire(frame, action, grant, now):
    # Run the unchanged consumer's *pure wire validators*, not its entrypoint,
    # helper image, namespace, reads or matrix (this is Windows, no fcntl).
    source = ROOT / 'deploy/docker-departure-helper/retire_im.py'
    names = {'need', 'matches', 'hexstr', 'ident', 'shape', 'canon', 'pin', 'checked_snapshot', 'fresh', 'signed',
             'verify_ticket', 'docker_stamp', 'verify_stop'}
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    class Refusal(ValueError):
        pass
    env = dict(globals(), InvalidSignature=InvalidSignature, Ed25519PublicKey=Ed25519PublicKey, Refusal=Refusal)
    tree = parse(source.read_bytes(), str(source))
    items = [n for n in tree.body if isinstance(n, FunctionDef) and n.name in names]
    assert {n.name for n in items} == names
    # Use the actual consumer's wire constants as written, not a duplicate oracle.
    from ast import Assign, Name
    constants = {'TARGET', 'DEPLOYMENT', 'SNAPSHOT', 'TICKET', 'ACTION', 'STATUS', 'INSPECT', 'PROOF', 'PROOF_KEYS'}
    defs = [n for n in tree.body if isinstance(n, Assign) and len(n.targets)==1
            and isinstance(n.targets[0], Name) and n.targets[0].id in constants]
    assert len(defs) == len(constants)
    exec(compile(Module(body=defs+items, type_ignores=[]), str(source), 'exec'), env)
    ticket = env['verify_ticket'](json.loads(action), grant, 'execute', now)
    return env['verify_stop'](json.loads(frame), ticket, grant, now)


def positive(f, mod, *, node=False):
    f.start(mod)
    prepared = f.attestor.prepare(f.action)
    proof = f.expected(prepared)
    assert prepared.proof_bytes == raw(proof)
    assert json.loads(prepared.fence_live_bytes)['live']['evidence_sha256'] == proof['native_fence_sha256']
    if node:
        proc = subprocess.run([shutil.which('node'), '-e', NODE], input=prepared.proof_bytes, capture_output=True, check=True, timeout=10)
        peer = json.loads(proc.stdout)
        assert peer['public'] == public(EXECUTOR)
        frame = raw(dict(proof=proof, signature=peer['signature']))
        f.node_receipt = {'exit': proc.returncode, 'public': peer['public'], 'command': 'node -e <NODE from test_attestation.py>'}
    else:
        frame = signed('proof', proof, EXECUTOR)
    f.hashes['executor_frame'] = pin(frame)
    verified = f.attestor.verify(f.action, frame)
    assert verified.proof_bytes == prepared.proof_bytes
    assert verified.helper_frame_bytes == frame
    assert helper_wire(frame, f.action, f.grant, f.base) == proof
    assert verified.fence_evidence_bytes == prepared.fence_evidence_bytes
    assert verified.fence_live_bytes != prepared.fence_live_bytes
    assert len(set(f.fence_calls)) == len(f.fence_calls) == 2
    assert f.live_calls == [f.receipt['container_id']] * 2
    return {'helper_frame': json.loads(frame), 'helper_frame_sha256': pin(frame),
            'fence_evidence': json.loads(verified.fence_evidence_bytes), 'fresh_fence_readback': json.loads(verified.fence_live_bytes)}


def refuse(f, mod, expected, *, changes=None, anchors=None, verify_with=None, reads=None):
    if changes:
        changes(f)
    try:
        f.start(mod, **(anchors or {}))
        if verify_with is None:
            f.attestor.prepare(f.action)
        else:
            p = f.attestor.prepare(f.action)
            frame = verify_with(f, p)
            f.hashes['executor_frame'] = pin(frame)
            f.attestor.verify(f.action, frame)
    except Problem as e:
        assert (e.status, e.code) == (409, expected), (e.status, e.code, expected)
        if reads is not None:
            assert (len(f.live_calls), len(f.fence_calls)) == reads
        return {'refusal': e.code, 'status': e.status}
    raise AssertionError('validation unexpectedly produced proof bytes')


def case_rows():
    yield 'signed_helper_frame_node', False, lambda f,m: positive(f,m,node=True)
    yield 'retained_inert_stop_receipt', True, positive
    for name, field, value in [
        ('different_physical_container','container_id','ef'*32), ('wrong_engine','engine_id','foreign-engine'),
        ('wrong_image','image_id','sha256:'+'fe'*32), ('wrong_generation','generation','80'*16),
        ('resource_or_mount_drift','resources_sha256','ef'*32), ('relay_replaced','relay_id','ef'*32),
        ('relay_epoch_changed','relay_started_at',stamp((BASE-11)*SECONDS)), ('restart_count','restart_count',1),
        ('restart_policy','restart_policy','always'), ('restarted_changed_epoch','started_at',stamp((BASE-1)*SECONDS+2)),
        ('started_again','running',True), ('restarting','restarting',True), ('dead','dead',True), ('paused','paused',True),
        ('status_created','status','created'), ('status_missing','status',None),
        ('sibling_worker','worker_ids',['1'*64,'a'*64]), ('duplicate_worker','worker_ids',['1'*64,'1'*64]),
        ('scope_relay_ambiguous','relay_ids',['8'*64,'a'*64]), ('bool_restart_count','restart_count',False),
        ('observed_at_finish','observed_at',stamp((BASE-1)*SECONDS+3)), ('observed_stale','observed_at',stamp((BASE-1)*SECONDS+4)),
        ('observed_future','observed_at',stamp(BASE*SECONDS+99999)), ('offset_not_utc_z','observed_at',stamp(BASE*SECONDS+6)[:-1]+'+00:00')]:
        yield name, False, lambda f,m,k=field,v=value: refuse(f,m,'DOCKER_ATTESTATION_OBSERVATION',
                                                                changes=lambda x: x.live.update({k:v}),reads=(1,0))
    for name, code, change in [
        ('no_authority','DOCKER_ATTESTATION_FENCE_UNAVAILABLE',lambda x:setattr(x,'authority',False)),
        ('journal_unknown','DOCKER_ATTESTATION_STOP',lambda x:x.write_stop('unknown')),
        ('journal_absent_row','DOCKER_ATTESTATION_STOP',lambda x:x.write_stop('not_started')),
        ('stop_equal_nanoseconds','DOCKER_ATTESTATION_STOP',lambda x:(x.receipt.update(finished_at=x.receipt['started_at']),x.write_stop())),
        ('stop_reverse_nanoseconds','DOCKER_ATTESTATION_STOP',lambda x:(x.receipt.update(finished_at=stamp((BASE-1)*SECONDS)),x.write_stop())),
        ('stop_future','DOCKER_ATTESTATION_STOP',lambda x:(x.receipt.update(finished_at=stamp(BASE*SECONDS+99999)),x.write_stop())),
        ('stop_offset_not_z','DOCKER_ATTESTATION_STOP',lambda x:(x.receipt.update(finished_at=x.receipt['finished_at'][:-1]+'+00:00'),x.write_stop())),
        ('action_expired','DOCKER_ATTESTATION_TICKET',lambda x:x.ticket.update(expires=BASE)),
        ('action_too_far','DOCKER_ATTESTATION_TICKET',lambda x:x.ticket.update(expires=BASE+91)),
        ('action_status_not_execute','DOCKER_ATTESTATION_TICKET',lambda x:x.ticket.update(format='de-docker-retire-status/1')),
        ('action_other_key','DOCKER_ATTESTATION_TICKET',lambda x:setattr(x,'ticket_signer',OTHER)),
        ('action_wrong_snapshot','DOCKER_ATTESTATION_TICKET',lambda x:x.ticket.update(snapshot=dict(x.snapshot,deployment=dict(x.snapshot['deployment'],instance='other')))),
        ('action_duplicate_sig','DOCKER_ATTESTATION_TICKET',lambda x:setattr(x,'action_override',lambda a:b'{"signature":"aaa",'+a[1:])),
        ('action_noncanonical','DOCKER_ATTESTATION_TICKET',lambda x:setattr(x,'action_override',lambda a:a+b'\n')),
        ('grant_wrong_executor','DOCKER_ATTESTATION_ANCHOR',lambda x:x.grant.update(executor_public=public(OTHER))),
        ('grant_same_fence_executor','DOCKER_ATTESTATION_ANCHOR',lambda x:x.grant.update(executor_public=public(FENCE))),
        ('journal_missing','DOCKER_ATTESTATION_STOP',lambda x:setattr(x,'mutation',lambda: x.write_stop('unknown'))),
    ]:
        reads = (1,1) if name=='journal_missing' else (0,0)
        yield name, False, lambda f,m,c=code,a=change,r=reads: refuse(f,m,c,changes=a,reads=r)
    yield 'journal_wrong_inode', False, lambda f,m: refuse(f,m,'DOCKER_ATTESTATION_ANCHOR',anchors={'journal_inode':1},reads=(0,0))
    for field,value in [('tenant','other'),('workspace','other'),('employee','other'),('host','other'),('instance','other'),
                        ('snapshot_sha256','a'*64),('request_id','a'*32),('grant_id','a'*32),('grant_sha256','a'*64),
                        ('engine_id','other-engine'),('container_id','a'*64),('image_id','sha256:'+'a'*64),('generation','a'*32),
                        ('resources_sha256','a'*64),('started_at',stamp((BASE-1)*SECONDS+2)),('relay_id','a'*64),
                        ('relay_started_at',stamp((BASE-6)*SECONDS)),('fence_scope_sha256','a'*64),('executor_public',public(OTHER))]:
        yield 'fence_cross_binding_'+field, False, lambda f,m,k=field,v=value: refuse(f,m,'DOCKER_ATTESTATION_FENCE',
                                           changes=lambda x:x.fence_changes.update(binding_change=(k,v)),reads=(1,1))
    for name, changes in [
        ('fence_closed',lambda x:x.live_fence_changes.update(state='closed')),
        ('fence_ambiguous',lambda x:x.live_fence_changes.update(state='unknown')),
        ('fence_expired',lambda x:x.fence_changes.update(expires=BASE)),
        ('fence_late_acquisition',lambda x:x.fence_changes.update(acquired_at=stamp((BASE-1)*SECONDS+3),committed_at=stamp((BASE-1)*SECONDS+3))),
        ('fence_future',lambda x:x.fence_changes.update(acquired_at=stamp((BASE+1)*SECONDS),committed_at=stamp((BASE+1)*SECONDS))),
        ('fence_live_future',lambda x:x.live_fence_changes.update(observed_at=stamp(BASE*SECONDS+9999))),
        ('fence_live_before_stop_observation',lambda x:x.live_fence_changes.update(observed_at=stamp(BASE*SECONDS+6))),
        ('fence_live_wrong_challenge',lambda x:x.live_fence_changes.update(challenge='fa'*32)),
        ('fence_live_wrong_durable_digest',lambda x:x.live_fence_changes.update(evidence_sha256='fa'*32)),
        ('fence_durable_wrong_key',lambda x:setattr(x,'durable_signer',EXECUTOR)),
        ('fence_live_wrong_key',lambda x:setattr(x,'live_signer',OTHER)),
        ('fence_durable_noncanonical',lambda x:setattr(x,'fence_override',lambda a:a+b'\n')),
        ('fence_durable_extra_claim',lambda x:x.fence_changes.update(durable=True)),
    ]:
        yield name, False, lambda f,m,a=changes: refuse(f,m,'DOCKER_ATTESTATION_FENCE',changes=a,reads=(1,1))
    yield 'fence_unreachable', False, lambda f,m: refuse(f,m,'DOCKER_ATTESTATION_FENCE_UNAVAILABLE',
                                                         changes=lambda x:setattr(x,'fence_transport','timeout'),reads=(1,1))
    yield 'fence_expires_before_return', False, lambda f,m: refuse(f,m,'DOCKER_ATTESTATION_FENCE',
                                changes=lambda x:setattr(x,'jump_after_fence',(BASE+40)*SECONDS),reads=(1,1))
    yield 'action_expires_before_return', False, lambda f,m: refuse(f,m,'DOCKER_ATTESTATION_TICKET',
                 changes=lambda x:(x.ticket.update(expires=BASE+20),setattr(x,'jump_after_fence',(BASE+20)*SECONDS)),reads=(1,1))
    yield 'helper_controller_cannot_sign', False, lambda f,m: refuse(f,m,'DOCKER_ATTESTATION_EXECUTOR',
                                                        verify_with=lambda x,p:signed('proof',json.loads(p.proof_bytes),CONTROLLER))
    yield 'helper_signed_proof_must_match', False, lambda f,m: refuse(f,m,'DOCKER_ATTESTATION_EXECUTOR',
                                                        verify_with=lambda x,p:signed('proof',dict(json.loads(p.proof_bytes),expires=BASE+41),EXECUTOR))


def main():
    failures = 0
    for name, retained, check in case_rows():
        result = {'check': name, 'time_start': utc(), 'fixture': 'retained receipt replay' if retained else 'synthetic isolated',
                  'status': 'FAIL'}
        with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR'], prefix='de-attestation-') as tmp:
            f = Fixture(Path(tmp), retained=retained)
            try:
                import docker_departure_attestation as mod
                result['receipt'] = check(f,mod)
                after = pin(f.journal.read_bytes())
                f.hashes['journal_after'] = after
                if name != 'journal_missing':
                    assert after == f.hashes['journal_before'], 'read-only verifier changed SQLite file'
                result['status'] = 'PASS'
            except Exception as e:
                failures += 1
                result['error'] = f'{type(e).__name__}: {e}'
            result.update(time_end=utc(), inputs=f.hashes, clock_ns=f.clock_calls, observed_ids=f.live_calls,
                          fence_challenges=f.fence_calls, node=f.node_receipt)
        print(json.dumps(result), flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
