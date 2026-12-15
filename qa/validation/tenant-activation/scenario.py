"""Private PID 1: tenant console click -> signed broker -> actual worker -> one native DM."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import traceback

HERE = Path(__file__).resolve().parent
QA = HERE.parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(QA / 'tenant-runtime'))
import scenario as rt  # -I excludes this activation script's own directory

ACTOR = 'qa-tenant-admin'
BROKER_DIR = Path('/run/weyai-de/activate')
TENANT, EMPLOYEE, WORKSPACE, OWNER = rt.TENANT, rt.EMPLOYEE, rt.WORKSPACE, rt.OWNER
KEY = rt.sha(rt.encode([TENANT, EMPLOYEE]))
BASE = '/profile-home/profiles'
need = rt.need


class LinuxTarget:
    """Fixed-base QA substitute for the Windows WSL subprocess adapter only."""
    user = 'tenant-runtime-qa'  # same identity enrolled by install_profile()

    def __init__(self, slot, worker_state):
        self.home = slot.parent.parent
        self.worker_state = worker_state
        self.calls = []
        # Bubblewrap binds the same real state directory into the receiver's
        # runtime location, with no symlink and no global mount to clean up.
        for directory in (slot.parent / 'r', slot.parent / 'r' / KEY[:24]):
            directory.mkdir(mode=0o700)
            os.chown(directory, rt.w.UID, rt.GID)

    def call(self, op, target, revision, digest, **fields):
        from tenant_delivery import run_json
        need(op in ('presence', 'activate'), 'FIXTURE_RUNTIME_OP')
        if op == 'activate':
            need(set(fields) == {'ticket', 'signature'}, 'FIXTURE_ACTIVATION_FIELDS')
        else:
            need(not fields, 'FIXTURE_PRESENCE_FIELDS')
        cmd = [*rt.w.kernel_root(), '--bind', str(self.home), '/profile-home',
               '--setenv', 'HOME', '/profile-home', '--chdir', '/profile-home',
               '--perms', '0755', '--dir', '/run', '--perms', '0755', '--dir', '/run/weyai-de',
               '--ro-bind', str(BROKER_DIR), str(BROKER_DIR),
               '--ro-bind', str(rt.SVC_SOURCES['tenant_profile_receiver.py']), '/receiver.py']
        if op == 'presence' and self.worker_state.is_dir():
            cmd += ['--ro-bind', str(self.worker_state), f'{BASE}/r/{KEY[:24]}']
        cmd += ['--', *rt.w.DROP, '/usr/bin/python3', '-IB', '/receiver.py', BASE]
        self.calls.append(op)
        return run_json(cmd, rt.encode(dict(op=op, target=target, revision=revision, digest=digest, **fields)),
                        'FIXTURE_RECEIVER_UNAVAILABLE')


class WorkerLaunch:
    """Prepare the existing tenant-runtime bwrap/probe, separate spawn from readback."""

    def __init__(self, root, active, slot, boot):
        svc = root / 'svc'
        svc.mkdir(mode=0o700)
        self.state = root / 'state'
        self.state.mkdir(mode=0o700)
        os.chown(self.state, rt.w.UID, rt.GID)
        runtime = '/opt/weyai-de/running/active'
        self.hashes = {f'{runtime}/{rel}': digest for rel, digest in rt.RUNTIME_PINS.items()}
        for name, src in rt.SVC_SOURCES.items():
            leaf = svc / name
            data = src.read_bytes()
            leaf.write_bytes(data)
            leaf.chmod(0o444)
            self.hashes['/svc/' + name] = rt.sha(data)
        svc.chmod(0o555)
        for p in (slot / 'registration.sqlite', *sorted((slot / boot['digest']).iterdir())):
            self.hashes['/profile-slot/' + p.relative_to(slot).as_posix()] = rt.w.file_sha(p)
        args = [self.hashes, rt.w.UID, rt.GID, os.readlink('/proc/self/ns/net')]
        self.argv = [*rt.w.kernel_root(), '--setenv', 'HOME', '/state', '--setenv', 'TMPDIR', '/tmp',
                     '--bind', str(self.state), '/state', '--chdir', '/state',
                     '--ro-bind', str(slot), '/profile-slot', '--ro-bind', str(svc), '/svc',
                     *[arg for p in ('/opt', '/opt/weyai-de', '/opt/weyai-de/running')
                       for arg in ('--perms', '0755', '--dir', p)],
                     '--ro-bind', str(active), runtime, '--', *rt.w.DROP, '/usr/bin/python3',
                     '-IB', '-c', rt._PROBE, rt.encode(args).decode()]
        self.frame = rt.encode(boot) + b'\n'
        self.attempts = 0
        self.proc = None

    def __enter__(self):
        return self

    def launch(self):
        self.attempts += 1
        need(self.attempts == 1, 'MULTIPLE_WORKER_LAUNCHES')
        rd, wr = os.pipe()
        try:
            try:
                need(len(self.frame) <= os.fpathconf(wr, 'PC_PIPE_BUF') and
                     os.write(wr, self.frame) == len(self.frame), 'BOOT_WRITE')
            finally:
                os.close(wr)
                self.frame = b''
            self.proc = sp.Popen(self.argv, env=rt.w.ENV, umask=0o022, close_fds=True,
                                stdin=rd, stdout=sp.PIPE, stderr=sp.DEVNULL, bufsize=0)
            return self.proc  # No read or wait while receiver is awaiting its ACK.
        finally:
            os.close(rd)

    def verified_events(self):
        events = rt.Events(self.proc)
        sandbox = events.read(8)
        need(sandbox.get('event') == 'sandbox' and sandbox['sha256'] == self.hashes and
             sandbox['uid'] == rt.w.UID and all(re.fullmatch(fr'{kind}:\[\d+\]', sandbox[key]) and
             sandbox[key] != os.readlink('/proc/self/ns/' + kind) for kind, key in (('mnt', 'mount'), ('pid', 'pid'))),
             'SANDBOX_READBACK')
        rt.emit('observation', {'sandbox': sandbox, 'runtime_archive_sha256': rt.ARCHIVE_SHA})
        return events

    def __exit__(self, *_):
        if self.proc is not None:
            try:
                fallback = self.proc.poll() is None
                if fallback:
                    self.proc.terminate()
                    try:
                        self.proc.wait(5)
                    except sp.TimeoutExpired:
                        self.proc.kill()
                        self.proc.wait(5)
                rt.emit('observation', {'worker_exit': dict(exit=self.proc.returncode, owned_child_reaped=True,
                                                           qa_fallback_stop=fallback)})
            finally:
                self.proc.stdout.close()


@contextmanager
def root_broker(worker, boot):
    from tenant_activation import Broker
    BROKER_DIR.parent.mkdir(mode=0o755, exist_ok=True)
    BROKER_DIR.parent.chmod(0o755)
    BROKER_DIR.mkdir(mode=0o755)
    BROKER_DIR.chmod(0o755)
    addr = BROKER_DIR / (KEY + '.sock')
    ds = BROKER_DIR.lstat()
    need(stat.S_ISDIR(ds.st_mode) and ds.st_uid == 0 and stat.S_IMODE(ds.st_mode) == 0o755 and
         ds.st_dev == Path('/run').stat().st_dev and BROKER_DIR.resolve() == BROKER_DIR, 'BROKER_DIRECTORY')
    binding = {k: boot[k] for k in ('target', 'revision', 'digest', 'computer', 'room')}
    stop, errors = Event(), []
    broker = Broker(BROKER_DIR, binding, rt.w.UID, worker.launch, public=boot['public'])

    def serve():
        try:
            broker.serve(stop)
        except Exception as exc:
            errors.append(rt.safe_code(exc))

    thread = Thread(target=serve, name='tenant-activation-broker', daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and thread.is_alive():
            try:
                a = addr.lstat()
                if stat.S_ISSOCK(a.st_mode) and a.st_uid == rt.w.UID and stat.S_IMODE(a.st_mode) == 0o600:
                    break
            except FileNotFoundError:
                pass
            time.sleep(.025)
        else:
            raise ValueError(errors[0] if errors else 'BROKER_SOCKET_NOT_READY')
        rt.emit('observation', {'broker': dict(euid=os.geteuid(), directory_mode='0755',
                directory_uid=ds.st_uid, socket_mode='0600', socket_uid=a.st_uid,
                socket_name=addr.name, signed_ticket=True)})
        yield
    finally:
        stop.set()
        thread.join(16)
        rt.emit('observation', {'broker_lifecycle': dict(launch_callbacks=worker.attempts,
                stopped=not thread.is_alive(), errors=errors, socket_unlinked=not addr.exists())})
        need(not thread.is_alive() and not errors and not addr.exists(), 'BROKER_STOP')
        marker = BROKER_DIR / (KEY + '-' + boot['digest'] + '.request')
        marker.unlink(missing_ok=True)
        BROKER_DIR.rmdir()


@contextmanager
def console_server(delivery):
    from web import make_server
    saved = os.environ['PATH']
    os.environ['PATH'] = str(rt.seats.NODE.parent) + ':' + saved
    try:
        with_server, grant = make_server(delivery.store, ACTOR, 0, delivery=delivery)
        with with_server as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield server.server_port, grant
            finally:
                server.shutdown()
                thread.join(5)
                need(not thread.is_alive(), 'CONSOLE_STOP')
    finally:
        os.environ['PATH'] = saved


def chromium(root, port, grant, pin):
    # Change exactly the copied worker source in A02's nested private browser
    # launcher. Keep its pivot_root, capability drop and mount policy verbatim.
    source = (QA / 'a02-web/im_start.sh').read_text(encoding='utf-8')
    source_line = 'install -m644 "$here/im_ui_test.py" "$root/im_ui_test.py"'
    need(source.count(source_line) == 1, 'A02_BROWSER_TEMPLATE')
    script = root / 'browser-launch.sh'
    script.write_text(source.replace(source_line, f'install -m644 "{HERE / "browser.py"}" "$root/im_ui_test.py"'),
                      encoding='utf-8')
    with TemporaryDirectory(dir=root, prefix='chromium-') as browser_root:
        p = sp.run(['/usr/bin/unshare', '--mount', '--propagation', 'private', '--pid', '--fork',
                    '--kill-child', '/bin/bash', str(script), 'browser', browser_root],
                   input=rt.encode(dict(port=port, grant=grant, digest=pin, actor=ACTOR, org=TENANT, employee=EMPLOYEE)),
                   env=rt.w.ENV, stdout=sp.PIPE, stderr=sp.DEVNULL, timeout=85)
    need(0 < len(p.stdout) <= 4096, 'CHROMIUM_EMPTY_OR_LIMIT')
    value = json.loads(p.stdout)
    if p.returncode:
        # The subprocess emits allowlisted stages/codes; never pass through raw Playwright errors.
        stage, code = value.get('stage'), value.get('error')
        if (type(stage) is str and re.fullmatch('[a-z_]{1,32}', stage) and
                type(code) is str and re.fullmatch('[A-Za-z_0-9]{1,80}', code)):
            rt.emit('observation', {'browser_error': dict(stage=stage, code=code)})
        raise ValueError('CHROMIUM_ACTIVATION_FAILED')
    need(value.get('activation_posts') == 1 and value.get('auto_presence_verified') is True, 'CHROMIUM_RECEIPT')
    rt.emit('observation', {'browser': value})
    return value


def verify_turn(events, im, room):
    rt.mark('native_dm')
    origin = im.post(OWNER, room, rt.QUESTION)
    rt.emit('observation', {'origin': dict(id=origin, room=room, author=OWNER)})
    posted = events.read(78)
    reply = im._id(posted.get('reply'))
    need(posted == dict(event='posted', origin=origin, reply=reply, sdk_exit=0) and
         type(posted['sdk_exit']) is int and reply != origin, 'POSTED_CONTRACT')
    need(events.read(2, optional=True) is None and events.proc.poll() is None, 'WORKER_NOT_QUIET_AND_ALIVE')
    rt.mark('sql_readback')
    expected = [dict(id=origin, room=room, author=OWNER, body=rt.QUESTION, quote=None),
                dict(id=reply, room=room, author=EMPLOYEE, body=rt.ANSWER, quote=origin)]
    rows, member = im.sql(room), im.view(OWNER, room)
    shape = im._query("""SELECT coalesce(json_agg(kind ORDER BY sequence),'[]'::json) FROM messages
      WHERE company_id='A' AND conversation_id=:'room' AND tool IS NULL AND attachment IS NULL;""", room=room)
    need(rows == member == expected and shape == ['text', 'text'] and im.sql(im.group) == [], 'NATIVE_DM_READBACK')
    rt.emit('observation', {'posted': posted, 'dm': dict(sql=rows, member=member, kinds=shape)})


def exercise(root, active, slot, registration, profile, im, requests):
    from employees import Employees
    from runtime_gate import RuntimeGate
    from tenant_delivery import Delivery

    room = im.dm
    need(im.sql(room) == im.view(OWNER, room) == [] and im.sql(im.group) == [], 'FRESH_HISTORY')
    computer, token = rt.w.enrolled(im, dict(tenant=WORKSPACE, employee=EMPLOYEE, host=rt.HOST))
    before = rt.device_state(im, computer)
    need(type(before) is dict and before['devices'] == 1 and rt.heartbeat_count(im) == 0, 'HEARTBEAT_BASELINE')
    worker_root = root / 'worker'
    worker_root.mkdir(mode=0o700)
    state = worker_root / 'state'
    peer = LinuxTarget(slot, state)
    delivery = Delivery(Employees(root / 'control.sqlite'), peer)
    pin = registration['digest']
    RuntimeGate(delivery).register(ACTOR, TENANT, EMPLOYEE, pin, computer, room, f'http://127.0.0.1:{im.port}/')
    try:
        with rt.model(profile, (token, *im._tokens.values()), requests) as model_port:
            boot = dict(**registration, computer=computer, device_token=token, room=room,
                        im_base=f'http://127.0.0.1:{im.port}', model_base=f'http://127.0.0.1:{model_port}/v1')
            rt.mark('root_broker')
            with (WorkerLaunch(worker_root, active, slot, boot) as worker,
                  root_broker(worker, boot), console_server(delivery) as (port, grant)):
                need(worker.attempts == 0 and worker.proc is None and not (state / 'online.sock').exists() and
                     rt.heartbeat_count(im) == 0 and not requests, 'PRE_CLICK_WORKER_ABSENT')
                rt.emit('observation', {'pre_click': dict(launches=0, online_socket_exists=False, heartbeat_200=0, model_calls=0)})
                rt.mark('tenant_console_click')
                ui = chromium(root, port, grant, pin)
                need(ui['presence_computer'] == computer and worker.attempts == 1 and worker.proc is not None and
                     peer.calls.count('activate') == 1 and peer.calls[0] == 'presence' and peer.calls[-1] == 'presence',
                     'ACTIVATION_CHAIN')
                rt.mark('fresh_heartbeat')
                events = worker.verified_events()
                ready = events.read(8)
                expected = dict(event='ready', tenant=TENANT, workspace=WORKSPACE, employee=EMPLOYEE,
                                computer=computer, revision=registration['revision'], digest=pin, room=room, heartbeat=True)
                need(ready == expected and ready['heartbeat'] is True and type(ready['revision']) is int,
                     'READY_CONTRACT')
                after, seen = rt.device_state(im, computer), rt.heartbeat_count(im)
                need(seen >= 1 and type(after) is dict and after['status'] == 'online' and
                     after['daemon_version'] == 'weyai-tenant/1' and after['last_seen'] > before['last_seen'] and
                     all(after[k] == before[k] for k in ('computer', 'employee', 'workspace', 'devices')),
                     'NATIVE_HEARTBEAT')
                online = rt.online_status(state, expected)
                need(not requests and im.sql(room) == [], 'UNSOLICITED_BOOT_ACTIVITY')
                rt.emit('observation', {'ready': ready, 'online_socket': online,
                        'heartbeat': dict(before=before, after=after, successes_at_ready=seen)})
                verify_turn(events, im, room)
    finally:
        rt.emit('observation', {'receiver_ops': peer.calls})
    need(len(requests) == 1 and requests[0]['status'] == 'accepted', 'MODEL_COUNT')
    return dict(activation_posts=1, worker_launches=1, heartbeat_200=seen, loopback_model_requests=len(requests),
                external_calls=0, paid_requests=0, owner_posts=1, employee_replies=1, quoted_replies=1)


def main(mode, nonce):
    need(mode == 'accept' and re.fullmatch('[a-f0-9]{16}', nonce) and __debug__, 'ENTRY')
    rt.seats.preflight()
    print('@namespace ' + os.readlink('/proc/self/ns/mnt'), flush=True)
    cg = f'/system.slice/weyai-tenant-runtime-{nonce}.scope'
    need(Path('/proc/self/cgroup').read_text().strip() == '0::' + cg and
         Path('/sys/fs/cgroup' + cg, 'memory.swap.max').read_text().strip() == '0', 'SCOPE')
    profile, requests = rt.Profile(nonce), []
    sys.path[:0] = [str(ROOT / 'de-server/tenant'), str(ROOT / 'de-client/service')]
    rt.emit('observation', {'boundaries': dict(network='private loopback-only', credential_source='fresh synthetic',
            worker_launcher='tenant-runtime worker bwrap and stdin in production Broker callback; not registered tenant_launch executable',
            target_transport='Linux fixture bwrap in place of Windows WslTarget; actual nonroot receiver',
            model='scripted loopback peer; real DSH and native Cumora', im_send='ordinary-member native API')})
    try:
        with TemporaryDirectory(prefix='tenant-activation-', dir='/tmp') as tmp:
            root = Path(tmp)
            rt.mark('runtime_payload')
            active = root / 'active'
            rt.materialize_runtime(active)
            rt.mark('tenant_install')
            slot, registration = rt.install_profile(root, profile)
            rt.mark('native_cumora')
            with rt.native_company() as im:
                counts = exercise(root, active, slot, registration, profile, im, requests)
    finally:
        rt.emit('observation', {'model': {'kind': 'scripted-loopback', 'requests': requests}})
    rt.mark('private_state_removed')
    need(not Path(tmp).exists() and not BROKER_DIR.exists(), 'PRIVATE_STATE_EXISTS')
    rt.emit('result', dict(status='PASS', counts=counts, formal_release=False))


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error', dict(stage=rt.phase, code=rt.safe_code(exc), sites=[f'{Path(f.filename).name}:{f.lineno}'
                 for f in traceback.extract_tb(exc.__traceback__)[-5:]]))
        sys.exit(2)
