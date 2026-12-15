"""Host-internal, one-shot departure cleanup. No production host or transport is supplied.

The host is trusted infrastructure, not request data. Its context must *enforce* seat,
native and Docker daemon/provisioning exclusions (including non-cooperating writers).
Docker volume removal has no compare-and-delete; inspection or a lock assertion alone
cannot implement this contract. See qa/validation/docker-departure-cleanup/README.md.
"""
from contextlib import closing, contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from docker_departure_inspection import pinned_time
from docker_departure_stop import scope as stop_scope
from docker_runtime_docker import CONTEXT, ENGINE, HEX, IDENT, LABEL, VOLUME
from store import Problem, canon, digest, need

AUTH = 'DOCKER_CLEANUP_NOT_AUTHORIZED'
STOP = 'DOCKER_CLEANUP_STOP'
NATIVE_ERROR = 'DOCKER_CLEANUP_NATIVE'
HISTORY = 'DOCKER_CLEANUP_HISTORY'
DRIFT = 'DOCKER_CLEANUP_DRIFT'
FENCE = 'DOCKER_CLEANUP_FENCE'
JOURNAL = 'DOCKER_CLEANUP_JOURNAL'
OCCUPIED = 'DOCKER_CLEANUP_OCCUPIED'
ACK = 'DOCKER_CLEANUP_ACK'
ACTION = 'de-docker-retire/1'
STATUS = 'de-docker-retire-status/1'
NATIVE = ('agent_stopped', 'device_revoked', 'employee_departed', 'history_preserved')
CHECKS = (*NATIVE, 'workspace_removed', 'install_removed')
ROLES = ('state', 'control', 'signed', 'pair', 'boot')
STEPS = ('container', *ROLES)
TARGET = ('tenant', 'workspace', 'employee', 'host', 'instance')
MOUNTS = {k: dict(destination=p, readonly=ro, nocopy=True) for k, p, ro in (
    ('boot', '/boot-data', True), ('signed', '/signed', True),
    ('control', '/control', False), ('state', '/state', False))}
FILES = {'AGENT.md', 'MEMORY.md', 'SOUL.md', 'onboarding-config.json', 'resources.json', 'rules.md'}
COVERAGE = {'seat', 'native-writers', 'docker-provisioning-and-daemon-writers'}
GRANT = {'format', 'snapshot_sha256', 'grant_id', 'public', 'executor_public', 'owner', 'manager',
         'engine_id', 'relay_id', 'relay_started_at', 'sessions_sha256'}
PROOF = {'format', 'snapshot_sha256', 'request_id', 'grant_id', 'engine_id', 'container_id', 'image_id',
         'generation', 'resources_sha256', 'started_at', 'finished_at', 'relay_id', 'relay_started_at',
         'worker_state', 'native_fence', 'native_fence_sha256', 'expires'}
STAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z').fullmatch
ROOT = re.compile(r'(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)+').fullmatch
SHORT = re.compile(r'[0-9a-f]{32}').fullmatch
SIGNATURE = re.compile(r'[0-9a-f]{128}').fullmatch
APP_ID = 0x4445434C  # DECL
SCHEMA = '''CREATE TABLE cleanup_claims(
    seat TEXT PRIMARY KEY NOT NULL, native_slot TEXT UNIQUE NOT NULL,
    request_id TEXT UNIQUE NOT NULL, grant_id TEXT UNIQUE NOT NULL, container_id TEXT UNIQUE NOT NULL,
    snapshot_sha256 TEXT NOT NULL, grant_sha256 TEXT NOT NULL,
    stop_sha256 TEXT NOT NULL, native_sha256 TEXT NOT NULL, initial_sha256 TEXT NOT NULL,
    window_sha256 TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0,
    dispatched INTEGER NOT NULL DEFAULT 0,
    CHECK (verified BETWEEN 0 AND 6 AND dispatched IN (verified, verified+1) AND dispatched <= 6))'''


def packed(value):
    return canon(value).encode('utf-8')


def valid(pattern, value):
    return type(value) is str and bool(pattern(value))


def shape(value, fields):
    return type(value) is dict and value.keys() == fields


def exact(a, b):
    # JSON equality without Python's True == 1 coercion.
    return packed(a) == packed(b)


def require(ok, code):
    need(ok, 403 if code == AUTH else 409, code)


def decode(raw, code, limit=8192):
    require(type(raw) is bytes and 0 < len(raw) <= limit, code)
    try:
        value = json.loads(raw.decode('utf-8'))
        # Reject duplicate members, BOM, non-finite values and noncanonical encodings.
        require(packed(value) == raw, code)
        return value
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise Problem(409 if code != AUTH else 403, code) from None


def stamp(value, code):
    require(valid(STAMP, value), code)
    seconds, _, fraction = value[:-1].partition('.')
    try:
        dt = datetime.fromisoformat(seconds + '+00:00')
    except ValueError:
        raise Problem(409, code) from None
    require(dt.year > 1, code)
    return dt, int(fraction.ljust(9, '0'))


def verify(body, signature, public, code):
    require(valid(SIGNATURE, signature) and valid(HEX, public), code)
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        raise Problem(403, AUTH) from None
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(bytes.fromhex(signature), packed(body))
    except (InvalidSignature, ValueError):
        raise Problem(409 if code != AUTH else 403, code) from None


def trusted_grant(trust):
    require(type(trust) is tuple and len(trust) == 3, AUTH)
    origin, executor, raw = trust
    g = decode(raw, AUTH)
    require(shape(g, GRANT) and g['format'] == 'de-docker-im-grant/1' and
            all(valid(HEX, g[k]) for k in ('snapshot_sha256', 'public', 'executor_public', 'relay_id', 'sessions_sha256')) and
            (g['public'], g['executor_public']) == (origin, executor) and origin != executor and
            valid(SHORT, g['grant_id']) and valid(IDENT, g['owner']) and valid(IDENT, g['manager']) and
            g['owner'] != g['manager'] and valid(ENGINE, g['engine_id']), AUTH)
    stamp(g['relay_started_at'], AUTH)
    return g, digest(raw)


def ticket(raw, fmt, g):
    frame = decode(raw, AUTH)
    require(shape(frame, {'ticket', 'signature'}), AUTH)
    t = frame['ticket']
    require(shape(t, {'format', 'snapshot', 'request_id', 'grant_id', 'expires'}) and
            t['format'] == fmt and t['grant_id'] == g['grant_id'] and
            type(t['expires']) is int and time.time() < t['expires'] <= time.time() + 90, AUTH)
    try:
        _, pin = stop_scope(t['snapshot'], t['request_id'], t['grant_id'])
    except Problem:
        raise Problem(403, AUTH) from None
    dep = t['snapshot']['deployment']
    require(pin == g['snapshot_sha256'] and dep['revision'] < 2**53 and
            dep['employee'] not in (g['owner'], g['manager']), AUTH)
    verify(t, frame['signature'], g['public'], AUTH)
    return t


def reference(t, g):
    return dict(request_id=t['request_id'], grant_id=g['grant_id'], snapshot_sha256=g['snapshot_sha256'])


def stopped(raw, stored, row, t, g):
    require(type(stored) is bytes and raw == stored, STOP)
    f = decode(raw, STOP)
    require(shape(f, {'proof', 'signature'}) and shape(f['proof'], PROOF), STOP)
    p, s = f['proof'], t['snapshot']
    ref = reference(t, g)
    require(p['format'] == 'de-docker-im-stopped/1' and all(p[k] == v for k, v in ref.items()) and
            all(p[k] == s[k] for k in ('container_id', 'image_id', 'generation', 'resources_sha256')) and
            all(p[k] == g[k] for k in ('engine_id', 'relay_id', 'relay_started_at')) and
            p['worker_state'] == 'exited' and p['native_fence'] == 'exclusive-native-writers/1' and
            valid(HEX, p['native_fence_sha256']) and type(p['expires']) is int and
            time.time() < p['expires'] <= t['expires'], STOP)
    start, end = stamp(p['started_at'], STOP), stamp(p['finished_at'], STOP)
    current_ns = int(time.time() * 1_000_000_000)
    require(stamp(p['relay_started_at'], STOP) <= start < end and
            int(end[0].timestamp()) * 1_000_000_000 + end[1] <= current_ns and
            exact(row, dict(ref, state='stopped', container_id=p['container_id'],
                            started_at=p['started_at'], finished_at=p['finished_at'])), STOP)
    verify(p, f['signature'], g['executor_public'], STOP)
    return p


def native(result, ref, stop_pin):
    require(type(result) is tuple and len(result) == 2, NATIVE_ERROR)
    report, leaves = result
    require(exact(report, dict(request_id=ref['request_id'], snapshot_sha256=ref['snapshot_sha256'],
                               state='pending_reconcile', checks={k: k in NATIVE for k in CHECKS})) and
            shape(leaves, set(NATIVE)), NATIVE_ERROR)
    for index, stage in enumerate(NATIVE):
        expected = dict(ref, stage=stage)
        if index == 0:
            expected['stop_frame_sha256'] = stop_pin
        require(type(leaves[stage]) is bytes and leaves[stage] == packed(expected), NATIVE_ERROR)
    return digest(packed({k: digest(v) for k, v in leaves.items()}))


from docker_departure_history_projection import _HISTORY_LIMIT, checked_history_rows


def _baseline_summary(before, ref):
    original = decode(before, HISTORY); fields = ('messages','quoted_messages','history_sha256')
    require(shape(original,set(ref)|{'format',*fields}) and original['format']=='de-docker-native-observation/1' and
            all(original[k]==v for k,v in ref.items()) and valid(HEX,original['history_sha256']) and
            type(original['messages']) is int and type(original['quoted_messages']) is int and
            0 <= original['quoted_messages'] <= original['messages'] < _HISTORY_LIMIT, HISTORY)
    return {k:original[k] for k in fields}


def freeze_history_manifest(resource_leaf, before, sql, *, action_frame, inspection_frame, trust):
    """Check pre-stop inputs and construct an UNSIGNED v2 leaf. No grant, signer or stop.

    Trusted host must obtain `before` directly from the enrolled helper's read-only
    run and `sql` from a separately pinned DB realm, within the same writer window.
    The inspection ticket authenticates scope, not stdout or SQL provenance.
    """
    g, _ = trusted_grant(trust)
    action = ticket(action_frame, ACTION, g)
    inspected = ticket(inspection_frame, 'de-docker-retire-inspect/1', g)
    ref = reference(action, g)
    require(exact(reference(inspected,g),ref) and exact(action['snapshot'],inspected['snapshot']), HISTORY)
    expected = _baseline_summary(before, ref)
    d = action['snapshot']['deployment']
    ctx = {k:d[k] for k in ('workspace','employee','room')}; ctx['owner']=g['owner']
    require(shape(sql,set(ctx)|{'rows'}) and all(sql[k]==v for k,v in ctx.items()) and
            checked_history_rows(sql['rows'])==expected, HISTORY)
    leaf=decode(resource_leaf,FENCE)
    require(shape(leaf, {'format','engine_id','container_id','snapshot_sha256','exclusions_sha256','backing_sha256'}) and
            leaf['format']=='de-docker-cleanup-fence/1' and leaf['engine_id']==g['engine_id'] and
            leaf['container_id']==action['snapshot']['container_id'] and leaf['snapshot_sha256']==ref['snapshot_sha256'] and
            all(valid(HEX,leaf[k]) for k in ('backing_sha256','exclusions_sha256')), FENCE)
    return packed(dict(leaf,format='de-docker-cleanup-fence/2',pre_stop_history_sha256=digest(before)))


def retain_history_once(path, *, identity_pin, action_frame, inspection_frame, trust, collect, window_valid):
    """Persist one verified pre-stop basis outside employee mounts. No public route or actuator.

    The host supplies immutable bytes, a pinned stop journal, exact collector and a real
    continuous-enforcement check (not supplied here). Claim BEFORE invoking the collector.
    """
    import docker_departure_baseline as baseline
    g,grant_pin=trusted_grant(trust);t=ticket(action_frame,ACTION,g)
    it=ticket(inspection_frame,'de-docker-retire-inspect/1',g);ref=reference(t,g)
    require(reference(it,g)==ref and exact(it['snapshot'],t['snapshot']),HISTORY)
    seat,_=stop_scope(t['snapshot'],t['request_id'],t['grant_id'])
    scope=dict(ref,seat=seat,container_id=t['snapshot']['container_id'],grant_sha256=grant_pin,
               action_sha256=digest(action_frame),inspection_sha256=digest(inspection_frame))
    def capture():
        leaf,observation,sql=collect()
        bound=freeze_history_manifest(leaf,observation,sql,action_frame=action_frame,inspection_frame=inspection_frame,trust=trust)
        return observation,bound
    def check():
        return window_valid() is True and time.time()<min(t['expires'],it['expires'])
    return baseline.retain(path,identity_pin,scope,capture=capture,window_valid=check)


def history_match(held, before_pin, t, g, p, lease_id, live_window):
    """Fixed pre-stop member receipt + independently sourced post-native member/SQL reads.

    The enforcing host owns the readers, their authenticated transports and realm;
    passing identical rows with two labels is not evidence of source independence.
    """
    require(callable(getattr(held,'frozen_history',None)) and callable(getattr(held,'read_history',None)), HISTORY)
    before = held.frozen_history(); ref = reference(t, g)
    require(type(before) is bytes and 0 < len(before) <= 8192 and digest(before) == before_pin, HISTORY)
    expected = _baseline_summary(before, ref); d = t['snapshot']['deployment']
    ctx = {**ref, **{k:d[k] for k in ('tenant','workspace','employee','room')}, 'owner':g['owner'],
           'lease_id':lease_id, 'native_fence_sha256':p['native_fence_sha256']}
    for source in ('member','sql'):
        live_window()
        # Readers never receive the expected content hash, counts or retained rows.
        try:
            result = held.read_history(source, dict(ctx))
        except Exception:
            raise Problem(409,HISTORY) from None
        require(shape(result,set(ctx)|{'source','rows'}) and result['source']==source and
                all(result[k]==v for k,v in ctx.items()), HISTORY)
        require(checked_history_rows(result['rows']) == expected, HISTORY)
    live_window()
    return before_pin


def resources(raw, s, p, g):
    require(type(raw) is bytes and len(raw) <= 32768 and digest(raw) == s['resources_sha256'], DRIFT)
    r = decode(raw, DRIFT, 32768)
    d = s['deployment']
    require(shape(r, {'target', 'revision', 'digest', 'format', 'context', 'engine_id', 'worker', 'relay', 'volumes', 'seat'}) and
            r['format'] == 'de-docker-departure-resources/1' and r['context'] == CONTEXT and r['engine_id'] == g['engine_id'] and
            exact(r['target'], {k: d[k] for k in TARGET}) and type(r['revision']) is int and
            r['revision'] == d['revision'] and r['digest'] == d['digest'], DRIFT)
    name = 'weyde-' + digest(packed([g['engine_id'], d['tenant'], d['employee'], d['instance']]))[:32]
    require(exact(r['worker'], dict(id=s['container_id'], name='/'+name, image=s['image_id'], generation=s['generation'],
                                    started_at=p['started_at'], mounts=MOUNTS)) and
            exact(r['relay'], dict(id=g['relay_id'], started_at=g['relay_started_at'])) and s['container_id'] != g['relay_id'], DRIFT)
    seat = r['seat']
    require(shape(seat, {'pair_owner', 'boot', 'release_sha256', 'files'}) and seat['pair_owner'] == g['owner'] and
            exact(seat['boot'], dict(public=g['public'], computer=d['computer'], room=d['room'])) and
            valid(HEX, seat['release_sha256']) and shape(seat['files'], FILES) and
            all(valid(HEX, h) for h in seat['files'].values()) and seat['files']['onboarding-config.json'] == d['digest'], DRIFT)
    volumes = r['volumes']
    require(shape(volumes, set(ROLES)), DRIFT)
    roots, names = set(), set()
    for role, v in volumes.items():
        require(shape(v, {'name', 'driver', 'scope', 'created_at', 'source', 'owner'}) and valid(VOLUME, v['name']) and
                v['driver'] == v['scope'] == 'local' and type(v['source']) is str, DRIFT)
        require(pinned_time(v['created_at']), DRIFT)  # Pin the daemon's original offset spelling.
        suffix = f"/volumes/{v['name']}/_data"
        root = v['source'].removesuffix(suffix)
        require(root != v['source'] and valid(ROOT, root), DRIFT)
        roots.add(root)
        names.add(v['name'].casefold())
        owner = {LABEL+k: d[k] for k in ('tenant', 'employee', 'instance')}
        owner[LABEL+'role'] = role
        full = {LABEL+k: str(val) for k, val in dict(workspace=d['workspace'], host=d['host'], engine_id=g['engine_id'],
                image_id=s['image_id'], relay_id=g['relay_id'], revision=d['revision'], digest=d['digest']).items()}
        require(type(v['owner']) is dict and all(v['owner'].get(k) == val for k, val in owner.items()) and
                all(k in owner or (k in full and val == full[k]) for k, val in v['owner'].items()), DRIFT)
        if role not in ('boot', 'pair'):
            require(v['owner'] == owner | full and v['name'] == name+'-'+role, DRIFT)
    require(len(roots) == 1 and len(names) == len(ROLES), DRIFT)
    return r


def frozen_backing(value):
    require(type(value) is tuple and len(value) == 2 and shape(value[0], set(ROLES)) and
            all(valid(HEX, key) for key in value[0].values()) and type(value[1]) is list and
            value[1] and all(valid(HEX, key) for key in value[1]), DRIFT)
    return dict(value[0]), sorted(value[1])


def fence_record(pair, trust, p, baseline, t, g, action_pin, grant_pin):
    """Verify the same two byte domains used by ValidationAttestor; neither is a substitute for the other."""
    require(type(pair) is tuple and len(pair)==2 and type(trust) is tuple and len(trust)==2, FENCE)
    durable, leaf = pair
    authority, realm = trust   # operator-owned pins, never keys/values from either wire record
    require(valid(HEX, authority) and valid(HEX, realm) and authority not in (g['public'], g['executor_public']), FENCE)
    frame = decode(durable, FENCE)
    require(shape(frame, {'evidence','signature'}) and digest(durable)==p['native_fence_sha256'], FENCE)
    e = frame['evidence']
    require(shape(e, {'format','policy','binding','lease_id','epoch','acquired_at','committed_at','expires','receipt_sha256'}) and
            e['format']=='de-docker-native-fence/1' and e['policy']=='exclusive-native-writers/1' and
            valid(SHORT,e['lease_id']) and valid(SHORT,e['epoch']) and type(e['expires']) is int and e['expires']>=p['expires'], FENCE)
    verify(e,frame['signature'],authority,FENCE)
    s=t['snapshot']; binding={k:s['deployment'][k] for k in TARGET}
    binding.update({k:s[k] for k in ('container_id','image_id','generation','resources_sha256')})
    binding.update({k:g[k] for k in ('engine_id','relay_id','relay_started_at','grant_id','snapshot_sha256','executor_public')})
    binding.update(request_id=t['request_id'],action_sha256=action_pin,grant_sha256=grant_pin,
                   started_at=p['started_at'],fence_scope_sha256=realm)
    require(exact(e['binding'],binding) and stamp(e['acquired_at'],FENCE)<=stamp(e['committed_at'],FENCE)<stamp(p['finished_at'],FENCE), FENCE)
    record=decode(leaf,FENCE); keys=('engine_id','container_id','snapshot_sha256')
    require(shape(record,set(keys)|{'format','exclusions_sha256','backing_sha256','pre_stop_history_sha256'}) and
            record['format']=='de-docker-cleanup-fence/2' and valid(HEX,record['pre_stop_history_sha256']) and digest(leaf)==e['receipt_sha256'] and
            all(record[k]==p[k] for k in keys) and valid(HEX,record['exclusions_sha256']) and
            record['backing_sha256']==digest(packed(baseline)),FENCE)
    return e['lease_id'], record['pre_stop_history_sha256']


def observe(facts, r, p, count, baseline):
    require(shape(facts, {'engine_id', 'worker', 'relay', 'volumes', 'seat', 'process', 'workers', 'relays',
                           'consumers', 'backing', 'protected_backing', 'overlaps'}), DRIFT)
    cid, rid = p['container_id'], p['relay_id']
    require(facts['engine_id'] == p['engine_id'] and exact(facts['relay'], r['relay']) and
            facts['relays'] == [rid] and exact(facts['overlaps'], []), DRIFT)
    process = dict(status='exited', running=False, paused=False, restarting=False, dead=False, restarts=0,
                   restart_policy='no', started_at=p['started_at'], finished_at=p['finished_at'])
    require(exact(facts['worker'], r['worker'] if not count else None) and
            exact(facts['seat'], r['seat'] if not count else None) and
            exact(facts['process'], process if not count else None) and facts['workers'] == ([cid] if not count else []), DRIFT)
    backing, protected = facts['backing'], facts['protected_backing']
    require(all(shape(facts[k], set(ROLES)) for k in ('volumes', 'consumers', 'backing')) and type(protected) is list and
            protected and all(valid(HEX, item) for item in protected) and len(protected) == len(set(protected)), DRIFT)
    removed = set(STEPS[:count])
    present = []
    for role in ROLES:
        v = None if role in removed else r['volumes'][role]
        require(exact(facts['volumes'][role], v) and
                facts['consumers'][role] == ([cid] if not count and role != 'pair' else []), DRIFT)
        key = backing[role]
        if v is None:
            require(key is None, DRIFT)
        else:
            require(valid(HEX, key) and key == baseline[0][role], DRIFT)
            present.append(key)
    require(len(set(present)) == len(present) and not set(present).intersection(protected) and
            sorted(protected) == baseline[1], DRIFT)


def journal_path(path):
    p = Path(path)
    require(p.is_absolute() and p == p.resolve() and not p.is_symlink(), JOURNAL)
    return p


def provision_journal(path):
    """Explicit once per trusted anchor, never on an employee volume; never recreate after loss."""
    path = journal_path(path)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw', uri=True)) as db:
            db.execute('PRAGMA journal_mode=DELETE')
            db.execute('PRAGMA synchronous=EXTRA')
            db.execute('BEGIN IMMEDIATE')
            db.execute(f'PRAGMA application_id={APP_ID}')
            db.execute(SCHEMA)
            db.commit()
        if os.name == 'posix':
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    except (OSError, sqlite3.Error):
        # Leave a failed or incomplete creation in place, never recreate it here.
        raise Problem(409, JOURNAL) from None


@contextmanager
def journal(path, write=False):
    try:
        p = journal_path(path)
        meta = p.stat()
        require(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1, JOURNAL)
        with closing(sqlite3.connect(p.as_uri()+'?mode='+('rw' if write else 'ro'), uri=True,
                                     isolation_level=None, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA synchronous=EXTRA' if write else 'PRAGMA query_only=ON')
            if write:
                db.execute('BEGIN IMMEDIATE')
            require(db.execute('PRAGMA application_id').fetchone()[0] == APP_ID and
                    db.execute('PRAGMA journal_mode').fetchone()[0] == 'delete' and
                    db.execute('PRAGMA quick_check(1)').fetchone()[0] == 'ok' and
                    [tuple(row) for row in db.execute("SELECT type,name,sql FROM sqlite_schema WHERE sql IS NOT NULL")] ==
                    [('table', 'cleanup_claims', SCHEMA)],
                    JOURNAL)
            yield db
            if write:
                db.commit()
    except (OSError, sqlite3.Error, TypeError, RuntimeError):
        raise Problem(409, JOURNAL) from None


def keys(t, g, grant_pin):
    d, s = t['snapshot']['deployment'], t['snapshot']
    # A changed host, generation, request, or grant cannot reset a seat. Also
    # reserve the native seat and exact container across different local locators.
    return dict(seat=digest(packed([d['tenant'], d['employee']])),
                native_slot=digest(packed([d['workspace'], d['employee']])), container_id=s['container_id'],
                grant_sha256=grant_pin, **reference(t, g))


def saved(db, k):
    rows = db.execute('SELECT * FROM cleanup_claims WHERE seat=? OR native_slot=? OR request_id=? OR grant_id=? OR container_id=?',
                      tuple(k[n] for n in ('seat', 'native_slot', 'request_id', 'grant_id', 'container_id'))).fetchall()
    if not rows:
        return None
    require(len(rows) == 1 and all(rows[0][n] == v for n, v in k.items()), OCCUPIED)
    row = rows[0]
    v, d = row['verified'], row['dispatched']
    require(type(v) is int and type(d) is int and 0 <= v <= d <= len(STEPS) and d <= v+1 and
            all(valid(HEX, row[n]) for n in ('native_sha256', 'stop_sha256', 'initial_sha256', 'window_sha256')), JOURNAL)
    return row


def receipt(row):
    if row is None:
        return {'state': 'not_started'}
    v, d = row['verified'], row['dispatched']
    complete = v == len(STEPS)
    # Neither cleanup check alone claims success for partial volume removal.
    return dict(state='complete' if complete else 'unknown', verified=list(STEPS[:v]),
                uncertain=STEPS[v] if d > v else None,
                report=dict(request_id=row['request_id'], snapshot_sha256=row['snapshot_sha256'],
                            state='departed' if complete else 'pending_reconcile',
                            checks={k: k in NATIVE or complete for k in CHECKS}))


def status(path, status_frame, *, trust):
    """Authenticated, historical receipt only. No guard, Docker, native traffic or journal writes."""
    g, gp = trusted_grant(trust)
    q = ticket(status_frame, STATUS, g)
    with journal(path) as db:
        return receipt(saved(db, keys(q, g, gp)))


class CleanupJournalReader:
    """Host-internal status-only peer. Never create a journal, issue grants or execute cleanup.

    The trusted host supplies the protected original path, inode/device and
    independent trust tuple. Path custody must outlast the read; an identity
    recheck alone cannot exclude a concurrent path replacement by an owner.
    """
    docker_departure_protocol = ACTION

    def __init__(self, path, *, identity_pin, trust):
        self._path = journal_path(path)
        require(type(identity_pin) is tuple and len(identity_pin) == 2 and
                all(type(n) is int for n in identity_pin) and
                identity_pin[0] >= 0 and identity_pin[1] > 0, JOURNAL)
        self._identity = identity_pin
        self._trust = trust

    def departure_status(self, query, signature):
        frame = packed(dict(ticket=query, signature=signature))
        try:
            require(identity(self._path) == self._identity, JOURNAL)
            record = status(self._path, frame, trust=self._trust)
            require(identity(self._path) == self._identity, JOURNAL)
        except OSError:
            raise Problem(409, JOURNAL) from None
        require('report' in record, JOURNAL)  # An empty journal proves no successful stage.
        return record['report']


def window(rec, path, scope_pin, t, p, expected_lease, prior=None):
    require(shape(rec, {'scope_sha256', 'engine_id', 'native_fence_sha256', 'expires', 'lease_id',
                        'coverage', 'journal_path'}) and rec['scope_sha256'] == scope_pin and
            rec['engine_id'] == p['engine_id'] and rec['native_fence_sha256'] == p['native_fence_sha256'] and
            rec['lease_id']==expected_lease and rec['journal_path'] == str(path) and
            type(rec['expires']) is int and rec['expires'] >= p['expires'] and
            time.time() < min(p['expires'], t['expires']) and type(rec['coverage']) is list and
            sorted(rec['coverage']) == sorted(COVERAGE), FENCE)
    pin = digest(packed(rec))
    require(prior is None or pin == prior, FENCE)
    return pin


def identity(path):
    meta = path.stat()
    require(meta.st_nlink == 1 and stat.S_ISREG(meta.st_mode) and meta.st_ino != 0, JOURNAL)
    return meta.st_dev, meta.st_ino


def transition(path, k, v, d, field):
    with journal(path, write=True) as db:
        row = saved(db, k)
        require(row is not None and (row['verified'], row['dispatched']) == (v, d), JOURNAL)
        sql = ('UPDATE cleanup_claims SET verified=verified+1 WHERE seat=?' if field == 'verified' else
               'UPDATE cleanup_claims SET dispatched=dispatched+1 WHERE seat=?')
        require(db.execute(sql, (k['seat'],)).rowcount == 1, JOURNAL)


def cleanup_once(path, *, action_frame, status_frame, stop_frame, host):
    """Attempt bounded removal once; for every uncertainty after claim return only its durable prefix.

    No host or transport is automatically constructed, and this module must not be
    exposed via DockerTarget. `hold` is the enforcing authority, not a boolean hook.
    """
    require(callable(getattr(host, 'hold', None)), AUTH)
    path = journal_path(path)
    require(type(action_frame) is bytes and 0 < len(action_frame) <= 8192, AUTH)
    try:
        scope = action_frame  # Authenticate inside the acquired, host-owned scope.
        with host.hold(scope) as held:
            original_grant, stop_raw, stop_row, doc = held.authority()
            g, grant_pin = trusted_grant(original_grant)
            t = ticket(action_frame, ACTION, g)
            q = ticket(status_frame, STATUS, g)
            require(reference(t, g) == reference(q, g), AUTH)
            k = keys(t, g, grant_pin)
            with journal(path) as db:
                prior = saved(db, k)
            if prior is not None:
                return receipt(prior)  # No observation, helper status call, or send on replay.

            p = stopped(stop_frame, stop_raw, stop_row, t, g)
            r = resources(doc, t['snapshot'], p, g)
            baseline = frozen_backing(held.frozen_backing())
            scope_pin = digest(scope)
            lease_id, before_pin = fence_record(held.fence_record(), held.fence_trust(), p, baseline, t, g, scope_pin, grant_pin)
            lease = window(held.check(), path, scope_pin, t, p, lease_id)
            inode = identity(path)

            def live_window():
                require(identity(path) == inode, JOURNAL)
                window(held.check(), path, scope_pin, t, p, lease_id, lease)

            stop_pin = digest(stop_frame)
            native_pin = native(held.native_status(status_frame), reference(t, g), stop_pin)
            history_pin = history_match(held, before_pin, t, g, p, lease_id, live_window)
            native_pin = digest(packed(dict(stages_sha256=native_pin, pre_stop_observation_sha256=history_pin)))
            initial = held.observe()
            observe(initial, r, p, 0, baseline)
            live_window()
            with journal(path, write=True) as db:
                prior = saved(db, k)
                if prior is not None:
                    return receipt(prior)
                record = dict(k, stop_sha256=stop_pin, native_sha256=native_pin,
                              initial_sha256=digest(packed(initial)), window_sha256=lease)
                db.execute('''INSERT INTO cleanup_claims(seat,native_slot,container_id,grant_sha256,request_id,grant_id,
                            snapshot_sha256,stop_sha256,native_sha256,initial_sha256,window_sha256) VALUES
                            (:seat,:native_slot,:container_id,:grant_sha256,:request_id,:grant_id,:snapshot_sha256,
                             :stop_sha256,:native_sha256,:initial_sha256,:window_sha256)''', record)

            try:
                for i, role in enumerate(STEPS):
                    live_window()
                    observe(held.observe(), r, p, i, baseline)
                    transition(path, k, i, i, 'dispatched')
                    live_window()
                    kind = 'container' if role == 'container' else 'volume'
                    target = p['container_id'] if kind == 'container' else r['volumes'][role]['name']
                    # Exactly one resource, full container ID or validated exact Docker volume name.
                    # No forced remove, container -v, prune, image/network/relay or filesystem removal.
                    ack = held.remove((kind, 'rm', '--', target), expires=p['expires'])
                    require(type(ack) is str and ack == target, ACK)
                    live_window()
                    observe(held.observe(), r, p, i+1, baseline)
                    live_window()
                    transition(path, k, i, i+1, 'verified')
            except Exception:
                # No replay, compensation, or guessing effects from a lost result. Keep
                # the intent, including if the dispatched command may not have entered Docker.
                pass
            require(identity(path) == inode, JOURNAL)
            with journal(path) as db:
                row = saved(db, k)
                require(row is not None, JOURNAL)
                return receipt(row)
    except Problem as e:
        code = e.code if e.code in (AUTH, STOP, NATIVE_ERROR, HISTORY, DRIFT, FENCE, JOURNAL, OCCUPIED) else FENCE
        raise Problem(403 if code == AUTH else 409, code) from None
    except Exception:
        # Provider failures/format errors do not disclose paths, credentials or raw subprocess output.
        raise Problem(409, FENCE) from None
