"""Resident pilot's private, same-version Cumora lifecycle (WSL/Linux only)."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import errno
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shlex
import stat
import subprocess as sp
import threading
from tempfile import TemporaryDirectory


_MOUNT = Path('/run/resident')
_GUARD = threading.Lock()  # The existing native fixture temporarily overrides module globals.
_MOUNT_CLI = '/usr/bin/mount'
_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
_DEVICE = re.compile(r'comp-[a-z0-9-]{1,80}')
_TOKEN = re.compile(r'[A-Za-z0-9_-]{32,256}')
_SIZE = 8192


def _need(ok, code):
    if not ok:
        raise RuntimeError('RESIDENT_IM_' + code)


def _private_dir(path):
    s = path.lstat()
    _need(stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o700
          and (s.st_uid, s.st_gid) == (0, 0), 'PRIVATE_DIRECTORY')


def _scope(state):
    _need(state == _MOUNT and os.geteuid() == 0, 'PRIVATE_MOUNT')
    _private_dir(state)
    rows = [line.split(' - ', 1) for line in Path('/proc/self/mountinfo').read_text().splitlines()]
    matches = [(a.split(), b.split()) for a, b in rows if a.split()[4] == str(state)]
    _need(len(matches) == 1, 'PRIVATE_MOUNT')
    mount, fs = matches[0]
    _need(re.fullmatch(r'/var/lib/weyai-resident/[a-f0-9]{16,64}', mount[3])
          and {'rw', 'nosuid', 'nodev', 'noexec'} <= set(mount[5].split(','))
          and not any(x.startswith('shared:') for x in mount[6:])
          and fs[0] == 'ext4', 'PRIVATE_MOUNT')


def _private_fd(fd):
    s = os.fstat(fd)
    _need(stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o600
          and (s.st_uid, s.st_gid) == (0, 0) and s.st_nlink == 1, 'PRIVATE_FILE')


def _load(path, *, optional=False):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        if optional:
            return None
        raise RuntimeError('RESIDENT_IM_STATE_MISSING') from None
    except OSError:
        raise RuntimeError('RESIDENT_IM_PRIVATE_FILE') from None
    with os.fdopen(fd, 'rb') as file:
        _private_fd(file.fileno())
        raw = file.read(_SIZE + 1)
    _need(0 < len(raw) <= _SIZE, 'STATE_SIZE')
    return raw


def _save(path, raw):
    _need(0 < len(raw) <= _SIZE, 'STATE_SIZE')
    private = path.with_name('.new-' + secrets.token_hex(12))
    fd = os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'wb') as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        os.replace(private, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        private.unlink(missing_ok=True)


def _read_json(path, *, optional=False):
    raw = _load(path, optional=optional)
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        raise RuntimeError('RESIDENT_IM_STATE_JSON') from None
    _need(type(value) is dict, 'STATE_JSON')
    return value


def _save_json(path, value):
    _save(path, json.dumps(value, sort_keys=True, separators=(',', ':')).encode('ascii'))


@contextmanager
def _locked(state):
    work = state/'im'
    work.mkdir(mode=0o700, exist_ok=True)
    _private_dir(work)
    try:
        lock = os.open(work/'lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError:
        raise RuntimeError('RESIDENT_IM_PRIVATE_LOCK') from None
    try:
        _private_fd(lock)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            if e.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            raise RuntimeError('RESIDENT_IM_STATE_BUSY') from None
        yield work
    finally:
        os.close(lock)


def _command(*argv):
    try:
        cp = sp.run(argv, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=10)
    except (OSError, sp.TimeoutExpired):
        raise RuntimeError('RESIDENT_IM_PG_MOUNT') from None
    _need(cp.returncode == 0, 'PG_MOUNT')


@contextmanager
def _pg_path(pgdata):
    # The root-only resident parent stays 0700. Only the postgres-owned 0700
    # subdirectory gets a second, traversable mount path in the private tmpfs.
    with TemporaryDirectory(prefix='resident-pg-', dir='/tmp') as tmp:
        root = Path(tmp)
        root.chmod(0o711)
        alias = root/'data'
        alias.mkdir(mode=0o700)
        _command(_MOUNT_CLI, '--bind', str(pgdata), str(alias))
        try:
            _command(_MOUNT_CLI, '-o', 'remount,bind,nosuid,nodev,noexec', str(alias))
            blobs=pgdata.parent/'uploads'
            if not os.path.lexists(blobs):
                blobs.mkdir(mode=0o700);os.chown(blobs,61139,61139)
            info=blobs.lstat()
            _need(stat.S_ISDIR(info.st_mode) and info.st_uid==61139 and stat.S_IMODE(info.st_mode)==0o700,'IM_UPLOAD_SCOPE')
            visible=root/'uploads';visible.mkdir(mode=0o700)
            _command(_MOUNT_CLI,'--bind',str(blobs),str(visible))
            try:
                _command(_MOUNT_CLI,'-o','remount,bind,nosuid,nodev,noexec',str(visible))
                yield alias
            finally:_command('/usr/bin/umount',str(visible))
        finally:
            _command('/usr/bin/umount', str(alias))


def _replace(source, old, new):
    _need(source.count(old) == 1, 'FIXTURE_DRIFT')
    return source.replace(old, new, 1)


def _prepare(saved_prepare, helper, directory, *, pg_alias, service, resume):
    saved_prepare(helper, directory)
    pglink = directory/'pg'
    pglink.symlink_to(pg_alias, target_is_directory=True)
    launcher = directory/'resident.sh'
    source = launcher.read_text(encoding='utf-8')
    a, b = source.index('\nPW='), source.index('\nexport LD_LIBRARY_PATH=')
    _need(a < b and source[a:b].count('initdb') == 1 and source[a:b].count('createdb') == 1,
          'FIXTURE_DRIFT')
    first = '' if resume else r'''
(umask 077; printf '%s\n' "$PW" > "$M/pgpass")
chown postgres:postgres "$M/pgpass"
HOME="$M/pg" "${aspg[@]}" "$pg/initdb" -D "$M/pg" --auth-local=trust --auth-host=scram-sha-256 --pwfile="$M/pgpass" --encoding=UTF8 --no-locale </dev/null
rm -- "$M/pgpass"
'''
    last = '' if resume else r'''
HOME="$M/pg" "${aspg[@]}" "$pg/createdb" -w -h "$M/s" -p 35432 t03_test </dev/null
'''
    pg = r'''
mapfile -t secret < SERVICE_FILE
PW=${secret[0]}
cd "$M"
# Clean stop is required for a deliberate handover. The A02 Python wrapper
# still checks the exact PID file and all three listeners before returning.
stop_resident() {
    trap - EXIT TERM INT ERR
    if [[ -n ${node_pid:-} ]]; then kill "$node_pid" 2>/dev/null || :; wait "$node_pid" 2>/dev/null || :; fi
    if [[ -n ${redis_pid:-} ]]; then kill "$redis_pid" 2>/dev/null || :; wait "$redis_pid" 2>/dev/null || :; fi
    if [[ -f $M/pg/postmaster.pid ]]; then
        HOME="$M/pg" "${aspg[@]}" "$pg/pg_ctl" -w -t 10 -D "$M/pg" -m fast stop </dev/null
    fi
}
trap stop_resident EXIT
'''.replace('SERVICE_FILE', shlex.quote(str(service)))
    start = r'''
HOME="$M/pg" "${aspg[@]}" "$pg/pg_ctl" -w -t 15 -D "$M/pg" -l /dev/null -o "-k '$M/s' -h 127.0.0.1 -p 35432 -c fsync=on -c synchronous_commit=on -c full_page_writes=on -c log_statement=none -c log_min_error_statement=panic" start </dev/null
'''
    source = source[:a] + pg + first + start + last + source[b:]
    source = _replace(source, 'AGENT_RUNTIME_SECRET="$(openssl rand -hex 40)"',
                      'AGENT_RUNTIME_SECRET="${secret[1]}"')
    # A02 defaults to nobody for its app. The worker also runs as nobody;
    # the resident app and its environment need a separate credential UID.
    source = _replace(source, 'chown nobody:nogroup "$M/home"', 'chown 61139:61139 "$M/home"')
    _need(source.count('--reuid=nobody --regid=nogroup --clear-groups') == 2, 'FIXTURE_DRIFT')
    source = source.replace('--reuid=nobody --regid=nogroup --clear-groups',
                            '--reuid=61139 --regid=61139 --clear-groups --no-new-privs')
    source = _replace(source, 'stage=postgres\n', 'ln -s -- '+shlex.quote(str(pg_alias.parent/'uploads'))+' "$M/test/server/uploads"\nstage=postgres\n')
    launcher.write_text(source, encoding='utf-8')
    if resume:
        host = directory/'host.fixture'
        source = host.read_text(encoding='utf-8')
        a, b = source.index('\n  stage = \'group_schema\''), source.index('\n  const app=express()')
        _need(a < b and source[a:b].count('createSession(') == 1, 'FIXTURE_DRIFT')
        # Migrations may check their immutable ledger. No seed or new sessions
        # on restart, including no room construction through direct POST.
        source = source[:a] + "\n  const sessions = {}\n" + source[b:]
        host.write_text(source, encoding='utf-8')


def _identity_record(value, prior, g):
    _need(set(value) == {'version', 'workspace', 'member', 'employee', 'rooms', 'sessions'}
          and (value['version'], value['workspace'], value['member'], value['employee'])
          == (1, prior.WORKSPACE, prior.OWNER, prior.EMPLOYEE), 'WORKSPACE_BINDING')
    rooms, sessions = value['rooms'], value['sessions']
    for obj, fields, pattern in ((rooms, {'dm', 'group', 'other'}, _ID),
                                 (sessions, {g.ADMIN, *g.ACTORS}, _TOKEN)):
        _need(type(obj) is dict and set(obj) == fields and
              all(type(x) is str and pattern.fullmatch(x) for x in obj.values())
              and len(set(obj.values())) == len(fields), 'STATE_BINDING')


@contextmanager
def company(prior, state: Path):
    """Yield the original native company API, with durable v1.2 binding."""
    state = Path(state)
    _scope(state)
    _need(not any(user.pw_uid == 61139 for user in pwd.getpwall()), 'APP_UID_IN_USE')
    g = prior.rt.g_im
    helper = g._a02_helpers()
    with _GUARD, _locked(state) as work:
        helper._isolated()
        pgdata, service, binding = (work/'pg', work/'service.secret', work/'identity.json')
        identity = _read_json(binding, optional=True)
        resume = identity is not None
        if resume:
            _identity_record(identity, prior, g)
            config = _load(service)
            _need(re.fullmatch(rb'[a-f0-9]{64}\n[a-f0-9]{80}\n', config), 'SERVICE_SECRET')
            postgres = pwd.getpwnam('postgres')
            s = pgdata.lstat()
            _need(stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o700
                  and (s.st_uid, s.st_gid) == (postgres.pw_uid, postgres.pw_gid)
                  and (pgdata/'PG_VERSION').read_bytes() == b'16\n', 'PGDATA')
        else:
            # A crash between first seed and sealing is ambiguous. Never reseed
            # an occupied database, and never fall back to a new one on resume.
            _need(set(work.iterdir()) == {work/'lock'}, 'INCOMPLETE_FIRST_BOOT')
            pgdata.mkdir(mode=0o700)
            _save(service, (secrets.token_hex(32) + '\n' + secrets.token_hex(40) + '\n').encode('ascii'))
        _need(not os.path.lexists(pgdata/'postmaster.pid'), 'PG_NOT_STOPPED')
        original_prepare, original_company = g._prepare, g._Company

        class ResidentCompany(original_company):
            def __init__(self, helper, directory, port, tokens):
                if resume:
                    _need(tokens == {}, 'UNEXPECTED_NEW_SESSIONS')
                    tokens.update(identity['sessions'])
                super().__init__(helper, directory, port, tokens)

            def _provision(self):
                if resume:
                    self.dm, self.group, self.other = (identity['rooms'][key] for key in ('dm', 'group', 'other'))
                else:
                    super()._provision()
                    _, other = self._api('A-peer', '/api/conversations/direct', method='POST',
                                         body={'otherId': prior.EMPLOYEE}, expected=201)
                    self.other = self._id(other['id'])
                for actor, role in ((g.ADMIN, 'owner'), *( (a, 'member') for a in g.ACTORS)):
                    _, auth = self._api(actor, '/api/auth/me')
                    _need(auth['user']['id'] == actor and [(c['id'], c['role']) for c in auth['companies']]
                          == [(prior.WORKSPACE, role)], 'MEMBER_BINDING')
                _need(len({self.dm, self.group, self.other}) == 3, 'ROOM_BINDING')
                self._verify_room(self.dm, 'direct', (prior.OWNER, prior.EMPLOYEE))
                self._verify_room(self.other, 'direct', ('A-peer', prior.EMPLOYEE))
                self._verify_room(self.group, 'group', (*g.ACTORS, prior.EMPLOYEE))
                if not resume:
                    record = dict(version=1, workspace=prior.WORKSPACE, member=prior.OWNER, employee=prior.EMPLOYEE,
                                  rooms=dict(dm=self.dm, group=self.group, other=self.other),
                                  sessions=self._tokens)
                    _identity_record(record, prior, g)
                    _save_json(binding, record)
                self._resident_target = dict(tenant=prior.WORKSPACE, employee=prior.EMPLOYEE, host=prior.HOST)
                self._resident_state = state
                self._resident_lock = threading.Lock()

            def _room(self, room):
                if room == getattr(self, 'other', None):
                    _need(self._active, 'COMPANY_CLOSED')
                    return self._id(room)
                return super()._room(room)

        with _pg_path(pgdata) as alias:
            def prepare(helper, directory):
                _prepare(original_prepare, helper, directory, pg_alias=alias, service=service, resume=resume)

            g._prepare, g._Company = prepare, ResidentCompany
            try:
                with prior.native_company() as im:
                    im.resident_uploads=alias.parent/'uploads'
                    yield im
            finally:
                g._prepare, g._Company = original_prepare, original_company
                _need(not os.path.lexists(pgdata/'postmaster.pid'), 'PG_NOT_STOPPED')


def _verify_device(im, rt, target, device, token):
    try:
        with closing(HTTPConnection('127.0.0.1', im.port, timeout=8)) as conn:
            conn.request('GET', '/api/computers/me/agents', headers={
                'Authorization': 'Bearer ' + token, 'X-Company-Id': target['tenant']})
            with conn.getresponse() as res:
                raw = res.read(65537)
                _need(res.status == 200 and len(raw) <= 65536, 'DEVICE_AUTH')
                agents = json.loads(raw)
        _need(type(agents) is list and [a['id'] for a in agents] == [target['employee']], 'DEVICE_ASSIGNMENT')
    except (ValueError, OSError, KeyError, TypeError):
        raise RuntimeError('RESIDENT_IM_DEVICE_AUTH') from None
    snapshot = rt.device_state(im, device)
    _need(snapshot is not None and all(snapshot.get(k) == v for k, v in dict(
        computer=device, employee=target['employee'], workspace=target['tenant'], devices=1).items()),
        'DEVICE_BINDING')
    _need(im._query("""SELECT to_json(name=:'host') FROM computers
                     WHERE id=:'computer' AND company_id='A' AND revoked_at IS NULL;""",
                    computer=device, host=target['host']) is True, 'DEVICE_HOST')


def enroll(im, rt, target, state):
    """Enroll one native device once; thereafter authenticate the exact saved pair."""
    state = Path(state)
    _need(getattr(im, '_active', False) and getattr(im, '_resident_state', None) == state, 'COMPANY_CLOSED')
    exact = im._resident_target
    _need(type(target) is dict and all(target.get(k) == v for k, v in exact.items()), 'DEVICE_TARGET')
    with im._resident_lock:
        path = state/'im/device.json'
        record = _read_json(path, optional=True)
        fresh = record is None
        if fresh:
            _need(im._query("SELECT to_json(count(*)) FROM computers WHERE company_id='A';") == 0,
                  'DEVICE_STATE_MISSING')
            device, token = rt.w.enrolled(im, exact)
            record = dict(version=1, target=exact, device=device, token=token)
        _need(set(record) == {'version', 'target', 'device', 'token'} and record['version'] == 1
              and record['target'] == exact and type(record['device']) is str and _DEVICE.fullmatch(record['device'])
              and type(record['token']) is str and _TOKEN.fullmatch(record['token']), 'DEVICE_STATE')
        device, token = record['device'], record['token']
        _verify_device(im, rt, exact, device, token)
        if fresh:
            _save_json(path, record)
        return device, token
