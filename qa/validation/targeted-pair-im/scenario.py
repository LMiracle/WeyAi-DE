"""Native route + independent PostgreSQL readback inside the A02/G01 fixture."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import importlib.util
import json
from pathlib import Path
import re
import socket
import subprocess as sp
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TARGET, CONTROL = 'A-sales', 'A-finance'  # the two G01 employees
PATH = '/api/de/employees/'
OWNER, MEMBER, PEER = 'test-owner', 'A-backup', 'A-peer'
BODY = dict(request_id='req-first', host='A-test-linux', instance='inst-targeted-01', owner=MEMBER)
KEYS = {'companyId', 'employeeId', 'ownerId', 'computerId', 'instance', 'request_id', 'deviceToken'}
STAGE = 'admission'


def need(ok, code):
    if not ok:
        raise RuntimeError(code)


def check(name, ok, value=''):
    print(f'@{"check" if ok else "fail"} {name}' + (f' {value}' if value else ''), flush=True)
    need(ok, name)


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def overlay(source, candidate):
    def replace(old, new):
        nonlocal source
        need(source.count(old) == 1, 'host_overlay_drift')
        source = source.replace(old, new, 1)
    if candidate:
        replace("  stage = 'group_seed'", "  stage = 'pair_schema'\n"
                "  await seedCompanyWithAgent({companyId:'A',agentId:'A-pre-migration'})\n"
                "  await pool.query(readFileSync(new URL('./employee-targeted-pair.sql', import.meta.url), 'utf8'))\n"
                "  stage = 'group_seed'")
    replace('  const sessions = Object.fromEntries(await Promise.all(', """  stage = 'pair_seed'
  // The first two G01 employees start unset; A-revoked/foreign/departed are controls.
  await seedCompanyWithAgent({companyId:'A',agentId:'A-revoked'})
  await seedCompanyWithAgent({companyId:'A',agentId:'A-prior'})
  await seedCompanyWithAgent({companyId:'A',agentId:'A-drop'})
  await seedCompanyWithAgent({companyId:'B',agentId:'B-foreign'})
  await seedCompanyWithAgent({companyId:'A',agentId:'A-departed'})
  await seedCompanyWithAgent({companyId:'A',agentId:'A-profile'})
  await pool.query("UPDATE participants SET provider_profile='fixture' WHERE id='A-profile' AND company_id='A'")
  await pool.query("UPDATE participants SET departed_at=now() WHERE id='A-departed' AND company_id='A'")
  await seedUserMembership('A-platform', 'A')
  await seedUserMembership('B-owner', 'B')
  await seedUserMembership('A-admin', 'A')
  await pool.query("UPDATE company_members SET role='admin' WHERE company_id='A' AND user_id='A-admin'")
  await pool.query("UPDATE participants SET role='admin' WHERE company_id='A' AND id='A-admin'")
  await seedUserMembership('A-departed-member', 'A')
  await pool.query("UPDATE participants SET departed_at=now() WHERE company_id='A' AND id='A-departed-member'")
  await seedUserMembership('A-suspended', 'A')
  await pool.query("UPDATE users SET suspended_at=now() WHERE id='A-suspended'")
  await pool.query("UPDATE users SET is_admin=true WHERE id='A-platform'")
  await seedUserMembership('test-owner', 'B')
  // Use deterministic non-redeemable fixture digests, never issue a device or
  // workspace credential just to check that enrollment does not rotate them.
  await pool.query(`INSERT INTO computers(id,company_id,name,kind,owner_user_id,revoked_at,credential_hash,pair_token) VALUES
    ('fixture-host','A','A-test-linux','local','test-owner',NULL,'invalid-test-digest',NULL),
    ('fixture-revoked','A','old-seat','local','test-owner',NOW(),NULL,NULL)`)
  await pool.query("UPDATE participants SET computer_id='fixture-revoked',engine='claude' WHERE id='A-revoked' AND company_id='A'")
  await pool.query("UPDATE participants SET computer_id='fixture-host' WHERE id='A-prior' AND company_id='A'")
  await pool.query("UPDATE participants SET computer_id=NULL WHERE id='A-prior' AND company_id='A'")
  // A02 suppresses starters via stamps. Clear them to prove the route itself
  // never seeds, even with a free tenant that has not set the starter stamps.
  await pool.query(`UPDATE companies SET starter_seeded_at=NULL,starter_dms_seeded_at=NULL,
    all_hands_seeded_at=NULL WHERE id='A'`)
  const sessions = Object.fromEntries(await Promise.all(""")
    replace("    ids.map(async id => [id, (await createSession(id, {})).token]),",
            "    [...ids,'A-platform','B-owner','A-admin'].map(async id => [id, (await createSession(id, {})).token]),")
    return source


def setup(g01, helper, work, mode):
    g01._prepare(helper, work)
    host = work / 'host.fixture'
    host.write_text(overlay(host.read_text(encoding='utf-8'), mode != 'baseline'), encoding='utf-8')
    launcher = work / 'resident.sh'
    source = launcher.read_text(encoding='utf-8')
    if mode != 'baseline':
        anchor = '\nstage=postgres\n'
        need(source.count(anchor) == 1, 'resident_overlay_drift')
        source = source.replace(anchor, '''
stage=pair_patch
(cd "$M/test"; git apply --whitespace=error --check "$project/de-im/patches/employee-targeted-pair.patch"; git apply "$project/de-im/patches/employee-targeted-pair.patch")
cp "$project/de-im/migrations/employee-targeted-pair.sql" "$M/test/employee-targeted-pair.sql"
stage=postgres
''', 1)
    if mode == 'enabled':
        source = source.replace('stage=im_host\n', 'stage=im_host\nexport DE_EMPLOYEE_TARGETED_PAIR=1\n', 1)
    launcher.write_text(source, encoding='utf-8')


def call(port, path, *, token=None, company='A', payload=None, raw=None, ctype='application/json', method='POST', drop=False):
    with closing(HTTPConnection('127.0.0.1', port, timeout=15)) as conn:
        conn.putrequest(method, path)
        if token is not None:
            conn.putheader('Authorization', 'Bearer ' + token)
        for c in (() if company is None else company if isinstance(company, tuple) else (company,)):
            conn.putheader('X-Company-Id', c)
        if method == 'POST':
            body = json.dumps(payload, separators=(',', ':')).encode() if raw is None else raw
            conn.putheader('Content-Type', ctype)
            conn.putheader('Content-Length', str(len(body)))
        else:
            body = None
        conn.endheaders(body)
        if drop:
            # Observe only response headers, then discard the socket without
            # reading or retaining the JSON acknowledgment/device token.
            return conn.getresponse().status
        response = conn.getresponse()
        data = response.read(1 << 20)
        return response.status, json.loads(data) if response.getheader('Content-Type', '').startswith('application/json') else None, response.getheader('Cache-Control')


SNAPSHOT = """SELECT jsonb_build_object(
 'target', (SELECT to_jsonb(p) FROM participants p WHERE (company_id,id)=('A','A-sales')),
 'control', (SELECT to_jsonb(p) FROM participants p WHERE (company_id,id)=('A','A-finance')),
 'untouched', (SELECT jsonb_object_agg(company_id||':'||id,to_jsonb(p)) FROM participants p WHERE (company_id,id) NOT IN (('A','A-sales'),('A','A-finance'))),
 'computers', (SELECT jsonb_object_agg(id,to_jsonb(c)-'credential_hash'-'pair_token') FROM computers c),
 'existing_device_unchanged', (SELECT credential_hash='invalid-test-digest' AND pair_token IS NULL FROM computers WHERE id='fixture-host'),
 'companies', (SELECT jsonb_object_agg(id,to_jsonb(c)-'pair_token') FROM companies c),
 'rooms', (SELECT count(*) FROM conversations),
 'pair_tokens_unchanged', (SELECT bool_and(pair_token IS NULL) FROM companies));
"""


def scenario(im, mode):
    def pair(employee=TARGET, actor=OWNER, data=BODY, **opts):
        token = opts.pop('token') if actor == 'device' else im._tokens[actor] if actor is not None else None
        return call(im.port, f'{PATH}{employee}/pair', token=token, payload=data, **opts)

    def expect(label, status, *args, **opts):
        code, data, cache = pair(*args, **opts)
        check(label, code == status and (status == 404 or cache == 'no-store'), str(code))
        if status != 201:
            need(not isinstance(data, dict) or not (KEYS - {'instance', 'request_id'}) & data.keys(), 'secret_in_denial')
        return data

    before = im._query(SNAPSHOT)
    check('two_g01_agents_initially_unassigned', all(before[k]['computer_id'] is None for k in ('target', 'control')))
    if mode != 'enabled':
        expect('route_absent_without_opt_in', 404)
        check('disabled_state_unchanged', before == im._query(SNAPSHOT))
        return

    for label, kwargs, status in (
        ('no_session', {'actor': None}, 401),
        ('member_cannot_pair', {'actor': MEMBER}, 403),
        ('platform_even_with_workspace_owner_role', {'actor': 'A-platform'}, 403),
        ('wrong_workspace', {'actor': 'B-owner'}, 403),
        ('explicit_workspace_required', {'company': None}, 400),
        ('duplicate_workspace_header', {'company': ('A', 'B')}, 400),
        ('no_fallback_to_other_workspace', {'company': 'B', 'data': dict(BODY, owner='B-owner')}, 404),
        ('foreign_target', {'employee': 'B-foreign'}, 404),
        ('human_not_employee', {'employee': MEMBER}, 404),
        ('departed_employee', {'employee': 'A-departed'}, 404),
        ('wrong_owner_foreign', {'data': dict(BODY, owner='B-owner')}, 403),
        ('wrong_owner_agent', {'data': dict(BODY, owner=CONTROL)}, 403),
        ('departed_owner', {'data': dict(BODY, owner='A-departed-member')}, 403),
        ('suspended_owner', {'data': dict(BODY, owner='A-suspended')}, 403),
        ('revoked_placement', {'employee': 'A-revoked'}, 409),
        ('past_placement_even_after_unassignment', {'employee': 'A-prior'}, 409),
        ('unknown_pre_migration_placement', {'employee': 'A-pre-migration'}, 409),
        ('existing_provider_profile', {'employee': 'A-profile'}, 409),
        ('extra_body_property', {'data': dict(BODY, companyId='B')}, 400),
        ('wrong_type', {'data': dict(BODY, instance=7)}, 400),
        ('missing_field', {'data': {'request_id': 'missing'}}, 400),
        ('literal_whitespace_rejected', {'data': dict(BODY, instance='inst-last\n')}, 400),
        ('wrong_content_type', {'ctype': 'text/plain'}, 400),
        ('malformed_json', {'raw': b'{"request_id":'}, 400),
        ('duplicate_json_key', {'raw': b'{"request_id":"a","host":"A-test-linux","instance":"i","owner":"A-peer","o\\u0077ner":"A-backup"}'}, 400),
    ):
        expect(label, status, **kwargs)
    check('denials_change_nothing', before == im._query(SNAPSHOT)
          and im._query('SELECT to_json(count(*)) FROM de_employee_targeted_pair;') == 0)

    # Hold the actual employee row in another PostgreSQL transaction. HTTP
    # attempts must fail closed on the lock; do not rely on thread timing.
    lock_sql = "BEGIN; SELECT 'held' FROM participants WHERE company_id='A' AND id='A-sales' FOR UPDATE;"
    args = [*im._helper.AS_POSTGRES, f'{im._helper.PG}/psql', '-XAtqw', '-h', str(im._directory / 's'),
            '-p', '35432', '-d', 't03_test', '-v', 'ON_ERROR_STOP=1']
    with sp.Popen(args, env=im._helper.CLEAN_ENV, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL, text=True) as lock:
        try:
            lock.stdin.write(lock_sql + '\n'); lock.stdin.flush()
            need(lock.stdout.readline().strip() == 'held', 'employee_lock_fixture')
            expect('postgres_employee_lock_contends', 409)
            check('lock_refusal_leaves_no_reservation', im._query('SELECT to_json(count(*)) FROM de_employee_targeted_pair;') == 0)
        finally:
            lock.stdin.write('ROLLBACK;\n'); lock.stdin.close(); lock.wait(timeout=5)

    # Competing requests for the same employee but distinct instance/request.
    gate = threading.Barrier(2)
    options = [BODY, dict(BODY, request_id='req-other', instance='inst-targeted-02')]
    def contend(payload):
        gate.wait(timeout=5)
        return pair(actor='A-admin', data=payload)
    with ThreadPoolExecutor(max_workers=2) as threads:
        results = list(threads.map(contend, options))
    check('competing_seat_requests', sorted(v[0] for v in results) == [201, 409] and all(v[2] == 'no-store' for v in results), ','.join(str(s) for s in sorted(v[0] for v in results)))
    index = next(i for i, value in enumerate(results) if value[0] == 201)
    result, sent = results[index][1], options[index]
    check('exact_receipt', set(result) == KEYS and (result['companyId'], result['employeeId'], result['ownerId'], result['instance'], result['request_id'])
          == ('A', TARGET, MEMBER, sent['instance'], sent['request_id']) and re.fullmatch(r'comp-[a-f0-9-]+', result['computerId']) is not None
          and re.fullmatch(r'[A-Za-z0-9_-]{43}', result['deviceToken']) is not None)
    device = result['deviceToken']
    expect('same_request_never_replayed', 409, data=sent)
    expect('alternate_owner_after_commit', 409, data=dict(sent, owner=PEER))
    expect('used_request_on_other_employee', 409, employee=CONTROL, data=dict(sent, instance='inst-different'))
    expect('used_instance_on_other_employee', 409, employee=CONTROL, data=dict(sent, request_id='req-different'))
    expect('different_request_same_employee', 409, data=dict(sent, request_id='req-different', instance='inst-different'))
    check('device_is_not_a_human_session', call(im.port, f'{PATH}{CONTROL}/pair', token=device, payload=BODY)[0] == 401)
    after = im._query(SNAPSHOT)
    new = set(after['computers']) - set(before['computers'])
    check('only_new_device_existing_hostname_untouched', new == {result['computerId']} and
          {k: v for k, v in after['computers'].items() if k not in new} == before['computers'] and
          before['existing_device_unchanged'] is after['existing_device_unchanged'] is True)
    check('non_targets_and_no_onboarding_writes', all(after[k] == before[k] for k in ('control', 'untouched', 'companies', 'rooms', 'pair_tokens_unchanged')))
    item = after['computers'][result['computerId']]
    check('native_assignment_sql', (item['kind'], item['owner_user_id'], item['company_id'], item['available_engines'], item['status']) == ('local', MEMBER, 'A', ['claude'], 'offline')
          and re.fullmatch(r'de-seat-[a-f0-9]{64}', item['name']) is not None and item['name'] != sent['host']
          and after['target']['computer_id'] == result['computerId'] and after['target']['engine'] == 'claude'
          and after['target']['runtime_assignment_id'] != before['target']['runtime_assignment_id'])
    ledger = im._query("""SELECT jsonb_build_object('count', count(*), 'matches',bool_and(
      r.company_id='A' AND r.employee_id='A-sales' AND r.host='A-test-linux' AND r.owner_id='A-backup'
      AND r.actor_id='A-admin' AND r.computer_id=p.computer_id AND c.credential_hash IS NOT NULL AND c.pair_token IS NULL
      AND c.name='de-seat-'||encode(sha256(convert_to(r.instance,'UTF8')),'hex')
      AND r.instance=:'instance' AND r.request_id=:'request'))
      FROM de_employee_targeted_pair r JOIN participants p ON (p.company_id,p.id)=(r.company_id,r.employee_id)
      JOIN computers c ON c.id=r.computer_id;""", instance=sent['instance'], request=sent['request_id'])
    check('committed_reservation_and_token_hash', ledger == {'count': 1, 'matches': True})
    code, agents, _ = call(im.port, '/api/computers/me/agents', token=device, method='GET', company=None)
    check('native_device_lists_exact_employee', code == 200 and [(a['id'], a['engine']) for a in agents] == [(TARGET, 'claude')], str(code))
    code, runtime, _ = call(im.port, f'/api/agents/{TARGET}/runtime-token', token=device, payload={}, company=None)
    check('native_runtime_credential', code == 200 and isinstance(runtime.get('token'), str), str(code))
    check('native_runtime_scope_denies_non_target', call(im.port, f'/api/agents/{CONTROL}/runtime-token', token=device, payload={}, company=None)[0] == 403)
    code, dm, _ = call(im.port, '/api/conversations/direct', token=im._tokens[MEMBER], payload={'otherId': TARGET})
    check('responsible_member_native_dm', code == 201, str(code))
    im._verify_room(im._id(dm['id']), 'direct', (MEMBER, TARGET))
    check('dm_membership_read_back', True)

    # A dedicated ACK-loss fixture keeps both G01 employee controls intact.
    lost = dict(BODY, request_id='req-drop', instance='inst-drop')
    status = pair(employee='A-drop', data=lost, drop=True)
    check('ack_body_discarded', status == 201, str(status))
    query = "SELECT to_json(count(*)) FROM de_employee_targeted_pair WHERE request_id='req-drop';"
    check('unread_ack_committed', im._query(query) == 1)
    expect('unread_ack_retry_refused', 409, employee='A-drop', data=lost)
    expect('unread_ack_new_request_refused', 409, employee='A-drop', data=dict(lost, request_id='req-drop-new', instance='inst-drop-new'))
    check('g01_non_target_still_unchanged', im._query(SNAPSHOT)['control'] == before['control'])
    check('exactly_one_device_per_successful_request', im._query("""SELECT jsonb_build_array(
      (SELECT count(*) FROM de_employee_targeted_pair), (SELECT count(*) FROM computers WHERE name LIKE 'de-seat-%'),
      (SELECT count(*) FROM conversations)-(SELECT 1));""") == [2, 2, before['rooms']])


def main(mode):
    global STAGE
    need(mode in ('baseline', 'disabled', 'enabled'), 'mode')
    g01 = load(HERE.parent / 'g01/g_im.py')
    helper = g01._a02_helpers()
    helper._isolated()
    helper._assets()
    with tempfile.TemporaryDirectory(prefix='targeted-pair-im-', dir='/tmp') as td:
        work = Path(td)
        STAGE = 'compose'
        setup(g01, helper, work, mode)
        proc, port = None, None
        parent, child = socket.socketpair()
        try:
            STAGE = 'startup'
            with parent, child:
                proc = sp.Popen(['/bin/bash', str(g01._people.A02 / 'im_start.sh'), 'server', str(child.fileno())], cwd=ROOT,
                                env={**helper.CLEAN_ENV, 'HOME': td, 'TMPDIR': td, 'A02_IM_ROOT': td,
                                     'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
                                     'GIT_NO_LAZY_FETCH': '1', 'GIT_TERMINAL_PROMPT': '0'},
                                stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL, pass_fds=(child.fileno(),), start_new_session=True)
                child.close()
                try:
                    ready = helper._startup(proc, parent)
                except RuntimeError as err:
                    match = re.fullmatch(r'A02 START_FAILED:([a-z_]+)', str(err))
                    if match:
                        STAGE = match[1]
                    raise
            port, tokens = ready['port'], ready['sessions']
            # Reuse existing G01 independent SQL and room verifier without its
            # legacy pair consumers or pre-creating rooms through _provision.
            im = g01._Company(helper, work, port, {k: tokens[k] for k in (OWNER, MEMBER, PEER)})
            im._tokens = tokens
            STAGE = 'native_scenario'
            scenario(im, mode)
        finally:
            if proc:
                helper._stop_server(proc, work, port)
    check('complete', True)


if __name__ == '__main__':
    try:
        main(sys.argv[1])
    except Exception:
        print(f'@fail {STAGE}', flush=True)
        sys.exit(1)
