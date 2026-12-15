"""A-02 Cumora boundary: run inside the caller's offline Linux QA namespace.

    with im_web.company() as im:
        # Pair and start the real worker with im.port / im.owner first.
        receipt = im.ask(question, exact_expected_answer)
        observed = im.rows()  # independent read-only PostgreSQL

No test responder is started here. Never archive im.owner or im.member.
"""
from contextlib import closing, contextmanager
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import socket
import subprocess as sp
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
EVIDENCE = REPO / 'qa/evidence/t04-weekly-ui-20261208-122824'
ARCHIVE_SHA256 = '200911e5faa70badd776852abb94fd024986268edf44683d46118a639b8f7c17'
CLEAN_ENV = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8', 'HOME': '/tmp', 'TMPDIR': '/tmp'}
PG = '/usr/lib/postgresql/16/bin'
AS_POSTGRES = ['/usr/bin/setpriv', '--reuid=postgres', '--regid=postgres', '--clear-groups']
ID = re.compile(r'[A-Za-z0-9_-]+')
SQL = """SELECT coalesce(json_agg(json_build_object('id',id,'room',conversation_id,
  'author',author_id,'body',body,'quote',quoted_message_id) ORDER BY conversation_id,sequence), '[]'::json)
FROM messages WHERE company_id='A';"""


def _need(condition, code):
    if not condition:
        raise RuntimeError(code)


def _isolated():
    _need(sys.platform == 'linux' and os.geteuid() == 0 and __debug__, 'A02 requires isolated Linux root')
    rows = (Path('/proc/self/mountinfo').read_text().splitlines())
    tmp = [row.split(' - ', 1) for row in rows if row.split()[4] == '/tmp']
    _need(len(tmp) == 1 and tmp[0][0].split()[3] == '/' and 'shared:' not in tmp[0][0] and
          tmp[0][1].split()[0] == 'tmpfs' and 'noswap' in tmp[0][1].split()[2].split(',') and
          Path('/tmp').stat().st_mode & 0o001,
          'A02 requires a private, searchable noswap tmpfs mounted at /tmp')
    _need([name for _, name in socket.if_nameindex()] == ['lo'], 'A02 requires loopback-only networking')
    for port in (35432, 36379):
        with socket.socket() as probe:
            try:
                probe.bind(('127.0.0.1', port))
            except OSError:
                raise RuntimeError('A02 private fixture ports already in use') from None


def _assets():
    with (EVIDENCE / 'official-ui-dist.tar.gz').open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    info = json.loads((EVIDENCE / 'build.json').read_bytes())
    _need(digest == info['archiveSha256'] == ARCHIVE_SHA256, 'A02 frozen UI hash mismatch')
    return {item['path']: item['sha256'] for item in info['files']}


def _prepare(directory):
    """Adapt the resident launcher only in tmpfs; do not fork the frozen source.

    Keep its locked offline materializer, Postgres/Redis versions, auth and
    loopback configuration. Overlay verifies every shipped UI file and mounts
    the upstream WS. Do not launch its historical human or fixture scripts.
    """
    src = (HERE.parent / 'resident/im-start.sh').read_text(encoding='utf-8').splitlines()

    def replace(prefix, value):
        indexes = [i for i, text in enumerate(src) if text.startswith(prefix)]
        _need(len(indexes) == 1, 'A02 resident launcher drift')
        i, = indexes
        src[i] = value(src[i]) if callable(value) else value

    replace('[[ $(stat', '[[ $(stat -f -c %T "$A02_IM_ROOT") = tmpfs && $(ip -o link | wc -l) = 1 ]]')
    replace('M=/tmp/im;', lambda line: line.replace('M=/tmp/im;', 'M=$A02_IM_ROOT;', 1))
    replace('python3 -IB ', lambda line: 'stage=frozen_cache\n' + line)
    replace('install -m644', lambda line: line + '\n' + '''stage=overlay_assets
install -m644 qa/spikes/weekly-dm/im/human.mjs "$M/test/human.mjs"
python3 -IB qa/spikes/weekly-ui/overlay.py "$M" </dev/null
rm -- "$M/test/"{human.mjs,capture.py,browser-hook.mjs}
stage=postgres''')
    # Do not daemonize Redis or retain its log. The wrapper owns the process.
    replace('cd "$M/home";', lambda line: 'stage=redis\n' + line.replace('--daemonize yes', '--daemonize no')
            .replace('--logfile "$M/home/redis.log" </dev/null', '--logfile "" </dev/null &\nredis_pid=$!'))
    replace('[[ $("$M/lib/usr/bin/redis-cli"', '''for attempt in {1..50}; do
    if [[ $("$M/lib/usr/bin/redis-cli" -h 127.0.0.1 -p 36379 ping) = PONG ]]; then break; fi
    kill -0 "$redis_pid"
    sleep 0.1
done
[[ $("$M/lib/usr/bin/redis-cli" -h 127.0.0.1 -p 36379 ping) = PONG ]]''')
    replace('cd "$M/test";exec ', lambda line: 'stage=im_host\n' + line.replace(';exec ', ';', 1)
            + ' &\nnode_pid=$!\nwait "$node_pid"')
    shutil.copyfile(HERE / 'im_host.ts', directory / 'host.fixture')
    (directory / 'resident.sh').write_text('\n'.join(src) + '\n', encoding='utf-8')


def _api(port, path, token, *, body=None, expected=200):
    with closing(HTTPConnection('127.0.0.1', port, timeout=12)) as conn:
        headers = {'X-Company-Id': 'A'}
        if token is not None:
            headers['Authorization'] = 'Bearer ' + token
        if body is not None:
            headers['Content-Type'] = 'application/json'
        conn.request('POST' if body is not None else 'GET', path,
                     json.dumps(body) if body is not None else None, headers)
        resp = conn.getresponse()
        _need(resp.status == expected, f'A02 native API status {resp.status} (expected {expected})')
        return json.loads(resp.read(1 << 20))


def _startup(process, channel):
    data = bytearray()
    until = time.monotonic() + 105
    while len(data) <= 4096 and time.monotonic() < until:
        readable, _, _ = select.select([channel], [], [], min(0.25, max(0, until - time.monotonic())))
        if readable:
            part = channel.recv(4097 - len(data))
            if not part:
                break
            data.extend(part)
            if data.endswith(b'\n'):
                if re.fullmatch(rb'START_FAILED:[a-z_]+\n', data):
                    raise RuntimeError('A02 ' + data.decode('ascii').strip())
                return json.loads(data)
        elif process.poll() is not None:
            break
    raise RuntimeError('A02 Cumora startup did not produce a ready receipt')


class _Company:
    def __init__(self, directory, ready, assets):
        self._directory = directory
        self._assets = assets
        self._active = True
        self.port, self.owner, self.member = (ready[key] for key in ('port', 'owner', 'member'))
        _need(type(self.port) is int and 0 < self.port < 65536 and
              all(isinstance(s, str) and len(s) >= 32 for s in (self.owner, self.member)) and
              self.owner != self.member, 'A02 invalid synthetic identities')
        for token, actor, role in ((self.owner, 'test-owner', 'owner'), (self.member, 'A-backup', 'member')):
            me = _api(self.port, '/api/auth/me', token)
            _need(me['user']['id'] == actor and [(c['id'], c['role']) for c in me['companies']] == [('A', role)],
                  'A02 synthetic identity mismatch')
        dm = _api(self.port, '/api/conversations/direct', self.member, body={'otherId': 'A-sales'}, expected=201)
        self.room = dm['id']
        _need(ID.fullmatch(self.room) and _api(self.port, f'/api/conversations/{self.room}/messages', self.member) == [],
              'A02 expected a new empty DM')

    def rows(self):
        """Read committed fixture rows directly, in conversation/sequence order."""
        _need(self._active, 'A02 company has closed')
        result = sp.run([*AS_POSTGRES, f'{PG}/psql', '-XAtqw', '-h', str(self._directory / 's'),
                         '-p', '35432', '-d', 't03_test', '-v', 'ON_ERROR_STOP=1'],
                        input=SQL.encode('ascii'), stdout=sp.PIPE, stderr=sp.DEVNULL, check=False, timeout=10,
                        env={**CLEAN_ENV, 'PGOPTIONS': '-c default_transaction_read_only=on -c statement_timeout=5000'})
        _need(result.returncode == 0, 'A02 independent PostgreSQL read failed')
        return json.loads(result.stdout)

    def ask(self, question, answer):
        """Send through Chrome and require the same turn's live cited DSH answer."""
        _need(isinstance(answer, str) and bool(answer.strip()), 'A02 expected answer must be nonempty text')
        return self._browser(question, answer)

    def _send_only(self, question):
        return self._browser(question, None)

    def _browser(self, question, answer):
        _need(self._active, 'A02 company has closed')
        _need(isinstance(question, str) and bool(question) and question == question.strip(),
              'A02 question must be nonempty and have no edge whitespace')
        _need(not any(s in text for text in (question, answer or '') for s in (self.owner, self.member)),
              'A02 credentials cannot be message content')
        with tempfile.TemporaryDirectory(prefix='chrome-', dir=self._directory) as browser_dir:
            try:
                proc = sp.run(['/usr/bin/unshare', '--mount', '--propagation', 'private', '--pid', '--fork',
                               '--kill-child', '/bin/bash', str(HERE / 'im_start.sh'), 'browser', browser_dir],
                              input=json.dumps(dict(port=self.port, room=self.room, member=self.member,
                                                    question=question, answer=answer, assets=self._assets)).encode(),
                              env=CLEAN_ENV, stdout=sp.PIPE, stderr=sp.DEVNULL, timeout=150)
            except sp.TimeoutExpired:
                raise RuntimeError('A02 browser deadline expired') from None
            if proc.returncode:
                diag = proc.stdout.strip()
                if re.fullmatch(rb'UI_FAILED:[a-z_]+:[a-zA-Z]+', diag):
                    raise RuntimeError('IM_' + diag.decode('ascii').upper().replace(':', '_'))
                raise RuntimeError('IM_BROWSER_WORKER_EXIT')
        proof = json.loads(proc.stdout)
        _need(proof['room'] == self.room and proof['authMeId'] == 'A-backup' and proof['memberRole'] == 'member' and
              proof['chromiumSandbox'] is True and proof['quoteJump'] is (answer is not None) and
              ID.fullmatch(proof['origin']) and (proof['reply'] is None if answer is None else ID.fullmatch(proof['reply'])),
              'A02 browser proof shape or identity mismatch')
        wanted = [dict(id=proof['origin'], room=self.room, author='A-backup', body=question, quote=None)]
        if answer is not None:
            wanted.append(dict(id=proof['reply'], room=self.room, author='A-sales', body=answer, quote=proof['origin']))
        ids = {row['id'] for row in wanted}
        _need([row for row in self.rows() if row['id'] in ids] == wanted, 'A02 browser/SQL message mismatch')
        # Whitelist safe evidence fields, never expose raw page/API state.
        return {key: proof[key] for key in ('origin', 'reply', 'room', 'authMeId', 'memberRole',
                                           'quoteJump', 'chromiumSandbox', 'chromeVersion')}


@contextmanager
def company():
    """Scope all service/process state to the caller's private namespace and this block."""
    _isolated()
    assets = _assets()
    with tempfile.TemporaryDirectory(prefix='a02-im-', dir='/tmp') as tmp:
        directory = Path(tmp)
        _prepare(directory)
        parent, child = socket.socketpair()
        proc = fixture = None
        try:
            with parent, child:
                proc = sp.Popen(['/bin/bash', str(HERE / 'im_start.sh'), 'server', str(child.fileno())],
                                cwd=REPO, env={**CLEAN_ENV, 'HOME': tmp, 'TMPDIR': tmp, 'A02_IM_ROOT': tmp,
                                               'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
                                               'GIT_NO_LAZY_FETCH': '1', 'GIT_TERMINAL_PROMPT': '0'},
                                stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                                pass_fds=(child.fileno(),), start_new_session=True)
                child.close()
                ready = _startup(proc, parent)
            fixture = _Company(directory, ready, assets)
            del ready
            yield fixture
        finally:
            if fixture is not None:
                fixture._active = False
                fixture.owner = fixture.member = None
            if proc is not None:
                _stop_server(proc, directory, None if fixture is None else fixture.port)


def _stop_server(proc, directory, port):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=18)
        except sp.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=5)
    # pg_ctl can detach across process groups. A fallback only touches the
    # PostgreSQL data directory created by this exact context.
    pgdata = directory / 'pg'
    pidfile = pgdata / 'postmaster.pid'
    if pidfile.exists():
        sp.run([*AS_POSTGRES, f'{PG}/pg_ctl', '-w', '-t', '8', '-D', str(pgdata), '-m', 'immediate', 'stop'],
               env={**CLEAN_ENV, 'HOME': str(pgdata)}, stdin=sp.DEVNULL,
               stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=10)
    _need(not pidfile.exists(), 'A02 PostgreSQL cleanup failed')
    for listening in (35432, 36379, port):
        if listening is not None:
            with socket.socket() as probe:
                probe.settimeout(2)
                _need(probe.connect_ex(('127.0.0.1', listening)) != 0, 'A02 fixture listener survived cleanup')
