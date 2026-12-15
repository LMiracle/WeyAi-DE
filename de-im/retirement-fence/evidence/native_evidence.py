"""Private, validation-only native observations. No production signer or cleanup adapter."""
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256 as _hash
import json
import re
import time
from typing import NamedTuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

ORIGIN_SQL = 'SELECT de_evidence.read_origin(%s)'
CAPTURE_SQL = 'SELECT de_evidence.capture(%s,%s,%s,%s)'
ORIGIN_ROLE = 'de_evidence_origin'
CAPTURE_ROLE = 'de_evidence_capture'
BLOCKERS = (
    'native_writer_inventory_incomplete',
    'continuous_exclusion_not_proven',
    'privileged_host_daemon_backing_not_observed',
)
_ORIGIN = 'wey-native-db-origin/1'
_SAMPLE = 'wey-native-db-capture/1'
_SCOPE = ('tenant', 'workspace', 'employee', 'computer', 'room', 'host', 'instance')
_PG = set(_SCOPE) | {'manager', 'owner', 'request_id', 'grant_id', 'snapshot_sha256', 'grant_sha256', 'action_sha256',
                     'lease_id', 'epoch', 'realm_sha256', 'role_layout_sha256', 'admission_sha256',
                     'acquired_at', 'committed_at', 'expires'}
_SAMPLE_KEYS = {'format', 'state', 'production_eligible', 'blockers', 'origin_envelope_sha256',
                'capture_role', 'observed_at', 'received_at_ns', 'challenge', 'lease_id', 'epoch', 'scope_sha256'}


class Refused(Exception):
    """Fixed stage codes only; never carry raw database errors or credentials."""


class OriginalInputs(NamedTuple):
    snapshot: bytes
    grant: bytes
    action: bytes


@dataclass(frozen=True, slots=True)
class Pins:
    """Privileged enrollment, not deserialized from the request or a DB reply.

    Bind issuance's lease/epoch only after independent confirmation of the
    one-shot arm. The trusted caller is responsible for retaining these pins.
    """
    workspace: str
    realm_sha256: str
    role_layout_sha256: str
    admission_sha256: str
    controller_public: bytes
    lease_id: str | None = None
    epoch: str | None = None

    def with_identity(self, observed_lease, observed_epoch, /):
        return replace(self, lease_id=observed_lease, epoch=observed_epoch)


def check(ok, code):
    if not ok:
        raise Refused(code)


def sha256(raw):
    return _hash(raw).hexdigest()


def canon(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def obj(raw, code):
    check(type(raw) is bytes and 0 < len(raw) <= 8192, code)
    try:
        result = json.loads(raw.decode('utf-8'))
        # Re-serialization equality rejects duplicate keys, alternate encoding,
        # surrogate code points, trailing data and noncanonical numbers.
        check(type(result) is dict and canon(result) == raw, code)
        return result
    except (ValueError, RecursionError):
        raise Refused(code) from None


def matches(value, regex):
    return type(value) is str and re.fullmatch(regex, value) is not None


def hexstr(value, length):
    return matches(value, '[0-9a-f]{%d}' % length)


def ident(value):
    return matches(value, r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}')


def stamp(value, code):
    check(matches(value, r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z'), code)
    try:
        d = datetime.fromisoformat(value[:-1]).replace(tzinfo=timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)
        return ((d.days * 86400 + d.seconds) * 1_000_000 + d.microseconds) * 1000
    except ValueError:
        raise Refused(code) from None


def signature(value, sig, public, code):
    check(type(public) is bytes and len(public) == 32 and hexstr(sig, 128), code)
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(bytes.fromhex(sig), canon(value))
    except (InvalidSignature, ValueError):
        raise Refused(code) from None


def open_signed(raw, public, code):
    frame = obj(raw, code)
    check(frame.keys() == {'observation', 'signature'} and type(frame['observation']) is dict, code)
    signature(frame['observation'], frame['signature'], public, code)
    return frame['observation']


def _expected(inputs, pins, code):
    s, g, a = (obj(raw, code) for raw in inputs)
    check(s.keys() == {'deployment', 'container_id', 'image_id', 'generation', 'resources_sha256'}, code)
    d = s['deployment']
    check(type(d) is dict and d.keys() == set(_SCOPE) | {'revision', 'digest'} and
          all(ident(d[k]) for k in _SCOPE) and d['workspace'] == pins.workspace and
          type(d['revision']) is int and 0 < d['revision'] < 2**53 and hexstr(d['digest'], 64) and
          hexstr(s['container_id'], 64) and hexstr(s['generation'], 32) and hexstr(s['resources_sha256'], 64) and
          matches(s['image_id'], r'sha256:[0-9a-f]{64}'), code)
    check(g.keys() == {'format', 'snapshot_sha256', 'grant_id', 'public', 'executor_public', 'owner', 'manager',
                      'engine_id', 'relay_id', 'relay_started_at', 'sessions_sha256'} and
          g['format'] == 'de-docker-im-grant/1' and g['snapshot_sha256'] == sha256(inputs.snapshot) and
          hexstr(g['grant_id'], 32) and type(pins.controller_public) is bytes and g['public'] == pins.controller_public.hex() and
          hexstr(g['executor_public'], 64) and g['executor_public'] != g['public'] and
          ident(g['owner']) and ident(g['manager']) and len({g['owner'], g['manager'], d['employee']}) == 3 and
          matches(g['engine_id'], r'[A-Za-z0-9][A-Za-z0-9:_.-]{7,127}') and
          hexstr(g['relay_id'], 64) and g['relay_id'] != s['container_id'] and hexstr(g['sessions_sha256'], 64) and
          matches(g['relay_started_at'], r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z'), code)
    check(a.keys() == {'ticket', 'signature'} and type(a['ticket']) is dict, code)
    t = a['ticket']
    signature(t, a['signature'], pins.controller_public, code)
    now = time.time_ns() // 1_000_000_000
    check(t.keys() == {'format', 'snapshot', 'request_id', 'grant_id', 'expires'} and t['format'] == 'de-docker-retire/1' and
          canon(t['snapshot']) == inputs.snapshot and t['grant_id'] == g['grant_id'] and hexstr(t['request_id'], 32) and
          type(t['expires']) is int and now < t['expires'] <= now + 90, code)
    for h in (pins.realm_sha256, pins.role_layout_sha256, pins.admission_sha256):
        check(hexstr(h, 64), code)
    for value in (pins.lease_id, pins.epoch):
        check(value is None or hexstr(value, 32), code)
    return {**{k: d[k] for k in _SCOPE}, 'manager': g['manager'], 'owner': g['owner'],
            'request_id': t['request_id'], 'grant_id': g['grant_id'],
            'snapshot_sha256': sha256(inputs.snapshot), 'grant_sha256': sha256(inputs.grant),
            'action_sha256': sha256(inputs.action), 'realm_sha256': pins.realm_sha256,
            'role_layout_sha256': pins.role_layout_sha256, 'admission_sha256': pins.admission_sha256,
            'lease_id': pins.lease_id, 'epoch': pins.epoch}, t['expires']


def _compare(row, expected, code, extra):
    check(type(row) is dict and row.keys() == _PG | extra and
          all(row[key] == value for key, value in expected.items()) and
          hexstr(row['lease_id'], 32) and hexstr(row['epoch'], 32) and row['lease_id'] != row['epoch'] and
          type(row['expires']) is int, code)
    check(0 < stamp(row['acquired_at'], code) <= stamp(row['committed_at'], code), code)


class EvidenceReader:
    """In-process sample signer, generated per reader, with no key injection.

    Only instantiate in trusted code. `query(role, fixed_sql, params)` must use
    independently configured non-owner logins, autocommit or a fresh transaction
    as appropriate, bounded timeout, an authenticated/pinned database origin and
    one result. This is NOT the existing ValidationAttestor.read_fence interface.
    """
    def __init__(self, pins: Pins, inputs: OriginalInputs, *, query):
        self._pins, self._inputs, self._query = pins, inputs, query
        self._key = Ed25519PrivateKey.generate()

    @property
    def public_key(self):
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        return self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    def _read(self, role, sql, args, code):
        try:
            return self._query(role, sql, args)
        except Exception:
            raise Refused(code) from None

    def _sample_envelope(self, observation):
        return canon({'observation': observation, 'signature': self._key.sign(canon(observation)).hex()})

    def origin(self):
        code = 'origin'
        expected, ticket_exp = _expected(self._inputs, self._pins, code)
        row = self._read(ORIGIN_ROLE, ORIGIN_SQL, (self._pins.workspace,), code)
        now = time.time_ns()
        _compare(row, expected, code, {'origin_role', 'db_read_at'})
        db_read = stamp(row['db_read_at'], code)
        check(row['origin_role'] == ORIGIN_ROLE and now // 1_000_000_000 < ticket_exp and
              stamp(row['committed_at'], code) <= db_read < row['expires'] * 1_000_000_000, code)
        return self._sample_envelope(dict(row, format=_ORIGIN, scope_sha256=sha256(canon([row['realm_sha256'], row['workspace']]))))

    def capture(self, origin_bytes, challenge):
        code = 'capture'
        check(hexstr(challenge, 64), code)
        origin = open_signed(origin_bytes, self.public_key, code)
        expected, ticket_exp = _expected(self._inputs, self._pins, code)
        check(origin.keys() == _PG | {'origin_role', 'db_read_at', 'format', 'scope_sha256'} and
              origin['format'] == _ORIGIN and origin['origin_role'] == ORIGIN_ROLE and
              all(origin[k] == v for k, v in expected.items()), code)
        started = time.time_ns()
        row = self._read(CAPTURE_ROLE, CAPTURE_SQL, (self._pins.workspace, origin['lease_id'], origin['epoch'], challenge), code)
        completed = time.time_ns()
        _compare(row, expected, code, {'capture_role', 'observed_at', 'challenge_sha256'})
        found = stamp(row['observed_at'], code)
        # Do not order clocks from different hosts. On the DB clock compare to
        # the original read and lease expiry. On this clock bound receipt and
        # ticket expiry. Challenge binding is required independently of timing.
        check(row['capture_role'] == CAPTURE_ROLE and all(row[k] == origin[k] for k in _PG) and
              row['challenge_sha256'] == sha256(challenge.encode('ascii')) and
              stamp(origin['db_read_at'], code) < found < row['expires'] * 1_000_000_000 and
              started <= completed and completed // 1_000_000_000 < ticket_exp, code)
        return self._sample_envelope({'format': _SAMPLE, 'state': 'bounded_observation_only',
            'production_eligible': False, 'blockers': list(BLOCKERS), 'origin_envelope_sha256': sha256(origin_bytes),
            'capture_role': CAPTURE_ROLE, 'observed_at': row['observed_at'], 'received_at_ns': completed, 'challenge': challenge,
            'lease_id': row['lease_id'], 'epoch': row['epoch'], 'scope_sha256': origin['scope_sha256']})


def verify_sample(origin_bytes, sample_bytes, pinned_public, challenge, started_ns, completed_ns):
    """Read-only sample authentication. Still never authorizes an operation."""
    code = 'sample'
    origin = open_signed(origin_bytes, pinned_public, code)
    sample = open_signed(sample_bytes, pinned_public, code)
    check(origin.keys() == _PG | {'origin_role', 'db_read_at', 'format', 'scope_sha256'} and origin['format'] == _ORIGIN and
          origin['origin_role'] == ORIGIN_ROLE and sample.keys() == _SAMPLE_KEYS and sample['format'] == _SAMPLE and
          sample['state'] == 'bounded_observation_only' and sample['production_eligible'] is False and
          sample['blockers'] == list(BLOCKERS) and sample['capture_role'] == CAPTURE_ROLE and
          all(sample[k] == origin[k] for k in ('scope_sha256', 'lease_id', 'epoch')) and
          sample['origin_envelope_sha256'] == sha256(origin_bytes) and
          hexstr(challenge, 64) and sample['challenge'] == challenge and
          type(started_ns) is int and type(completed_ns) is int and type(origin['expires']) is int and
          type(sample['received_at_ns']) is int and started_ns <= sample['received_at_ns'] <= completed_ns and
          stamp(origin['committed_at'], code) <= stamp(origin['db_read_at'], code) <
          stamp(sample['observed_at'], code) < origin['expires'] * 1_000_000_000, code)
    return sample
