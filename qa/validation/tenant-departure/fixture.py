"""Actual broker, launcher and signed-install fixture in a private root."""
from contextlib import ExitStack, contextmanager
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess as sp
import time

HERE = Path(__file__).resolve().parent
QA, ROOT = HERE.parent, HERE.parents[2]
SOCKET = '/run/weyai-de/activate'
ADMIN = 'qa-tenant-admin'
BINDING = ('target', 'revision', 'digest', 'computer', 'room')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


activation = load('_departure_activation_fixture', QA/'tenant-activation/scenario.py')
rt = activation.rt
need, emit = rt.need, rt.emit
ORG, WORKSPACE, EMPLOYEE, OWNER = rt.TENANT, rt.WORKSPACE, rt.EMPLOYEE, rt.OWNER
PEER, PEER_OWNER = 'A-finance', 'A-peer'
SERVICE = ROOT/'de-client/service'
RECEIVER = rt.SVC_SOURCES['tenant_profile_receiver.py']


def private_file(path, raw, mode=0o600):
    with path.open('xb') as f:
        f.write(raw)
        os.fchmod(f.fileno(), mode)


class Seat:
    def __init__(self, jail, employee, owner, uid):
        self.jail, self.employee, self.owner, self.uid = jail, employee, owner, uid
        self.user = 'departure-qa-' + str(uid)
        self.key = rt.sha(rt.encode([ORG, employee]))
        self.home = jail/'seats'/self.user
        self.home.mkdir(mode=0o700)
        os.chown(self.home, uid, rt.GID)
        self.base = self.home/'.weyai-de-profiles'
        self.slot = self.base/self.key
        self.state = self.base/'r'/self.key[:24]
        self.registry = jail/'etc/weyai-de/tenant-runtime'
        self.sock_dir = jail/SOCKET.lstrip('/')
        self.receipts = []

    def call(self, op, target, revision, digest, **fields):
        from tenant_delivery import run_json
        need(target['employee'] == self.employee and target['tenant'] == ORG, 'FIXTURE_TARGET')
        cmd = [*rt.w.kernel_root(), '--bind', str(self.home), '/seat', '--chdir', '/seat',
               '--setenv', 'HOME', '/seat', '--perms', '0755', '--dir', '/run',
               '--perms', '0755', '--dir', '/run/weyai-de', '--ro-bind', str(self.sock_dir), SOCKET,
               '--ro-bind', str(RECEIVER), '/receiver.py', '--',
               *[f'--reuid={self.uid}' if x.startswith('--reuid=') else x for x in rt.w.DROP],
               '/usr/bin/python3', '-IB', '/receiver.py']
        item = dict(op=op, digest=digest)
        self.receipts.append(item)
        if op in ('activate', 'retire', 'retire_status'):
            ticket = fields['ticket']
            item.update(format=ticket['format'], request_id=ticket['request_id'],
                        signed=bool(re.fullmatch('[a-f0-9]{128}', fields['signature'])))
        try:
            ack = run_json(cmd, rt.encode(dict(op=op, target=target, revision=revision, digest=digest, **fields)),
                           'FIXTURE_RECEIVER_UNAVAILABLE', timeout=55 if op.startswith('retire') else 22)
        except Exception as exc:
            item['error'] = getattr(exc, 'code', type(exc).__name__)
            raise
        if op in ('activate', 'retire', 'retire_status'):
            item['ack'] = ack
        return ack

    def install(self, store, profile):
        from tenant_delivery import Delivery
        self.delivery = Delivery(store, self)
        rev = store.save(ADMIN, ORG, self.employee, 0, profile)['revision']
        self.digest = store.freeze(ADMIN, ORG, self.employee, rev)['digest']
        self.approval = self.delivery.authorize(ADMIN, ORG, self.employee, self.digest)
        self.installed = self.delivery.deploy(ADMIN, ORG, self.employee, self.digest)
        need(rev == 1 and self.installed['target'] == self.approval['target'] and
             self.installed['config_sha256'] == self.digest and self.slot.stat().st_uid == self.uid and
             set(p.name for p in self.slot.iterdir()) == {'registration.sqlite', self.digest}, 'INSTALL_READBACK')
        emit('observation', {self.employee + '_signed_install': self.installed})

    def register(self, computer, token, room, im_port, model_port):
        from runtime_gate import RuntimeGate
        self.computer, self.room = computer, room
        self.runtime = RuntimeGate(self.delivery)
        im = f'http://127.0.0.1:{im_port}'
        self.runtime.register(ADMIN, ORG, self.employee, self.digest, computer, room, im + '/')
        self.cfg = dict(target=self.approval['target'], revision=1, digest=self.digest,
                        public=self.approval['public'], computer=computer, room=room, user=self.user,
                        im_base=im, model_base=f'http://127.0.0.1:{model_port}/v1')
        self.binding = {k: self.cfg[k] for k in BINDING}
        private_file(self.registry/(self.key+'.json'), rt.encode(self.cfg))
        private_file(self.registry/(self.key+'.device'), token.encode())

    def ready(self):
        want = dict(tenant=ORG, workspace=WORKSPACE, employee=self.employee, computer=self.computer,
                    revision=1, digest=self.digest, room=self.room, heartbeat=True)
        deadline = time.monotonic() + 20
        while not (self.state/'online.sock').is_socket() and time.monotonic() < deadline:
            need(self.proc.poll() is None, 'BROKER_EARLY_EXIT')
            time.sleep(.05)
        reply = self.call('presence', self.cfg['target'], 1, self.digest)
        if reply != dict(want, im_online=True):
            diagnostics = []
            for channel in (self.proc.stderr,self.proc.stdout):
                os.set_blocking(channel.fileno(), False)
                raw = channel.read(8192) or b''
                for line in raw.decode(errors='replace').splitlines():
                    if line.startswith('bwrap:') and '/proc/' in line and 'No such file or directory' in line:
                        diagnostics.append('BWRAP_PROCFS_MISMATCH')
                    elif line.startswith('bwrap:') and 'Permission denied' in line:
                        diagnostics.append('BWRAP_PERMISSION')
                    elif line.startswith('bwrap:'):
                        diagnostics.append('BWRAP_OTHER')
                    elif re.fullmatch('QA_ADAPTER_ERROR [A-Za-z_0-9]{1,64}',line):
                        diagnostics.append(line)
                    elif "can't open file '/svc/tenant_worker.py'" in line:
                        diagnostics.append('WORKER_SOURCE_OPEN_DENIED' if 'Permission denied' in line else 'WORKER_SOURCE_OPEN_FAILED')
                    elif re.fullmatch(r'QA_WORKER_EXIT -?\d{1,3}',line):
                        diagnostics.append(line)
                    elif line.startswith('{'):
                        try:
                            value = json.loads(line)
                        except ValueError:
                            continue
                        if re.fullmatch('[A-Z_0-9]{2,64}',str(value.get('code'))):
                            diagnostics.append(value['code'])
            from tenant_retire import children
            def tree(pid):
                try:
                    proc = Path(f'/proc/{pid}')
                    return dict(pid=pid, comm=(proc/'comm').read_text().strip(), wchan=(proc/'wchan').read_text().strip(),
                                children=[tree(c) for c in children(pid)])
                except FileNotFoundError:
                    return dict(pid=pid, gone=True)
            emit('observation', {'launch_diagnostic': dict(state_created=self.state.is_dir(),diagnostics=diagnostics,
                 process_tree=tree(self.proc.pid),
                 socket_created=(self.state/'online.sock').is_socket(),
                 files=sorted(p.name for p in self.state.iterdir()) if self.state.is_dir() else [])})
        need(reply == dict(want, im_online=True), 'PRODUCT_WORKER_READY')
        return reply

    @contextmanager
    def broker(self, strict):
        addr = self.sock_dir/(self.key+'.sock')
        with sp.Popen(['/usr/bin/unshare', '--mount', '--propagation', 'private', '--',
                       '/bin/bash', str(HERE/'broker-root.sh'), str(self.jail), ORG, self.employee],
                      env={**rt.w.ENV, 'QA_STRICT_LAUNCH':str(int(strict))}, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.PIPE) as p:
            self.proc = p
            try:
                until = time.monotonic()+8
                while time.monotonic() < until and p.poll() is None:
                    try:
                        s = addr.lstat()
                        if stat.S_ISSOCK(s.st_mode) and s.st_uid == self.uid and stat.S_IMODE(s.st_mode) == 0o600:
                            break
                    except FileNotFoundError:
                        pass
                    time.sleep(.05)
                else:
                    if p.poll() is not None:
                        diagnostic = p.stderr.read(8192)
                        known = [code for code in (b'ACTIVATION_BROKER_UNAVAILABLE', b'Permission denied',
                                                   b'No such file or directory', b'Invalid argument') if code in diagnostic]
                        emit('observation', {self.employee+'_broker_start': dict(exit=p.returncode,
                                            diagnostics=[v.decode('ascii') for v in known])})
                    raise ValueError('BROKER_SOCKET_NOT_READY')
                yield
            finally:
                forced = False
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(10)
                    except sp.TimeoutExpired:
                        forced = True
                        p.kill()
                        p.wait(5)
                emit('observation', {self.employee+'_broker_shutdown': dict(exit=p.returncode,
                                    forced=forced, socket_gone=not addr.exists())})
                # Preserve the earlier scenario error if broker startup itself failed.
                if not forced and p.returncode == 0:
                    need(not addr.exists(), 'BROKER_SOCKET_LEAK')


def prepare(jail):
    # All hard-coded product paths resolve under this disposable tmpfs root.
    for path in ('usr', 'usr-fixture/usr-placeholder', 'dev', 'proc', 'tmp', '.oldroot', 'seats',
                 'run/weyai-de/activate', 'etc/weyai-de/tenant-runtime'):
        p = jail/path
        p.mkdir(parents=True, exist_ok=True, mode=0o755)
        for parent in (p, *p.relative_to(jail).parents):
            p2 = parent if parent.is_absolute() else jail/parent
            if p2 != jail:
                p2.chmod(0o755)
    (jail/'tmp').chmod(0o1777)
    (jail/'etc/weyai-de/tenant-runtime').chmod(0o700)
    for name in ('bin', 'sbin', 'lib', 'lib64'):
        (jail/name).symlink_to('usr/'+name)
    svc = jail/'usr-fixture/lib/weyai-de/tenant-service'
    svc.mkdir(parents=True, mode=0o755)
    for p in (svc, svc.parent, svc.parent.parent):
        p.chmod(0o755)
    sources = rt.SVC_SOURCES | {name: SERVICE/name for name in
               ('tenant_activation.py', 'tenant_launch.py', 'tenant_retire.py', 'tenant_im_departure.py')}
    for name, source in sources.items():
        private_file(svc/name, source.read_bytes(), 0o444)
    private_file(jail/'qa-broker.py', (HERE/'qa-broker.py').read_bytes(), 0o444)
    rt.materialize_runtime(jail/'opt/weyai-de/tenant-runtime/active')
    for p in ('opt', 'opt/weyai-de', 'opt/weyai-de/tenant-runtime'):
        (jail/p).chmod(0o755)
    first = Seat(jail, EMPLOYEE, OWNER, rt.w.UID)
    second = Seat(jail, PEER, PEER_OWNER, rt.seats.UID[PEER])
    accounts = ''.join(f'{s.user}:x:{s.uid}:{rt.GID}:QA:/seats/{s.user}:/bin/false\n' for s in (first, second))
    private_file(jail/'etc/passwd', ('root:x:0:0:root:/:/bin/false\n'+accounts).encode(), 0o444)
    return first, second


def snapshot(path):
    """Independent filesystem observation; no product cleanup helper is used."""
    def walk(p, entries):
        st = p.lstat()
        row = dict(inode=st.st_ino, dev=st.st_dev, uid=st.st_uid, mode=oct(st.st_mode),
                   size=st.st_size, mtime_ns=st.st_mtime_ns)
        entries[p.relative_to(path).as_posix()] = row
        if stat.S_ISREG(st.st_mode):
            row['sha256'] = rt.w.file_sha(p)
        elif stat.S_ISDIR(st.st_mode):
            for leaf in sorted(p.iterdir()):
                walk(leaf, entries)
        else:
            need(stat.S_ISSOCK(st.st_mode), 'SNAPSHOT_UNEXPECTED_FILE')
    entries = {}
    walk(path, entries)
    return entries


def identity(path):
    s = path.lstat()
    return dict(dev=s.st_dev, inode=s.st_ino, uid=s.st_uid, mode=stat.S_IMODE(s.st_mode))


def worker_identity(seat):
    found = []
    expected = identity(seat.state)
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            raw = (proc/'cmdline').read_bytes()
            # bubblewrap's namespace supervisor can share /state and its argv
            # ends with the payload command too. Identify the interpreter itself
            # before testing the employee UID, caps, mounts and namespaces.
            if raw != b'/usr/bin/python3\0-IB\0/svc/tenant_worker.py\0':
                continue
            # /usr in this broker root is a read-only overlay. Its executable
            # inode need not be the lower layer's inode in the test observer.
            # Compare with the registered broker's interpreter on that overlay.
            if not os.path.samefile(proc/'exe',Path('/proc')/str(seat.proc.pid)/'exe'):
                continue
            at = (proc/'cwd').stat()
            if (at.st_dev, at.st_ino) != (expected['dev'], expected['inode']):
                continue
            need(identity(proc/'root/state') == expected, 'WORKER_CWD_BINDING')
            fields = dict(line.split(':', 1) for line in (proc/'status').read_text().splitlines() if ':' in line)
            ns = {n: os.readlink(proc/'ns'/n) for n in ('pid', 'mnt', 'net')}
            mount = [line.split() for line in (proc/'mountinfo').read_text().splitlines() if line.split()[4] == '/state']
            stat_fields = (proc/'stat').read_text().rpartition(') ')[2].split()
            need(fields['Uid'].split() == [str(seat.uid)]*4 and fields['CapEff'].strip() == '0000000000000000' and
                 fields['NoNewPrivs'].strip() == '1' and os.readlink(proc/'cwd') == '/state' and
                 len(mount) == 1 and mount[0][mount[0].index('-')+1] == 'tmpfs' and
                 ns['net'] == os.readlink('/proc/thread-self/ns/net') and
                 all(ns[k] != os.readlink('/proc/self/ns/'+k) for k in ('pid','mnt')), 'WORKER_NAMESPACE')
            found.append(dict(pid=int(proc.name), start=stat_fields[19], uid=seat.uid, namespaces=ns,
                              cwd='/state', state=expected, mount_id=int(mount[0][0])))
        except FileNotFoundError:
            continue
    need(len(found) == 1, 'WORKER_PID_BINDING')
    return found[0]


def worker_gone(before):
    if Path(f"/proc/{before['pid']}").exists():
        return False
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal():
            continue
        for k in ('pid', 'mnt'):
            try:
                if os.readlink(proc/'ns'/k) == before['namespaces'][k]:
                    return False
            except (FileNotFoundError, ProcessLookupError):
                pass
    return True
