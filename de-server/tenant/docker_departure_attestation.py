"""Private, validation-only target contract for Docker departure proof bytes.

No production factory, private-key access, proof publication, or helper invocation.
Only the signed action/frame are wire inputs. Construct anchors and readers in
trusted host code, never from a request. An authenticated fence reader has to be
backed by actual exclusion, not merely a signer or a cooperative lock.
"""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import json
import re
import secrets
import stat
import time

from docker_departure_stop import status as stop_status
from store import Problem, canon, digest, need

ANCHOR = 'DOCKER_ATTESTATION_ANCHOR'
TICKET = 'DOCKER_ATTESTATION_TICKET'
STOP = 'DOCKER_ATTESTATION_STOP'
OBSERVATION = 'DOCKER_ATTESTATION_OBSERVATION'
FENCE = 'DOCKER_ATTESTATION_FENCE'
UNAVAILABLE = 'DOCKER_ATTESTATION_FENCE_UNAVAILABLE'
EXECUTOR = 'DOCKER_ATTESTATION_EXECUTOR'
CLOCK = 'DOCKER_ATTESTATION_CLOCK'

_TARGET = {'tenant', 'workspace', 'employee', 'host', 'instance'}
_RESOURCES = ('container_id', 'image_id', 'generation', 'resources_sha256')
_RELAY = ('engine_id', 'relay_id', 'relay_started_at')
_GRANT = {'format', 'snapshot_sha256', 'grant_id', 'public', 'executor_public', 'owner', 'manager',
          'engine_id', 'relay_id', 'relay_started_at', 'sessions_sha256'}
_STOP_FIELDS = {'state', 'container_id', 'started_at', 'finished_at', 'snapshot_sha256', 'request_id', 'grant_id'}
_LIVE = set(_RESOURCES + _RELAY) | {'observed_at', 'started_at', 'finished_at', 'status', 'running', 'restarting',
                                   'paused', 'dead', 'restart_count', 'restart_policy', 'worker_ids', 'relay_ids'}
_FENCE_FIELDS = {'format', 'policy', 'binding', 'lease_id', 'epoch', 'acquired_at', 'committed_at', 'expires', 'receipt_sha256'}
_FENCE_LIVE = {'format', 'evidence_sha256', 'challenge', 'state', 'observed_at'}
_POLICY = 'exclusive-native-writers/1'
_NS = 1_000_000_000
_UNIX = datetime(1970, 1, 1)
_LIMIT = 8192


@dataclass(frozen=True, slots=True)
class Anchors:
    """Operator-selected frozen bytes and identities, not values from the action.

    Pre-stop StartedAt and observation time come from the pinned physical
    preflight/stop precondition. The journal must remain on one trusted local
    filesystem in a private, protected path outside worker volumes, with its
    device/inode frozen before stopping. The caller owns seat/resource leases
    and protects all path ancestors from replacement. The native scope digest
    identifies the real writer domain (datastore/realm + workspace), not merely
    the workspace spelling; it must come from separate operator provisioning.
    All public keys are raw 32-byte Ed25519 in lowercase hex, independently pinned.
    """

    stop_journal: Path
    journal_device: int
    journal_inode: int
    snapshot_bytes: bytes
    grant_bytes: bytes
    controller_public: str
    executor_public: str
    fence_public: str
    fence_scope_sha256: str
    worker_started_at: str
    pre_stop_observed_at: str


@dataclass(frozen=True, slots=True)
class ValidationResult:
    proof_bytes: bytes
    fence_evidence_bytes: bytes
    fence_live_bytes: bytes
    helper_frame_bytes: bytes | None = None


def _check(ok, code):
    need(ok, 409, code)


def _shape(obj, keys):
    return type(obj) is dict and obj.keys() == keys


def _matches(pattern, value):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def _hex(value, width):
    return _matches('[0-9a-f]{%d}' % width, value)


def _ident(value):
    return _matches(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', value)


def _bytes(obj):
    return canon(obj).encode('utf-8')


def _decode(raw, code):
    def unique(pairs):
        obj = dict(pairs)
        _check(len(obj) == len(pairs), code)
        return obj

    _check(type(raw) is bytes and 0 < len(raw) <= _LIMIT, code)
    try:
        obj = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
        # Also rejects nonfinite numbers, escaped surrogates, BOM/whitespace,
        # and alternate serializations of the signed bytes.
        _check(_bytes(obj) == raw, code)
    except (ValueError, RecursionError):
        raise Problem(409, code) from None
    return obj


def _verify(obj, signature, public, code):
    _check(_hex(signature, 128), code)
    try:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        raise Problem(409, 'DOCKER_ATTESTATION_CRYPTO_UNAVAILABLE') from None
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(bytes.fromhex(signature), _bytes(obj))
    except UnsupportedAlgorithm:
        raise Problem(409, 'DOCKER_ATTESTATION_CRYPTO_UNAVAILABLE') from None
    except (InvalidSignature, ValueError):
        raise Problem(409, code) from None


def _signed(raw, name, public, code):
    frame = _decode(raw, code)
    _check(_shape(frame, {name, 'signature'}) and type(frame[name]) is dict, code)
    _verify(frame[name], frame['signature'], public, code)
    return frame[name]


def _stamp(value, code):
    _check(_matches(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z', value), code)
    whole, _, fraction = value[:-1].partition('.')
    try:
        dt = datetime.fromisoformat(whole)
    except ValueError:
        raise Problem(409, code) from None
    _check(dt.year > 1, code)
    delta = dt - _UNIX
    return (delta.days * 86400 + delta.seconds) * _NS + int(fraction.ljust(9, '0'))


def _journal_identity(a, code):
    path = a.stop_journal
    _check(isinstance(path, Path) and path.is_absolute() and
           type(a.journal_device) is int and a.journal_device >= 0 and
           type(a.journal_inode) is int and a.journal_inode > 0, code)
    try:
        meta = path.lstat()
        _check(path.resolve(strict=True) == path and stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and
               (meta.st_dev, meta.st_ino) == (a.journal_device, a.journal_inode), code)
    except (OSError, RuntimeError, ValueError):
        raise Problem(409, code) from None


def _anchors(a):
    _check(type(a) is Anchors, ANCHOR)
    _journal_identity(a, ANCHOR)
    _check(all(_hex(k, 64) for k in (a.controller_public, a.executor_public, a.fence_public, a.fence_scope_sha256)) and
           len({a.controller_public, a.executor_public, a.fence_public}) == 3, ANCHOR)
    s, g = _decode(a.snapshot_bytes, ANCHOR), _decode(a.grant_bytes, ANCHOR)
    _check(_shape(s, {'deployment', *_RESOURCES}) and _shape(s['deployment'], _TARGET | {'revision', 'digest', 'computer', 'room'}), ANCHOR)
    d = s['deployment']
    _check(all(_ident(d[k]) for k in _TARGET | {'computer', 'room'}) and type(d['revision']) is int and 0 < d['revision'] < 2**53 and
           _hex(d['digest'], 64) and _hex(s['container_id'], 64) and _hex(s['generation'], 32) and
           _matches(r'sha256:[0-9a-f]{64}', s['image_id']) and _hex(s['resources_sha256'], 64), ANCHOR)
    _check(_shape(g, _GRANT) and g['format'] == 'de-docker-im-grant/1' and g['snapshot_sha256'] == digest(a.snapshot_bytes) and
           _hex(g['grant_id'], 32) and g['public'] == a.controller_public and g['executor_public'] == a.executor_public and
           _ident(g['owner']) and _ident(g['manager']) and len({g['owner'], g['manager'], d['employee']}) == 3 and
           _matches(r'[A-Za-z0-9][A-Za-z0-9:_.-]{7,127}', g['engine_id']) and _hex(g['relay_id'], 64) and
           g['relay_id'] != s['container_id'] and _hex(g['sessions_sha256'], 64), ANCHOR)
    _check(_stamp(g['relay_started_at'], ANCHOR) <= _stamp(a.worker_started_at, ANCHOR) <=
           _stamp(a.pre_stop_observed_at, ANCHOR), ANCHOR)
    return s, g


def _stop(a, s, g, rid):
    _journal_identity(a, STOP)
    try:
        row = stop_status(a.stop_journal, s, rid, g['grant_id'])
    except (OSError, ValueError):
        raise Problem(409, STOP) from None
    _journal_identity(a, STOP)
    _check(_shape(row, _STOP_FIELDS) and row['state'] == 'stopped' and row['container_id'] == s['container_id'] and
           row['request_id'] == rid and row['grant_id'] == g['grant_id'] and row['snapshot_sha256'] == g['snapshot_sha256'] and
           row['started_at'] == a.worker_started_at, STOP)
    return row


def _observation(live, s, g, row, begun, ended, finished):
    _check(_shape(live, _LIVE) and all(live[k] == s[k] for k in _RESOURCES) and all(live[k] == g[k] for k in _RELAY) and
           all(live[k] == row[k] for k in ('started_at', 'finished_at')) and live['status'] == 'exited' and
           all(live[k] is False for k in ('running', 'restarting', 'paused', 'dead')) and
           type(live['restart_count']) is int and live['restart_count'] == 0 and live['restart_policy'] == 'no' and
           type(live['worker_ids']) is list and live['worker_ids'] == [s['container_id']] and
           type(live['relay_ids']) is list and live['relay_ids'] == [g['relay_id']], OBSERVATION)
    observed = _stamp(live['observed_at'], OBSERVATION)
    _check(finished < observed and begun <= observed <= ended, OBSERVATION)
    return observed


def _fence(reply, public, binding, challenge, pre_stop, observed, begun, ended):
    _check(type(reply) is tuple and len(reply) == 2, FENCE)
    durable, liveness = reply
    e = _signed(durable, 'evidence', public, FENCE)
    _check(_shape(e, _FENCE_FIELDS) and e['format'] == 'de-docker-native-fence/1' and e['policy'] == _POLICY and
           e['binding'] == binding and _hex(e['lease_id'], 32) and _hex(e['epoch'], 32) and
           _hex(e['receipt_sha256'], 64) and type(e['expires']) is int and e['expires'] > ended // _NS, FENCE)
    _check(_stamp(e['acquired_at'], FENCE) <= _stamp(e['committed_at'], FENCE) <= pre_stop, FENCE)
    l = _signed(liveness, 'live', public, FENCE)
    _check(_shape(l, _FENCE_LIVE) and l['format'] == 'de-docker-native-fence-live/1' and l['state'] == 'held' and
           l['challenge'] == challenge and l['evidence_sha256'] == digest(durable), FENCE)
    checked = _stamp(l['observed_at'], FENCE)
    _check(observed < checked and begun <= checked <= ended, FENCE)
    return e['expires']


def _read(reader, code, *args):
    try:
        return reader(*args)
    except Exception:
        # These are trusted transport adapters: an operational failure is not evidence.
        raise Problem(409, code) from None


class ValidationAttestor:
    """Host-only contract; never use validation success as production admission.

    observe_stopped(exact_container_id) must freshly read the pinned engine by
    full ID, bracket/confirm its resource snapshot, safe relay namespace and
    live relay epoch, and enumerate all scoped workers/relays (even stopped).
    Its _LIVE projection contains the recomputed, not echoed, resource digest.
    observed_at is the trusted UTC completion of that read, not FinishedAt.

    read_fence(canonical_binding_bytes, challenge_hex) returns exactly a tuple
    of canonical signed durable evidence and a fresh signed live response.
    It must check the *same uninterrupted* exclusive lease epoch, never reuse
    an epoch after any gap/reacquisition, re-read retained enforcement evidence
    by provenance, and refuse any ambiguity. A signature verifies the peer and
    assertion, not enforcement; no production peer is provided. No request
    may supply the reader. The future orchestrator separately owns enforcing
    exclusion through helper exit and authoritative readback; these methods
    do not acquire or retain a lease, publish proof, or authorize any action.
    """

    def __init__(self, anchors: Anchors, *, observe_stopped, read_fence=None, now_ns=time.time_ns):
        self._anchors = anchors
        self._observe_stopped = observe_stopped
        self._read_fence = read_fence
        self._now_ns = now_ns

    def _now(self, previous=0):
        value = _read(self._now_ns, CLOCK)
        _check(type(value) is int and value > 0 and value >= previous, CLOCK)
        return value

    def prepare(self, action_bytes: bytes) -> ValidationResult:
        """Revalidate target facts and return *unsigned* helper proof and fence receipts."""
        return self._validate(action_bytes, None)

    def verify(self, action_bytes: bytes, helper_frame_bytes: bytes) -> ValidationResult:
        """Verify an external executor frame and freshly revalidate all target facts."""
        _check(type(helper_frame_bytes) is bytes, EXECUTOR)
        return self._validate(action_bytes, helper_frame_bytes)

    def _validate(self, action_bytes, helper_frame_bytes):
        _check(callable(self._read_fence), UNAVAILABLE)
        _check(callable(self._observe_stopped), OBSERVATION)
        a = self._anchors
        s, g = _anchors(a)
        now = self._now()
        t = _signed(action_bytes, 'ticket', a.controller_public, TICKET)
        _check(_shape(t, {'format', 'snapshot', 'request_id', 'grant_id', 'expires'}) and
               t['format'] == 'de-docker-retire/1' and t['grant_id'] == g['grant_id'] and
               _bytes(t['snapshot']) == a.snapshot_bytes and _hex(t['request_id'], 32) and type(t['expires']) is int and
               now // _NS < t['expires'] <= now // _NS + 90, TICKET)
        external = None if helper_frame_bytes is None else _signed(helper_frame_bytes, 'proof', a.executor_public, EXECUTOR)
        row = _stop(a, s, g, t['request_id'])
        finished = _stamp(row['finished_at'], STOP)
        started, pre_stop = _stamp(a.worker_started_at, STOP), _stamp(a.pre_stop_observed_at, STOP)
        begun = self._now(now)
        _check(started <= pre_stop < finished <= begun, STOP)
        live = _read(self._observe_stopped, OBSERVATION, s['container_id'])
        ended = self._now(begun)
        observed = _observation(live, s, g, row, begun, ended, finished)

        binding = {k: s['deployment'][k] for k in _TARGET}
        binding.update({k: s[k] for k in _RESOURCES})
        binding.update({k: g[k] for k in _RELAY + ('grant_id', 'snapshot_sha256', 'executor_public')})
        binding.update(request_id=t['request_id'], action_sha256=digest(action_bytes), grant_sha256=digest(a.grant_bytes),
                       started_at=a.worker_started_at, fence_scope_sha256=a.fence_scope_sha256)
        challenge = secrets.token_hex(32)
        reply = _read(self._read_fence, UNAVAILABLE, _bytes(binding), challenge)
        checked = self._now(ended)
        fence_exp = _fence(reply, a.fence_public, binding, challenge, pre_stop, observed, ended, checked)
        _check(_stop(a, s, g, t['request_id']) == row, STOP)
        expires = min(t['expires'], fence_exp)
        proof = {k: g[k] for k in _RELAY + ('snapshot_sha256', 'grant_id')}
        proof.update({k: s[k] for k in _RESOURCES})
        proof.update(format='de-docker-im-stopped/1', request_id=t['request_id'], started_at=row['started_at'],
                     finished_at=row['finished_at'], worker_state='exited', native_fence=_POLICY,
                     native_fence_sha256=digest(reply[0]), expires=expires)
        proof_bytes = _bytes(proof)
        if external is not None:
            _check(_bytes(external) == proof_bytes, EXECUTOR)
        end = self._now(checked)
        _check(end // _NS < t['expires'], TICKET)
        _check(end // _NS < fence_exp, FENCE)
        return ValidationResult(proof_bytes, reply[0], reply[1], helper_frame_bytes)
