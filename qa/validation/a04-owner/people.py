"""A04 synthetic humans on the pinned A02 Cumora, in the same private Linux QA scope.

Use company() in place of im_web.company(), not nested inside it. The only
credential callers need is im.owner for enrolling the test device. Actor
arguments are synthetic IDs; room arguments are native conversation IDs.
"""
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import importlib.util
import json
from pathlib import Path
import secrets
import socket
import subprocess as sp
import tempfile


A02 = Path(__file__).resolve().parent.parent / 'a02-web'
DM_ACTORS = ('A-backup', 'A-requester', 'A-peer')
MEMBERS = (*DM_ACTORS, 'A-viewer')
ADMIN = 'test-owner'
EMPLOYEE = 'A-sales'


def _need(ok, message):
    if not ok:
        raise RuntimeError('A04 ' + message)


def _a02_helpers():
    # Import the exact sibling, including when the entry point runs with -I.
    spec = importlib.util.spec_from_file_location('_a04_im_web', A02 / 'im_web.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _host_overlay(source):
    """Change only the synthetic seed and private ready receipt of A02's host."""
    def replace(old, new):
        nonlocal source
        _need(source.count(old) == 1, 'A02 synthetic host overlay drift')
        source = source.replace(old, new, 1)

    replace("  for (const id of ['test-owner', 'A-backup']) {",
            f'  const ids = {json.dumps((ADMIN, *MEMBERS))}\n  for (const id of ids) {{')
    replace('displayName:id', "displayName:['A-backup', 'A-peer'].includes(id) ? '同名联系人' : id")
    replace('  await pool.query("UPDATE company_members SET role=\'member\' WHERE company_id=\'A\' AND user_id=\'A-backup\'")',
            '''  const ordinary = ids.slice(1)
  await pool.query("UPDATE company_members SET role='member' WHERE company_id='A' AND user_id=ANY($1::text[])", [ordinary])
  await pool.query("UPDATE participants SET role='member' WHERE company_id='A' AND kind='human' AND id=ANY($1::text[])", [ordinary])''')
    replace("  const [{token:owner}, {token:member}] = await Promise.all(\n"
            "    ['test-owner', 'A-backup'].map(id => createSession(id, {})),\n  )",
            '  const sessions = Object.fromEntries(await Promise.all(\n'
            '    ids.map(async id => [id, (await createSession(id, {})).token]),\n  ))')
    replace('JSON.stringify({port:a.port, owner, member})', 'JSON.stringify({port:a.port, sessions})')
    return source


class _Company:
    def __init__(self, helper, directory, ready):
        self._helper, self._directory, self._active = helper, directory, True
        self.port, self._tokens = ready.get('port'), ready.get('sessions')
        _need(type(self.port) is int and 0 < self.port < 65536 and isinstance(self._tokens, dict)
              and set(self._tokens) == {ADMIN, *MEMBERS}, 'invalid startup receipt')
        _need(all(isinstance(t, str) and len(t) >= 32 for t in self._tokens.values())
              and len(set(self._tokens.values())) == len(self._tokens), 'invalid synthetic sessions')
        self.owner = self._tokens[ADMIN]
        for actor in (ADMIN, *MEMBERS):
            _, me = self._api(actor, '/api/auth/me')
            role = 'owner' if actor == ADMIN else 'member'
            _need(me['user']['id'] == actor and [(c['id'], c['role']) for c in me['companies']] == [('A', role)],
                  'synthetic identity or role mismatch')
        self.rooms = {}
        for actor in DM_ACTORS:
            _, room = self._api(actor, '/api/conversations/direct', method='POST',
                                body={'otherId': EMPLOYEE}, expected=201)
            self.rooms[actor] = room['id']
            self._verify_room(room['id'], 'direct', (actor, EMPLOYEE))
            _need(self.view(actor, room['id']) == [], 'new DM is not empty')
        _, group = self._api(ADMIN, '/api/conversations', method='POST',
                             body={'title': 'A04 synthetic group', 'members': [*MEMBERS, EMPLOYEE]}, expected=201)
        self.group = group['id']
        _need(len({self.group, *self.rooms.values()}) == 4, 'fixture rooms are not distinct')
        self._verify_room(self.group, 'group', (ADMIN, *MEMBERS, EMPLOYEE))
        _need(self.view('A-viewer', self.group) == [], 'new group is not empty')
        self.names()

    def _api(self, actor, path, *, method='GET', body=None, expected=200):
        _need(self._active, 'company has closed')
        _need(actor in self._tokens, 'unknown synthetic actor')
        headers = {'X-Company-Id': 'A', 'Authorization': 'Bearer ' + self._tokens[actor]}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        with closing(HTTPConnection('127.0.0.1', self.port, timeout=12)) as conn:
            conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            response = conn.getresponse()
            if expected is None:  # Visibility probe: preserve native status, discard body.
                return response.status, None
            _need(response.status == expected, f'native API {method} status {response.status} (expected {expected})')
            raw = response.read((8 << 20) + 1)
            _need(len(raw) <= 8 << 20, 'oversize native API response')
            try:
                return response.status, json.loads(raw)
            except ValueError:
                raise RuntimeError('A04 invalid native API JSON') from None

    def _id(self, value):
        _need(isinstance(value, str) and len(value) <= 128 and self._helper.ID.fullmatch(value)
              and value not in self._tokens.values(), 'invalid fixture identifier')
        return value

    def _query(self, query, **variables):
        _need(self._active, 'company has closed')
        h = self._helper
        result = sp.run([*h.AS_POSTGRES, f'{h.PG}/psql', '-XAtqw', '-h', str(self._directory / 's'),
                         '-p', '35432', '-d', 't03_test', '-v', 'ON_ERROR_STOP=1',
                         *(f'--set={key}={self._id(value)}' for key, value in variables.items())],
                        input=query.encode('ascii'), stdout=sp.PIPE, stderr=sp.DEVNULL, check=False, timeout=10,
                        env={**h.CLEAN_ENV, 'PGOPTIONS': '-c default_transaction_read_only=on -c statement_timeout=5000'})
        _need(result.returncode == 0, 'independent PostgreSQL read failed')
        try:
            return json.loads(result.stdout)
        except ValueError:
            raise RuntimeError('A04 invalid PostgreSQL JSON') from None

    def _verify_room(self, room, kind, members):
        found = self._query("""SELECT json_build_object('kind', c.kind, 'members', ARRAY(
          SELECT cm.participant_id FROM conversation_members cm
          WHERE cm.company_id=c.company_id AND cm.conversation_id=c.id ORDER BY cm.participant_id))
          FROM conversations c WHERE c.company_id='A' AND c.id=:'room';""", room=room)
        _need(found == dict(kind=kind, members=sorted(members)), 'native room membership mismatch')

    def post(self, actor, room, body, quote=None):
        """Post native text as a synthetic human, optionally with a native quote."""
        _need(isinstance(body, str) and not any(t in body for t in self._tokens.values()),
              'message must be text without fixture credentials')
        payload = {'body': body, 'clientId': 'a04-' + secrets.token_hex(16)}
        if quote is not None:
            payload['quotedMessageId'] = self._id(quote)
        _, message = self._api(actor, f'/api/conversations/{self._id(room)}/messages',
                               method='POST', body=payload, expected=202)
        return self._id(message['id'])

    def view(self, actor, room):
        """Read native human history in ascending sequence order."""
        path = f'/api/conversations/{self._id(room)}/messages?limit=100'
        before, pages = None, []
        while True:
            _, rows = self._api(actor, path if before is None else f'{path}&before={before}')
            _need(isinstance(rows, list) and len(rows) <= 100, 'invalid native history page')
            pages.append([dict(id=m['id'], room=m['conversationId'], author=m['authorId'],
                               body=m['body'], quote=m['quotedMessageId']) for m in rows])
            if len(rows) < 100:
                return [row for page in reversed(pages) for row in page]
            seq = rows[0]['sequence']
            _need(type(seq) is int and seq > 0 and (before is None or seq < before), 'invalid native history cursor')
            before = seq

    def sql(self, room):
        """Read committed room messages independently of the HTTP API."""
        return self._query("""SELECT coalesce(json_agg(json_build_object(
          'id',id,'room',conversation_id,'author',author_id,'body',body,'quote',quoted_message_id)
          ORDER BY sequence), '[]'::json)
          FROM messages WHERE company_id='A' AND conversation_id=:'room';""", room=room)

    def remove_owner(self):
        """Remove the business owner A-backup, not technical owner test-owner."""
        status, receipt = self._api(ADMIN, '/api/companies/A/members/A-backup', method='DELETE')
        _need(receipt.get('ok') is True, 'workspace removal was not acknowledged')
        departed = self._query("""SELECT to_json(p.departed_at IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM company_members cm WHERE cm.company_id=p.company_id AND cm.user_id=p.id))
          FROM participants p WHERE p.company_id='A' AND p.id='A-backup' AND p.kind='human';""")
        _need(departed is True, 'workspace removal was not committed')
        return status

    def blocked(self, actor, room):
        """Return the native history HTTP status without exposing the response body."""
        status, _ = self._api(actor, f'/api/conversations/{self._id(room)}/messages', expected=None)
        return status

    def names(self):
        """Return the two display names read from live participant rows."""
        names = self._query("""SELECT json_object_agg(id,name) FROM participants
          WHERE company_id='A' AND kind='human' AND id IN ('A-backup','A-peer');""")
        _need(isinstance(names, dict) and set(names) == {'A-backup', 'A-peer'}
              and isinstance(names['A-backup'], str) and names['A-backup']
              and names['A-backup'] == names['A-peer'], 'namesake mismatch in live store')
        return names


@contextmanager
def company():
    """Start native Cumora on loopback; dispose of all fixture state on exit."""
    h = _a02_helpers()
    h._isolated()
    h._assets()
    with tempfile.TemporaryDirectory(prefix='a04-im-', dir='/tmp') as tmp:
        directory = Path(tmp)
        h._prepare(directory)
        host = directory / 'host.fixture'
        host.write_text(_host_overlay(host.read_text(encoding='utf-8')), encoding='utf-8')
        proc = fixture = port = None
        parent, child = socket.socketpair()
        try:
            with parent, child:
                proc = sp.Popen(['/bin/bash', str(A02 / 'im_start.sh'), 'server', str(child.fileno())],
                                cwd=h.REPO, env={**h.CLEAN_ENV, 'HOME': tmp, 'TMPDIR': tmp, 'A02_IM_ROOT': tmp,
                                                 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
                                                 'GIT_NO_LAZY_FETCH': '1', 'GIT_TERMINAL_PROMPT': '0'},
                                stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                                pass_fds=(child.fileno(),), start_new_session=True)
                child.close()
                try:
                    ready = h._startup(proc, parent)
                except ValueError:
                    raise RuntimeError('A04 invalid startup JSON') from None
            _need(isinstance(ready, dict), 'invalid startup receipt')
            if type(ready.get('port')) is int and 0 < ready['port'] < 65536:
                port = ready['port']
            fixture = _Company(h, directory, ready)
            del ready
            yield fixture
        finally:
            if fixture is not None:
                fixture._active = False
                fixture.owner = None
                fixture._tokens.clear()
            if proc is not None:
                h._stop_server(proc, directory, port)
