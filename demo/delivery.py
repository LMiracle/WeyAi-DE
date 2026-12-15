"""Demo D1: one approved sales release to a new, private WSL seat.

The trusted admin in this PID 1 calls review -> approve -> install. The base
uses unchanged A02 OpenSSH; only the new weekly add-on is signed by a disposable
local Ed25519 issuer. The employee entry point is pinned by the approved content
hash. check() is the launch gate, not an IM presence or system-service claim.
"""
from contextlib import closing
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
QA = REPO / 'qa/validation'
EMPLOYEE = HERE / 'employee.py'
DATA = REPO / 'qa/fixtures/sales-week'
SLOT = Path('/opt/weyai-de/demo-seat')
CONTROL_DB = Path('/var/lib/weyai-de/demo-approval.sqlite')
WEEK = '2026-11-30'
OWNERS = ('A-backup', 'A-peer')
TABLES = ('sales.csv', 'refunds.csv')
WEEKLY = {
    'weekly_engine.py': 'weekly-addon/weekly_engine.py',
    'weekly_resident.py': 'weekly-addon/weekly_resident.py',
    'core.mjs': 'tools/weekly-sales/core.mjs',
    'aggregate.mjs': 'tools/weekly-sales/aggregate.mjs',
    'dsh.mjs': 'tools/weekly-sales/dsh.mjs',
}
LIMIT = 2 * 1024 * 1024 - 1
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}')
SHA = re.compile(r'[0-9a-f]{64}')
APPROVER, DEPLOYER = 'demo-publisher-A', 'demo-deployer-A'
_SSH_VERBS = ['probe', 'upload-runtime', 'upload-employee', 'apply', 'inspect']
_LOCK = threading.RLock()


class Refused(ValueError):
    """Public reason code only."""


def _need(ok, reason):
    if not ok:
        raise Refused(reason)


def _canon(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def _sha(blob):
    return hashlib.sha256(blob).hexdigest()


def _load(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _base():
    pub = _load('_demo_a02_publish', QA/'a02-web/publish.py')
    return pub, pub.load_product()


def _read(path, limit=LIMIT, code='DEMO_SOURCE'):
    try:
        _need(path == path.resolve(strict=True) and stat.S_ISREG(path.lstat().st_mode), code)
        flags = (os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) |
                 getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0))
        with os.fdopen(os.open(path, flags), 'rb') as read:
            attrs = os.fstat(read.fileno())
            _need(stat.S_ISREG(attrs.st_mode) and 0 < attrs.st_size <= limit, code)
            data = read.read(limit + 1)
            _need(len(data) == attrs.st_size, code)
            return data
    except OSError:
        raise Refused(code) from None


def _employee_bytes():
    blob = _read(EMPLOYEE, 256 * 1024, 'DEMO_EMPLOYEE_SOURCE')
    try:
        compile(blob, 'employee.py', 'exec')
    except (SyntaxError, UnicodeError, ValueError):
        raise Refused('DEMO_EMPLOYEE_SOURCE') from None
    return blob


def _candidate(owner, im, frozen):
    _need(type(owner) is str and owner in OWNERS, 'DEMO_OWNER')
    rooms = getattr(im, 'rooms', None)
    _need(isinstance(rooms, dict) and all(type(rooms.get(actor)) is str and ID.fullmatch(rooms[actor])
                                           for actor in (*OWNERS, 'A-requester')), 'DEMO_ROOM')
    _need(len({rooms[actor] for actor in (*OWNERS, 'A-requester')}) == 3, 'DEMO_ROOM')
    room = rooms[owner]
    target = dict(frozen.T)
    actor = dict(org_id=target['tenant'], employee_id=target['employee'], instance_id=target['instance'])
    grant = dict(actor, revision=1, enabled=True, datasets=['weekly-sales'], week_start=WEEK, utc_offset='+08:00')
    binding = dict(actor, session_id='de-' + _sha(_canon([target['tenant'], target['employee'], room]))[:24])
    employee = _employee_bytes()
    data = {name: _read(DATA/name, 1 << 20) for name in TABLES}
    content = dict(format='weyai-de-demo-sales/1', target=target, template='weekly-sales',
                   owner=owner, room=room, requester_room=rooms['A-requester'],
                   capability='read_weekly_sales', result_scope='aggregate-only',
                   model='scripted-loopback', frozen_base=dict(frozen.PINS), grant=grant,
                   session_binding=binding, employee_sha256=_sha(employee),
                   weekly_sha256={n: _sha(_read(REPO/'de-client'/p)) for n, p in WEEKLY.items()},
                   data_sha256={n: _sha(blob) for n, blob in data.items()})
    return dict(release=_sha(_canon(content)), content=content), employee, data


def review(owner, im):
    """Rebuild a public, non-mutating review from the exact current authorized inputs."""
    return _candidate(owner, im, _base()[1])[0]


def _directory(path):
    try:
        st = path.lstat()
        return (path == path.resolve(strict=True) and stat.S_ISDIR(st.st_mode) and
                st.st_uid == 0 and not st.st_mode & 0o022)
    except OSError:
        return False


def _scope():
    _need(sys.platform == 'linux' and os.getpid() == 1 and os.geteuid() == 0 and
          socket.gethostname() == 'A-test-linux' and [n for _, n in socket.if_nameindex()] == ['lo'],
          'DEMO_PRIVATE_PID1_REQUIRED')
    # Also used after installation, when publish.isolated() must refuse the nonempty base.
    rows = [line.split() for line in Path('/proc/self/mountinfo').read_text().splitlines()]
    for folder in ('/tmp', '/var/lib', '/opt'):
        point = Path(folder)
        matches = [r for r in rows if r[4] == folder and point.stat().st_dev ==
                   os.makedev(*map(int, r[2].split(':')))]
        _need(len(matches) == 1, 'DEMO_PRIVATE_MOUNTS_REQUIRED')
        row = matches[0]
        _need(row[-3] == 'tmpfs' and 'noswap' in row[-1].split(',') and
              not any(v.startswith(('shared:', 'master:')) for v in row[6:row.index('-')]),
              'DEMO_PRIVATE_MOUNTS_REQUIRED')
    _need(all(_directory(p) and p.stat().st_dev == p.parent.stat().st_dev
              for p in (SLOT.parent, CONTROL_DB.parent)), 'DEMO_TARGET_PATH')


def _admit_fresh(pub):
    _scope()
    _need(not os.path.lexists(SLOT) and not any(pub.SEAT.iterdir()), 'DEMO_TARGET_NOT_EMPTY')
    pub.isolated()


def _db(*, create=False):
    if create:
        if not os.path.lexists(CONTROL_DB):
            fd = os.open(CONTROL_DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
    if not os.path.lexists(CONTROL_DB):
        raise Refused('DEMO_NOT_APPROVED')
    st = CONTROL_DB.lstat()
    _need(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o600,
          'DEMO_APPROVAL_STORE')
    return sqlite3.connect(CONTROL_DB.as_uri() + '?mode=rw', uri=True, timeout=4, isolation_level='IMMEDIATE')


def _last(db, release):
    return db.execute('SELECT event, actor, payload FROM events WHERE release=? ORDER BY id DESC LIMIT 1',
                      (release,)).fetchone()


def _event(db, release, event, actor, payload):
    db.execute('INSERT INTO events(release,event,actor,payload) VALUES (?,?,?,?)',
               (release, event, actor, _canon(payload)))


def approve(owner, im, seen):
    """Persist a local publisher's exact-content approval, without installing anything."""
    with _LOCK:
        _scope()
        pub, frozen = _base()
        _admit_fresh(pub)
        current = _candidate(owner, im, frozen)[0]
        release, content = current['release'], current['content']
        _need(type(seen) is str and seen == release, 'DEMO_STALE_REVIEW')
        with closing(_db(create=True)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, release TEXT NOT NULL,'
                       'event TEXT NOT NULL, actor TEXT NOT NULL, payload BLOB NOT NULL)')
            prior = db.execute('SELECT release,event,actor,payload FROM events ORDER BY id DESC LIMIT 1').fetchone()
            _need(prior is None or prior[1] == 'approved', 'DEMO_ALREADY_DISPATCHED')
            if prior != (release, 'approved', APPROVER, _canon(content)):
                _event(db, release, 'staged', 'catalog', content)
                _event(db, release, 'approved', APPROVER, content)
        with closing(_db()) as db:
            _need(_last(db, release) == ('approved', APPROVER, _canon(content)), 'DEMO_APPROVAL_READBACK')
        return current


def _reserve(release, content):
    with closing(_db()) as db, db:
        prior = db.execute('SELECT release,event,actor,payload FROM events ORDER BY id DESC LIMIT 1').fetchone()
        _need(prior == (release, 'approved', APPROVER, _canon(content)), 'DEMO_NOT_APPROVED')
        _event(db, release, 'dispatch_reserved', DEPLOYER, content)


def _put(path, blob):
    with path.open('xb') as file:
        file.write(blob)
        file.flush()
        os.fchmod(file.fileno(), 0o444)
        os.fsync(file.fileno())


def _policy(body, release, base_release, archive_sha):
    # Exact schema of the existing weekly resident and tool configuration.
    return dict(files=body['weekly_sha256'], base_release=base_release, target=body['target'],
                room=body['room'], owner=body['owner'], grant_sha256=_sha(_canon(body['grant'])),
                addon_sha256=archive_sha, review=release)


def _manifest_hashes(slot):
    return {name: _sha(_read(slot/'weekly'/name, 8192, 'DEMO_INSTALLED_FILES'))
            for name in ('manifest.json', 'manifest.sig')}


def _facts(release, body, base_release, base_pub, issued, stage):
    actual = dict(verified=True, employee_sha256=body['employee_sha256'],
                  weekly_sha256=body['weekly_sha256'], data_sha256=body['data_sha256'],
                  weekly_metadata_sha256=_manifest_hashes(stage), config_owner=body['owner'],
                  room=body['room'], target=body['target'], release=release)
    return dict(status='installed_verified', deployment='installed_verified', release=release, owner=body['owner'],
                employee=body['target']['employee'], room=body['room'], requester_room=body['requester_room'],
                approval_digest=release, installed_digest=release, actual_install=actual,
                approver=APPROVER, deployer=DEPLOYER,
                base_release=base_release, base_owner=base_pub['config_owner'], base_ssh_verbs=base_pub['ssh_verbs'],
                apply_count=base_pub['apply_count'], employee_sha256=body['employee_sha256'],
                transport={'base': 'pinned-loopback-openssh', 'addon': 'seat-local'},
                cli_version=base_pub['cli_version'], addon_sha256=issued['addon_sha256'],
                addon_public_key_sha256=issued['root_sha256'],
                employee_approval='sha256-pinned-in-demo-review', im_online=None,
                scope='private WSL PID 1; frozen base via pinned loopback OpenSSH; demo add-on seat-local')


def _verify_tree(slot, release, body, expected):
    files = {'employee.py': body['employee_sha256'], 'deployment/release.json': release,
             'deployment/seat.json': _sha(_canon(_policy(body, release, expected['base_release'],
                                                        expected['addon_sha256']))),
             'deployment/grants.json': _sha(_canon(body['grant'])),
             'deployment/binding.json': _sha(_canon(body['session_binding'])),
             'deployment/receipt.json': _sha(_canon(expected))}
    files.update({f'data/{n}': h for n, h in body['data_sha256'].items()})
    files.update({f'weekly/{n}': h for n, h in body['weekly_sha256'].items()})
    files.update({f'weekly/{n}': h for n, h in expected['actual_install']['weekly_metadata_sha256'].items()})
    dirs = {'data': 0o555, 'deployment': 0o555, 'weekly': 0o755}
    _need(_directory(slot) and stat.S_IMODE(slot.stat().st_mode) == 0o555, 'DEMO_INSTALLED_DIRS')
    _need({p.name for p in slot.iterdir()} == set(dirs) | {'employee.py'}, 'DEMO_INSTALLED_DIRS')
    for name, mode in dirs.items():
        p = slot/name
        _need(_directory(p) and stat.S_IMODE(p.stat().st_mode) == mode and
              {f'{name}/{x.name}' for x in p.iterdir()} == {x for x in files if x.startswith(name+'/')},
              'DEMO_INSTALLED_DIRS')
    for name, want in files.items():
        p = slot/name
        blob = _read(p, LIMIT, 'DEMO_INSTALLED_FILES')
        st = p.lstat()
        _need(st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o444 and _sha(blob) == want,
              'DEMO_INSTALLED_FILES')
    return json.loads(_read(slot/'deployment/receipt.json', 16384, 'DEMO_RECEIPT'))


def check(slot, release):
    """Require the exact installed artifact again before an employee launch/relaunch."""
    with _LOCK:
        _scope()
        _need(slot == SLOT and type(release) is str and SHA.fullmatch(release), 'DEMO_TARGET_PATH')
        with closing(_db()) as db:
            row = _last(db, release)
            approved = db.execute("SELECT actor,payload FROM events WHERE release=? AND event='approved'",
                                  (release,)).fetchone()
        _need(row is not None and row[:2] == ('installed_verified', DEPLOYER) and
              approved is not None and approved[0] == APPROVER and _sha(approved[1]) == release,
              'DEMO_NOT_INSTALLED')
        body, expected = json.loads(approved[1]), json.loads(row[2])
        return _verify_tree(slot, release, body, expected)


def install(owner, im):
    """Execute the one approved deployment; return (installed path, review digest, public facts)."""
    with _LOCK:
        _scope()
        pub, frozen = _base()
        _admit_fresh(pub)
        current, employee, data = _candidate(owner, im, frozen)
        release, body = current['release'], current['content']
        _reserve(release, body)
        # Never retry an ambiguous dispatch. A new install requires a fresh namespace.
        base_release, base_body, base_pub = pub.deploy()
        _need(base_release == base_pub['installed_digest'] == base_pub['approval_digest'] and
              base_pub['ssh_verbs'] == _SSH_VERBS and base_pub['apply_count'] == 1 and
              base_body['target'] == body['target'] and
              all(base_body[k] == v for k, v in body['frozen_base'].items()), 'DEMO_BASE_READBACK')
        worker = _load('_demo_a02_worker', QA/'a02-web/worker.py')
        worker.publish_snapshot(base_release, base_body)  # makes only the verified, fixed DSH image visible
        addon = _load('_demo_weekly_addon', REPO/'de-client/distribution/weekly_addon.py')
        with tempfile.TemporaryDirectory(prefix='.demo-stage-', dir=SLOT.parent) as raw:
            catalog = Path(raw)
            issued_path = catalog/'issued'
            issued = addon.issue(REPO, issued_path, base_release, body['target'])
            _need(issued['files'] == body['weekly_sha256'], 'DEMO_APPROVED_WEEKLY_DRIFT')
            # Transfer the issuer public key independently of ZIP contents inside this trusted namespace.
            root = catalog/'registered.der'
            pubder = _read(issued_path/'root.der', 44)
            _need(_sha(pubder) == issued['root_sha256'], 'DEMO_ADDON_ROOT')
            _put(root, pubder)
            stage = catalog/'seat'
            stage.mkdir(mode=0o700)
            installed = addon.install(issued_path/'weekly.zip', root, stage/'weekly', base_release,
                                      body['target'], candidate_sha256=issued['addon_sha256'])
            _need(installed == {k: issued[k] for k in ('addon_sha256', 'base_release', 'files')},
                  'DEMO_WEEKLY_RECEIPT')
            (stage/'data').mkdir(mode=0o700)
            (stage/'deployment').mkdir(mode=0o700)
            _put(stage/'employee.py', employee)
            for name, value in data.items():
                _put(stage/'data'/name, value)
            expected = _facts(release, body, base_release, base_pub, issued, stage)
            for name, obj in [('seat', _policy(body, release, base_release, issued['addon_sha256'])),
                              ('binding', body['session_binding']), ('grants', body['grant']),
                              ('release', body), ('receipt', expected)]:
                _put(stage/'deployment'/(name+'.json'), _canon(obj))
            for p in (stage/'data', stage/'deployment', stage):
                p.chmod(0o555)
            _verify_tree(stage, release, body, expected)
            addon._publish(stage, SLOT)  # Linux RENAME_NOREPLACE: never replaces even an empty old slot.
        facts = _verify_tree(SLOT, release, body, expected)
        with closing(_db()) as db, db:
            _need(_last(db, release) == ('dispatch_reserved', DEPLOYER, _canon(body)), 'DEMO_DISPATCH_READBACK')
            _event(db, release, 'installed_verified', DEPLOYER, facts)
        _need(check(SLOT, release) == facts, 'DEMO_RECEIPT_READBACK')
        return SLOT, release, facts
