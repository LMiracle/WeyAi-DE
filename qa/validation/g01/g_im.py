"""G01's pinned Cumora in the caller's private offline Linux QA namespace.

    with company() as im:
        # Use im.port and im.owner only to enroll/assign real test devices.
        origin = im.post('A-backup', im.group, mention('A-finance') + ' 请核对本周退款')
        # Compare member-visible history to the independent read-only SQL view.
        assert im.view('A-peer', im.group) == im.sql(im.group)

No browser or scripted employee is started. Never archive im.owner.
Pair both devices and explicitly assign both employees before verifying the
per-device rosters: pinned Cumora may adopt both on the first free-tier pair.
"""
from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import secrets
import socket
import subprocess as sp
import tempfile

HERE = Path(__file__).resolve().parent
ACTORS = ('A-backup', 'A-peer')
AGENTS = ('A-sales', 'A-finance')  # group-review/materialize.py synthetic roster
ADMIN = 'test-owner'


def _need(ok, message):
    if not ok:
        raise RuntimeError('G01 ' + message)


def _load_people():
    # Load a private sibling module by source path; also works under python -IB.
    spec = importlib.util.spec_from_file_location('_g01_people', HERE.parent / 'a04-owner/people.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_people = _load_people()
_a02_helpers = _people._a02_helpers


def mention(actor):
    """Canonical Cumora text mention for a synthetic group member, not a UI action.

    Cumora c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b:
    src/desktop/ChatPane.tsx:740-755,943-951; src/components/RichInput.tsx:217-223.
    """
    _need(actor in (*ACTORS, *AGENTS), 'unknown group mention ID')
    return '@' + actor


def _host_overlay(source):
    # A04 already overlays ordinary human roles and a private socket receipt.
    # Specialize a private module instance; never alter A04's imported globals.
    people = _load_people()
    people.MEMBERS = ACTORS
    source = people._host_overlay(source)

    def replace(old, new):
        nonlocal source
        _need(source.count(old) == 1, 'A02/A04 host overlay drift')
        source = source.replace(old, new, 1)

    replace("import {writeSync}", "import {readFileSync,writeSync}")
    replace("import {startScheduler}",
            "import {CH_MESSAGE_NEW,sub} from './server/src/redis.js'\nimport {startScheduler}")
    replace('const fd = Number(process.argv[2])',
            "const fd = Number(process.argv[2])\nlet stage = 'im_host'")
    replace("  await seedCompanyWithAgent({companyId:'A', agentId:'A-sales', agentEmail:'sales@test.invalid'})",
            "  stage = 'group_schema'\n"
            "  await pool.query(readFileSync(new URL('./group-clock.sql', import.meta.url), 'utf8'))\n"
            "  stage = 'group_seed'\n"
            f"  for (const id of {json.dumps(AGENTS)}) {{\n"
            "    await seedCompanyWithAgent({companyId:'A', agentId:id, agentEmail:`${id}@test.invalid`})\n"
            "  }")
    replace("displayName:['A-backup', 'A-peer'].includes(id) ? '同名联系人' : id", 'displayName:id')
    replace('  startRealtimeOutboxWorker(); startScheduler()',
            "  stage = 'im_subscriptions'\n"
            '  startRealtimeOutboxWorker(); startScheduler()\n'
            '  // Wait for the native message subscription before the first human post.\n'
            '  await sub.subscribe(CH_MESSAGE_NEW)\n'
            "  stage = 'im_host'")
    replace("writeSync(fd, 'START_FAILED:im_host\\n')", "writeSync(fd, `START_FAILED:${stage}\\n`)")
    return source


def _prepare(helper, directory):
    helper._prepare(directory)
    host = directory / 'host.fixture'
    host.write_text(_host_overlay(host.read_text(encoding='utf-8')), encoding='utf-8')
    launcher = directory / 'resident.sh'
    source = launcher.read_text(encoding='utf-8')
    anchor = '\nstage=postgres\n'
    _need(source.count(anchor) == 1, 'A02 resident overlay drift')
    # Same candidate operations as group-review/isolated.sh, on A02's temp
    # native tree. Its historical worker/data provisioning is not needed here.
    downstream = '''
stage=group_downstream
project=$PWD
(cd "$M/test"; git apply --check "$project/de-im/patches/employee-conditional-send.patch"; git apply "$project/de-im/patches/employee-conditional-send.patch")
cp "$project/de-im/migrations/group-clock.sql" "$M/test/group-clock.sql"
'''
    launcher.write_text(source.replace(anchor, downstream + anchor.lstrip('\n'), 1), encoding='utf-8')


class _Company:
    # Exact A04 loopback HTTP, bounded private read-only PostgreSQL and history
    # pagination; do not use A04's constructor, rooms or business-owner rules.
    _api = _people._Company._api
    _id = _people._Company._id
    _query = _people._Company._query
    _verify_room = _people._Company._verify_room

    def __init__(self, helper, directory, port, tokens):
        _need(port is not None and isinstance(tokens, dict) and set(tokens) == {ADMIN, *ACTORS},
              'invalid native startup receipt')
        _need(all(isinstance(t, str) and len(t) >= 32 for t in tokens.values())
              and len(set(tokens.values())) == len(tokens), 'invalid synthetic sessions')
        self._helper, self._directory, self._active = helper, directory, True
        self.port, self._tokens, self.owner = port, tokens, tokens[ADMIN]

    def _provision(self):
        _need(self._query("""SELECT to_json(to_regclass('de_group_clock') IS NOT NULL AND EXISTS (
          SELECT 1 FROM pg_trigger WHERE tgrelid='messages'::regclass
          AND tgname='de_group_message_clock_after' AND tgenabled IN ('O','A') AND NOT tgisinternal));""")
              is True, 'native group SQL clock not enabled')
        for actor in (ADMIN, *ACTORS):
            _, me = self._api(actor, '/api/auth/me')
            role = 'owner' if actor == ADMIN else 'member'
            _need(me['user']['id'] == actor and [(c['id'], c['role']) for c in me['companies']] == [('A', role)],
                  'synthetic identity or company role mismatch')
        roster = self._query("""SELECT json_object_agg(id,json_build_array(kind,role))
          FROM participants WHERE company_id='A' AND departed_at IS NULL;""")
        _need(roster == {ADMIN: ['human', 'owner'], **{actor: ['human', 'member'] for actor in ACTORS},
                         **{agent: ['agent', 'tester'] for agent in AGENTS}}, 'synthetic participant roster mismatch')
        _, dm = self._api('A-backup', '/api/conversations/direct', method='POST',
                          body={'otherId': 'A-sales'}, expected=201)
        _, group = self._api('A-backup', '/api/conversations', method='POST',
                             body={'title': 'G01 synthetic group', 'members': ['A-peer', *AGENTS]}, expected=201)
        self.dm, self.group = self._id(dm['id']), self._id(group['id'])
        _need(self.dm != self.group, 'fixture rooms are not distinct')
        self._verify_room(self.dm, 'direct', ('A-backup', 'A-sales'))
        self._verify_room(self.group, 'group', (*ACTORS, *AGENTS))
        _need(self.view('A-backup', self.dm) == self.sql(self.dm) == [] and
              self.view('A-backup', self.group) == self.view('A-peer', self.group) == self.sql(self.group) == [],
              'new fixture rooms must be empty')

    def _room(self, room):
        _need(self._active and room in (self.dm, self.group), 'closed company or unknown fixture room')
        return self._id(room)

    def post(self, actor, room, body, quote=None):
        """Submit native text as the ordinary sender; return Cumora's message ID."""
        _need(actor == 'A-backup', 'only A-backup is the fixture sender')
        _need(isinstance(body, str) and bool(body.strip()) and not any(t in body for t in self._tokens.values()),
              'message must be nonempty text without fixture credentials')
        payload = {'body': body, 'clientId': 'g01-' + secrets.token_hex(16)}
        if quote is not None:
            payload['quotedMessageId'] = self._id(quote)
        _, message = self._api(actor, f'/api/conversations/{self._room(room)}/messages',
                               method='POST', body=payload, expected=202)
        return self._id(message['id'])

    def view(self, actor, room):
        """Authenticated ordinary member's native history in ascending sequence."""
        _need(actor in ACTORS, 'views require an ordinary synthetic human')
        return _people._Company.view(self, actor, self._room(room))

    def sql(self, room):
        """Independently read committed room messages in ascending sequence."""
        return _people._Company.sql(self, self._room(room))


@contextmanager
def company():
    """Yield the isolated fixture; stop all owned processes before removing tmpfs state."""
    helper = _a02_helpers()
    helper._isolated()
    helper._assets()
    with tempfile.TemporaryDirectory(prefix='g01-im-', dir='/tmp') as tmp:
        directory = Path(tmp)
        _prepare(helper, directory)
        proc = fixture = tokens = port = None
        parent, child = socket.socketpair()
        try:
            with parent, child:
                proc = sp.Popen(['/bin/bash', str(_people.A02 / 'im_start.sh'), 'server', str(child.fileno())],
                                cwd=helper.REPO,
                                env={**helper.CLEAN_ENV, 'HOME': tmp, 'TMPDIR': tmp, 'A02_IM_ROOT': tmp,
                                     'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
                                     'GIT_NO_LAZY_FETCH': '1', 'GIT_TERMINAL_PROMPT': '0'},
                                stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                                pass_fds=(child.fileno(),), start_new_session=True)
                child.close()
                try:
                    ready = helper._startup(proc, parent)
                except ValueError:
                    raise RuntimeError('G01 invalid native startup JSON') from None
            _need(isinstance(ready, dict), 'invalid native startup receipt')
            if type(ready.get('port')) is int and 0 < ready['port'] < 65536:
                port = ready['port']
            tokens = ready.pop('sessions', None)
            del ready
            fixture = _Company(helper, directory, port, tokens)
            fixture._provision()
            yield fixture
        finally:
            if fixture is not None:
                fixture._active = False
                fixture.owner = None
            if isinstance(tokens, dict):
                tokens.clear()
            if proc is not None:
                helper._stop_server(proc, directory, port)
