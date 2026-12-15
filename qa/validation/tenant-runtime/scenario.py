"""Private PID 1: approved tenant profile -> real Cumora -> real DSH -> quoted text."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import select
import shutil
import socket
import stat
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import traceback
import zipfile

HERE = Path(__file__).resolve().parent
QA = HERE.parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(QA/name) for name in ('a02-web', 'g01')]
import g_im
import g_seats as seats

w = seats.w
TENANT, WORKSPACE, EMPLOYEE, OWNER = 'de-demo-org', 'A', 'A-sales', 'A-backup'
HOST = 'A-test-linux'
ARCHIVE = ROOT/'qa/evidence/verify13-bundle-20261208T145408Z-2b6a14/artifact/candidate.zip'
ARCHIVE_SHA = '46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b'
RUNTIME_PINS = {
    seats.EXE: 'ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8',
    seats.NATIVE: '23048ee9bb5ee3bc20bce334b2fc7d3b5ad9c6b17028d0d40c2c54e199f0b826',
    seats.SYSTEM: 'dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487',
}
SVC_SOURCES = {
    'tenant_worker.py': ROOT/'de-client/service/tenant_worker.py',
    'retained_turn.py': ROOT/'de-client/service/retained_turn.py',
    'tenant_profile_receiver.py': ROOT/'de-client/distribution/tenant_profile_receiver.py',
    'engine.py': ROOT/'de-client/employee/engine.py',
    'employee.py': ROOT/'de-client/employee/employee.py',
}
QUESTION = '请用一句话确认已收到租户岗位测试。'
ANSWER = '已收到租户岗位测试。'
GID = 65534
phase = 'entry'
need = w.need


def emit(tag, value):
    print('@' + tag + ' ' + json.dumps(value, ensure_ascii=True), flush=True)


def mark(name):
    global phase
    phase = name
    print('@phase ' + name, flush=True)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def sha(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Profile:
    nonce: str

    @property
    def fields(self):
        return dict(name='Tenant Runtime QA', owner=OWNER, host=HOST, groups=[], skills=[], plugins=[],
                    soul=f'Tenant soul {self.nonce}: you are the synthetic sales liaison.',
                    agent=f'Tenant agent {self.nonce}: acknowledge this test in Chinese.',
                    rules=f'Tenant rules {self.nonce}: reply with one plain-text sentence.',
                    memory=f'TENANT_PRIVATE_MEMORY_{self.nonce.upper()}')


def execute_json(command, payload=None, timeout=20):
    p = sp.run(command, input=payload if payload is not None else b'', env=w.ENV, stdout=sp.PIPE,
               stderr=sp.DEVNULL, timeout=timeout, umask=0o022)
    need(len(p.stdout) <= 8192, 'CHILD_OUTPUT_LIMIT')
    data = json.loads(p.stdout)
    if p.returncode:
        code = data.get('error') if type(data) is dict else None
        raise ValueError('RECEIVER_' + code if type(code) is str and re.fullmatch('[A-Z_]{3,40}', code)
                         else 'QA_CHILD_EXIT')
    need(type(data) is dict, 'CHILD_OUTPUT')
    return data


def install_profile(root, profile, *, control_db=None):
    sys.path.insert(0, str(ROOT/'de-server/tenant'))
    from employees import Employees
    from store import Problem
    from tenant_delivery import Delivery

    home = root/'profile-home'
    home.mkdir(mode=0o700)
    os.chown(home, w.UID, GID)
    calls = []

    class LocalTarget:
        user = 'tenant-runtime-qa'

        def call(self, op, target, revision, digest, **fields):
            cmd = [*w.kernel_root(), '--bind', str(home), '/profile-home', '--chdir', '/profile-home',
                   '--setenv', 'HOME', '/profile-home', '--ro-bind', str(SVC_SOURCES['tenant_profile_receiver.py']),
                   '/receiver.py', '--', *w.DROP, '/usr/bin/python3', '-IB', '/receiver.py', '/profile-home/profiles']
            result = execute_json(cmd, encode(dict(op=op, target=target, revision=revision, digest=digest, **fields)))
            calls.append(op)
            return result

    actor = 'qa-tenant-admin'
    fields = profile.fields
    config = Employees(root/'control.sqlite' if control_db is None else control_db)
    config.provision(TENANT, 'Tenant Runtime QA', WORKSPACE, actor)
    config.resource(TENANT, 'owner', OWNER, 'QA business owner')
    config.resource(TENANT, 'host', HOST, 'QA host')
    for group in fields['groups']:config.resource(TENANT,'group',group,'QA approved group')
    rev = config.save(actor, TENANT, EMPLOYEE, 0, fields)['revision']
    pin = config.freeze(actor, TENANT, EMPLOYEE, rev)['digest']
    delivery = Delivery(config, LocalTarget())
    try:
        delivery.deploy(actor, TENANT, EMPLOYEE, pin)
    except Problem as exc:
        need(exc.code == 'TARGET_AUTH_REQUIRED' and not calls, 'WRONG_UNAPPROVED_REFUSAL')
    else:
        raise ValueError('UNAPPROVED_DEPLOY')
    # The existing signer finds A02's offline Node. No signing key is mounted in the seat.
    path = os.environ['PATH']
    os.environ['PATH'] = str(seats.NODE.parent) + ':' + path
    try:
        approval = delivery.authorize(actor, TENANT, EMPLOYEE, pin)
        installed = delivery.deploy(actor, TENANT, EMPLOYEE, pin)
    finally:
        os.environ['PATH'] = path
    target = approval['target']
    need(rev == 1 and target == dict(tenant=TENANT, workspace=WORKSPACE, employee=EMPLOYEE,
                                     host=HOST, instance=target['instance']) and
         bool(re.fullmatch('[a-f0-9]{64}', approval['public'])) and calls == ['authorize', 'apply', 'inspect'],
         'INSTALL_BINDING')
    slot = home/'profiles'/sha(encode([TENANT, EMPLOYEE]))
    db = slot/'registration.sqlite'
    need(set(p.name for p in slot.iterdir()) == {'registration.sqlite', pin} and
         db.is_file() and not db.is_symlink() and db.stat().st_uid == w.UID and
         all((slot/pin/n).stat().st_uid == w.UID for n in installed['files']), 'INSTALL_UID_OR_SLOT')
    emit('observation', {'install': dict(receipt=installed, receiver_calls=calls, unapproved_refused=True,
                                         worker_uid=w.UID, signing_public=approval['public'])})
    return slot, dict(target=target, revision=rev, digest=pin, public=approval['public'])


def materialize_runtime(active):
    with ARCHIVE.open('rb') as source:
        need(hashlib.file_digest(source, 'sha256').hexdigest() == ARCHIVE_SHA, 'RUNTIME_ARCHIVE_PIN')
        source.seek(0)
        with zipfile.ZipFile(source) as archive:
            names = archive.namelist()
            for name, expected in RUNTIME_PINS.items():
                item = archive.getinfo(name)
                bound = 256 << 20 if name == seats.EXE else 4 << 20
                need(names.count(name) == 1 and 0 < item.file_size <= bound and
                     stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG), 'RUNTIME_ZIP_MEMBER')
                dest = active/name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, dest.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
                dest.chmod(0o555 if name == seats.EXE else 0o444)
                need(w.file_sha(dest) == expected, 'RUNTIME_LEAF_PIN')
    for directory in [active, *[p for p in active.rglob('*') if p.is_dir()]]:
        directory.chmod(0o755)


def check_packet(data, profile, credentials=()):
    packet = json.loads(data)
    need(type(packet) is dict and packet.get('model') == 'deployment-chat' and packet.get('stream') is True,
         'MODEL_FORMAT')
    need(all(packet.get(k) in (None, []) for k in ('tools', 'functions', 'tool_calls')) and
         all(packet.get(k) in (None, 'none') for k in ('tool_choice', 'function_call')), 'MODEL_TOOLS')
    flat = encode(packet)
    fields = profile.fields
    need(fields['memory'].encode() not in flat and not any(c.encode() in flat for c in credentials), 'MODEL_PRIVATE_DATA')
    messages = packet['messages']
    need(type(messages) is list and 2 <= len(messages) <= 4, 'MODEL_MESSAGES')
    system, users = [], []
    for message in messages:
        need(type(message) is dict and message.get('role') in ('system', 'developer', 'user') and
             set(message) <= {'role', 'content'}, 'MODEL_ROLE')
        text = message['content']
        if type(text) is list:
            need(all(type(block) is dict and set(block) == {'type','text'} and block['type'] == 'text' and
                     type(block['text']) is str for block in text), 'MODEL_CONTENT_BLOCK')
            text = ''.join(block['text'] for block in text)
        need(type(text) is str, 'MODEL_TEXT')
        (users if message['role'] == 'user' else system).append(text)
    need(users == [QUESTION], 'MODEL_DM')
    proofs = {k: fields[k] in '\n'.join(system) for k in ('soul', 'agent', 'rules')}
    need(all(proofs.values()), 'MODEL_PERSONA')
    return dict(**proofs, exact_dm=True, memory_excluded=True, text_only=True, credential_free=True)


@contextmanager
def model(profile, credentials, requests):
    class Peer(BaseHTTPRequestHandler):
        timeout = 4

        def log_message(self, *_):
            pass

        def do_GET(self):
            requests.append({'status': 'rejected', 'reason': 'MODEL_METHOD'})
            self.send_error(405)

        def do_POST(self):
            observed = {'status': 'rejected'}
            requests.append(observed)
            try:
                need(self.path == '/v1/chat/completions' and len(requests) == 1 and
                     not any(k in self.headers for k in ('Authorization', 'Cookie', 'X-Api-Key', 'Transfer-Encoding')),
                     'MODEL_ROUTE_OR_HEADERS')
                size = int(self.headers['Content-Length'])
                need(0 < size <= 131072, 'MODEL_SIZE')
                data = self.rfile.read(size)
                need(len(data) == size, 'MODEL_SHORT_BODY')
                observed.update(check_packet(data, profile, credentials))
                chunks = [dict(id='tenant-runtime-qa', model='deployment-chat', object='chat.completion.chunk',
                               choices=[dict(index=0, delta=delta, finish_reason=finish)]) for delta, finish in
                          ((dict(role='assistant', content=ANSWER), None), ({}, 'stop'))]
                body = b''.join(b'data: ' + encode(c) + b'\n\n' for c in chunks) + b'data: [DONE]\n\n'
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                observed['status'] = 'accepted'
            except (ValueError, KeyError, TypeError, OSError) as exc:
                observed['reason'] = safe_code(exc)
                self.close_connection = True
                try:
                    self.send_error(400)
                except OSError:
                    pass

    with HTTPServer(('127.0.0.1', 0), Peer) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(5)
            need(not thread.is_alive(), 'MODEL_THREAD_STOP')


# Observer in the private G01 host bootstrap only. No rewrite, request body,
# authorization, credential, or outside listener; native router handles the POST.
@contextmanager
def native_company():
    overlay, agents = g_im._host_overlay, g_im.AGENTS

    def observe(source):
        source = overlay(source)
        imports = 'import {readFileSync,writeSync}'
        routes = "app.use('/api',api); app.use('/runtime',runtimeRouter)"
        need(source.count(imports) == source.count(routes) == 1, 'NATIVE_OBSERVER_OVERLAY')
        return source.replace(imports, 'import {appendFileSync,readFileSync,writeSync}').replace(routes, '''
  app.use((req,res,next)=>{
    if (req.method==='POST' && req.path==='/api/computers/heartbeat') {
      res.once('finish',()=>{
        if(res.statusCode===200) appendFileSync('../home/tenant-heartbeats','ok\\n',{mode:0o600})
      })
    }
    next()
  }); ''' + routes)

    g_im.AGENTS = (EMPLOYEE,)  # avoid auto-adopting a second employee onto the only device
    g_im._host_overlay = observe
    try:
        with g_im.company() as im:
            yield im
    finally:
        g_im._host_overlay, g_im.AGENTS = overlay, agents


def heartbeat_count(im):
    path = im._directory/'home/tenant-heartbeats'
    if not path.exists():
        return 0
    data = path.read_bytes()
    need(len(data) <= 4096 and re.fullmatch(rb'(ok\n)*', data), 'HEARTBEAT_OBSERVER')
    return data.count(b'\n')


def device_state(im, computer):
    return im._query("""SELECT json_build_object('computer',c.id,'employee',p.id,'workspace',c.company_id,
      'last_seen',extract(epoch from c.last_seen_at),'status',c.status,'daemon_version',c.daemon_version,
      'devices',(SELECT count(*) FROM computers WHERE company_id='A'))
      FROM participants p JOIN computers c ON c.id=p.computer_id AND c.company_id=p.company_id
      WHERE c.company_id='A' AND c.id=:'computer' AND p.id='A-sales' AND c.revoked_at IS NULL;""", computer=computer)


_STATUS_PROBE = r'''
import json, os, socket, struct
from pathlib import Path
uid = os.geteuid()
a = Path('online.sock').lstat()
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
    s.settimeout(4)
    s.connect('online.sock')
    _, peer_uid, _ = struct.unpack('3i', s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    with s.makefile('rb') as f:
        raw = f.readline(4097)
        assert 0 < len(raw) <= 4096 and raw.endswith(b'\n') and not f.read(1)
assert a.st_uid == peer_uid == uid != 0
print(json.dumps(json.loads(raw)))
'''


def online_status(state, ready):
    addr = state/'online.sock'
    a = addr.lstat()
    need(stat.S_ISSOCK(a.st_mode) and stat.S_IMODE(a.st_mode) == 0o600 and a.st_uid == w.UID,
         'ONLINE_SOCKET_MODE')
    # chdir while privileged; connect as the seat UID with no capabilities.
    p = sp.run([*w.DROP, '/usr/bin/python3', '-IB', '-c', _STATUS_PROBE], cwd=state, env=w.ENV,
               stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.DEVNULL, timeout=10)
    need(p.returncode == 0 and 0 < len(p.stdout) <= 8192, 'ONLINE_SOCKET_PROBE')
    facts = json.loads(p.stdout)
    need(facts == {k: v for k, v in ready.items() if k != 'event'} and facts['heartbeat'] is True and
         type(facts['revision']) is int, 'ONLINE_SOCKET_FACTS')
    return dict(mode='0600', owner_uid=w.UID, peer_uid=w.UID, facts=facts)


# In the ACTUAL bwrap child, check before exec; no extra Python module is mounted.
_PROBE = r'''
import hashlib, json, os, socket, stat, sys
from pathlib import Path
expected, uid, gid, net = json.loads(sys.argv[1])
st = Path('/state').stat()
assert os.getresuid() == (uid,)*3 and os.getresgid() == (gid,)*3 and not os.getgroups()
assert Path.cwd() == Path('/state') and st.st_uid == uid and stat.S_IMODE(st.st_mode) == 0o700
assert not os.statvfs('/state').f_flag & os.ST_RDONLY
assert {name for _,name in socket.if_nameindex()} == {'lo'} and os.readlink('/proc/self/ns/net') == net
assert all(not Path(n).exists() for n in ('/tmp/a02-project','/home','/root','/mnt','/profile-home'))
assert set(os.listdir('/svc')) == {'tenant_worker.py','retained_turn.py','tenant_profile_receiver.py','engine.py','employee.py'}
assert 'registration.sqlite' in os.listdir('/profile-slot')
assert all(os.statvfs(p).f_flag & os.ST_RDONLY for p in ('/profile-slot','/usr','/svc','/opt/weyai-de/running/active'))
assert any(row.split()[4] == '/tmp' and row.split(' - ')[1].startswith('tmpfs ') for row in Path('/proc/self/mountinfo').read_text().splitlines())
status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
assert all(int(status[key], 16) == 0 for key in ('CapEff','CapPrm','CapBnd')) and int(status['NoNewPrivs']) == 1
hashes = {}
for name in expected:
    p = Path(name)
    assert p.resolve(strict=True) == p and p.is_file() and os.statvfs(p).f_flag & os.ST_RDONLY
    with p.open('rb') as f:
        hashes[name] = hashlib.file_digest(f, 'sha256').hexdigest()
assert hashes == expected
print(json.dumps(dict(event='sandbox',uid=uid,mount=os.readlink('/proc/self/ns/mnt'),
                      pid=os.readlink('/proc/self/ns/pid'),sha256=hashes)), flush=True)
os.execv('/usr/bin/python3', ['/usr/bin/python3','-IB','/svc/tenant_worker.py'])
'''


class Events:
    def __init__(self, proc):
        self.proc = proc
        self.buffer = bytearray()

    def read(self, seconds, *, optional=False):
        deadline = time.monotonic() + seconds
        while b'\n' not in self.buffer:
            delay = max(0, deadline-time.monotonic())
            if not select.select([self.proc.stdout], [], [], delay)[0]:
                need(optional and not self.buffer, 'WORKER_STDOUT_TIMEOUT')
                return None
            block = os.read(self.proc.stdout.fileno(), 8192)
            if not block:
                need(optional and not self.buffer and self.proc.wait(timeout=5) == 0, 'WORKER_STDOUT_EOF')
                return None
            self.buffer.extend(block)
            need(len(self.buffer) <= 16384, 'WORKER_STDOUT_LIMIT')
        raw, _, self.buffer = self.buffer.partition(b'\n')
        value = json.loads(raw)
        need(type(value) is dict, 'WORKER_STDOUT_OBJECT')
        if value.get('event') in ('failure', 'stopped', 'error'):
            code = value.get('code')
            raise ValueError('WORKER_' + code if type(code) is str and re.fullmatch('[A-Z0-9_]{1,48}', code)
                             else 'WORKER_FAILED')
        return value


@contextmanager
def worker(root, active, slot, boot, *, fresh_state=None):
    svc = root/'svc'
    svc.mkdir(mode=0o700)
    state = root/'state' if fresh_state is None else fresh_state
    state.mkdir(mode=0o700)
    os.chown(state, w.UID, GID)
    svc_hashes = {}
    for name, src in SVC_SOURCES.items():
        data = src.read_bytes()
        leaf = svc/name
        leaf.write_bytes(data)
        leaf.chmod(0o444)
        svc_hashes['/svc/'+name] = sha(data)
    svc.chmod(0o555)
    runtime = '/opt/weyai-de/running/active'
    pin = boot['digest']
    expected = svc_hashes | {f'{runtime}/{rel}': dig for rel, dig in RUNTIME_PINS.items()}
    expected.update({'/profile-slot/'+p.relative_to(slot).as_posix(): w.file_sha(p)
                     for p in (slot/'registration.sqlite', *sorted((slot/pin).iterdir()))})
    # The departure fixture isolates PID 1's leader from this launching thread.
    args = [expected, w.UID, GID, os.readlink('/proc/thread-self/ns/net')]
    cmd = [*w.kernel_root(), '--setenv', 'HOME', '/state', '--setenv', 'TMPDIR', '/tmp',
           '--bind', str(state), '/state', '--chdir', '/state', '--ro-bind', str(slot), '/profile-slot',
           '--ro-bind', str(svc), '/svc',
           *[arg for p in ('/opt', '/opt/weyai-de', '/opt/weyai-de/running') for arg in ('--perms', '0755', '--dir', p)],
           '--ro-bind', str(active), runtime, '--', *w.DROP, '/usr/bin/python3', '-IB', '-c', _PROBE, encode(args).decode()]
    with sp.Popen(cmd, env=w.ENV, umask=0o022, close_fds=True, stdin=sp.PIPE, stdout=sp.PIPE,
                  stderr=sp.DEVNULL, bufsize=0) as p:
        try:
            events = Events(p)
            sandbox = events.read(30)
            need(sandbox.get('event') == 'sandbox' and sandbox['sha256'] == expected and sandbox['uid'] == w.UID and
                 all(re.fullmatch(fr'{kind}:\[\d+\]', sandbox[key]) and
                     sandbox[key] != os.readlink('/proc/self/ns/'+kind) for kind,key in (('mnt','mount'),('pid','pid'))),
                 'SANDBOX_READBACK')
            emit('observation', {'sandbox': sandbox, 'runtime_archive_sha256': ARCHIVE_SHA})
            frame = encode(boot) + b'\n'
            need(len(frame) <= 4096 and p.stdin.write(frame) == len(frame), 'BOOT_WRITE')
            p.stdin.close()
            yield events
        finally:
            rc = p.poll()
            if rc is None:
                p.terminate()
                try:
                    p.wait(5)
                except sp.TimeoutExpired:
                    p.kill()
                    p.wait(5)
            emit('observation', {'worker_exit': dict(exit=p.returncode, teardown_requested=rc is None)})


def turn(root, profile, active, slot, registration, im, requests):
    room = im.dm
    need(im.sql(room) == im.view(OWNER, room) == [] and im.sql(im.group) == [], 'FRESH_HISTORY')
    computer, token = w.enrolled(im, dict(tenant=WORKSPACE, employee=EMPLOYEE, host=HOST))
    before = device_state(im, computer)
    need(type(before) is dict and before['devices'] == 1 and heartbeat_count(im) == 0, 'HEARTBEAT_BASELINE')
    with model(profile, (token, *im._tokens.values()), requests) as model_port:
        boot = dict(**registration, computer=computer, device_token=token, room=room,
                    im_base=f'http://127.0.0.1:{im.port}', model_base=f'http://127.0.0.1:{model_port}/v1')
        mark('worker_boot')
        with worker(root, active, slot, boot) as events:
            ready = events.read(35)
            expected_ready = dict(event='ready', tenant=TENANT, workspace=WORKSPACE, employee=EMPLOYEE,
                                  computer=computer, revision=registration['revision'], digest=registration['digest'],
                                  room=room, heartbeat=True)
            need(ready == expected_ready and ready['heartbeat'] is True and type(ready['revision']) is int, 'READY_CONTRACT')
            end = time.monotonic()+3
            while not heartbeat_count(im) and time.monotonic() < end:
                time.sleep(.05)
            seen = heartbeat_count(im)
            after = device_state(im, computer)
            need(seen >= 1 and type(after) is dict and after['status'] == 'online' and
                 after['daemon_version'] == 'weyai-tenant/1' and after['last_seen'] > before['last_seen'] and
                 all(after[k] == before[k] for k in ('computer','employee','workspace','devices')),
                 'NATIVE_HEARTBEAT')
            online = online_status(root/'state', expected_ready)
            need(not requests and im.sql(room) == [], 'UNSOLICITED_BOOT_ACTIVITY')
            emit('observation', {'ready': ready, 'online_socket': online,
                                 'heartbeat': dict(before=before, after=after, successes_at_ready=seen)})
            mark('owner_dm')
            origin = im.post(OWNER, room, QUESTION)
            emit('observation', {'origin': dict(id=origin, room=room, author=OWNER)})
            posted = events.read(78)
            reply = im._id(posted.get('reply'))
            need(posted == dict(event='posted', origin=origin, reply=reply, sdk_exit=0) and
                 type(posted['sdk_exit']) is int and reply != origin, 'POSTED_CONTRACT')
            emit('observation', {'posted': posted})
            # Do not replay an ambiguous send; observe only this one room and turn.
            need(events.read(2, optional=True) is None, 'EXTRA_WORKER_EVENT')
            mark('sql_readback')
            expected = [dict(id=origin, room=room, author=OWNER, body=QUESTION, quote=None),
                        dict(id=reply, room=room, author=EMPLOYEE, body=ANSWER, quote=origin)]
            rows = im.sql(room)
            member = im.view(OWNER, room)
            shape = im._query("""SELECT coalesce(json_agg(kind ORDER BY sequence),'[]'::json) FROM messages
              WHERE company_id='A' AND conversation_id=:'room' AND tool IS NULL AND attachment IS NULL;""", room=room)
            need(rows == member == expected and shape == ['text','text'] and im.sql(im.group) == [], 'NATIVE_DM_READBACK')
            emit('observation', {'dm': dict(sql=rows, member=member, kinds=shape)})
    need(len(requests) == 1 and requests[0]['status'] == 'accepted', 'MODEL_COUNT')
    return dict(heartbeat_200=heartbeat_count(im), model_requests=len(requests), owner_posts=len(rows[:1]),
                employee_replies=len(rows[1:]), quoted_replies=sum(r['quote'] is not None for r in rows),
                sql_rows=len(rows))


def main(mode, nonce):
    need(mode == 'accept' and re.fullmatch('[a-f0-9]{16}', nonce) and __debug__, 'ENTRY')
    seats.preflight()
    print('@namespace ' + os.readlink('/proc/self/ns/mnt'), flush=True)
    cg = f'/system.slice/weyai-tenant-runtime-{nonce}.scope'
    need(Path('/proc/self/cgroup').read_text().strip() == '0::'+cg and
         Path('/sys/fs/cgroup'+cg, 'memory.swap.max').read_text().strip() == '0', 'SCOPE')
    profile, requests = Profile(nonce), []
    try:
        with TemporaryDirectory(prefix='tenant-runtime-', dir='/tmp') as tmp:
            root = Path(tmp)
            mark('runtime_payload')
            active = root/'active'
            materialize_runtime(active)
            mark('tenant_install')
            slot, registration = install_profile(root, profile)
            mark('native_cumora')
            with native_company() as im:
                counts = turn(root, profile, active, slot, registration, im, requests)
    finally:
        emit('observation', {'model': {'kind': 'scripted-loopback', 'requests': requests}})
    mark('private_state_removed')
    need(not Path(tmp).exists(), 'PRIVATE_TMP_EXISTS')
    emit('result', dict(status='PASS', counts=counts, formal_release=False))


def safe_code(exc):
    text = str(exc)
    if isinstance(exc, ValueError) and re.fullmatch('[A-Z][A-Z_0-9]{1,79}', text):
        return text
    if isinstance(exc, RuntimeError) and re.fullmatch(r'A02 START_FAILED:[a-z_]{1,48}', text):
        return text.rsplit(':', 1)[1].upper()
    return type(exc).__name__


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except Exception as exc:
        emit('error', dict(stage=phase, code=safe_code(exc), sites=[f'{Path(f.filename).name}:{f.lineno}'
                        for f in traceback.extract_tb(exc.__traceback__)[-5:]]))
        sys.exit(2)
