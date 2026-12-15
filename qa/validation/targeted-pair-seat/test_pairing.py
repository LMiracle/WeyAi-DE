"""Local Linux contract: real Unix peer, Ed25519, durable files and synthetic native IM."""
import hashlib
import json
import os
import secrets
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

SERVICE = Path(__file__).resolve().parents[3] / 'de-client' / 'service'
sys.path.insert(0, str(SERVICE))
import tenant_pairing
from tenant_activation import valid_binding

GID = 61031
ADMIN, MEMBER, DEVICE = 'M' * 43, 'R' * 43, 'd' * 43
PAIR = '/api/de/employees/employee/pair'
DM = '/api/conversations/direct'
TARGET = dict(tenant='tenant', workspace='workspace', employee='employee', host='host', instance='instance')
BINDING = dict(target=TARGET, revision=7, digest='a' * 64, owner='owner')
COMPUTER, ROOM = 'computer-1', 'room-1'
KEY = hashlib.sha256(b'["tenant","employee"]').hexdigest()


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


class Native(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(2)

    def log_message(self, *_args):
        pass

    def handle_request(self):
        im = self.server
        token = self.headers.get('Authorization', '').removeprefix('Bearer ')
        who = {ADMIN: 'management', MEMBER: 'owner', DEVICE: 'device'}.get(token)
        length = int(self.headers.get('Content-Length', '0'))
        self.assertion(0 <= length <= 1024)
        args = json.loads(self.rfile.read(length)) if length else None
        self.assertion(self.headers.get('X-Company-Id') == TARGET['workspace'])
        im.calls.append((self.command, self.path, who, args))
        status = 200
        if self.path == '/api/auth/me' and self.command == 'GET' and who in ('management', 'owner'):
            role = 'admin' if who == 'management' else 'member'
            result = dict(user=dict(id='other' if im.mode == 'owner' and who == 'owner' else who,
                                    isAdmin=(im.mode == 'platform' and who == 'management')),
                          activeCompanyId='workspace', companies=[dict(id='workspace', role=role)])
            if im.mode == 'foreign_membership':
                result['companies'].append(dict(id='other', role='member'))
        elif self.path == PAIR and self.command == 'POST' and who == 'management':
            self.assertion(args == dict(request_id=im.rid, host='host', instance='instance', owner='owner'))
            if im.mode == 'crash':
                os.kill(im.broker_pid, signal.SIGKILL)
                self.close_connection = True
                return
            if im.mode == 'redirect':
                self.send_response(307)
                self.send_header('Location', '/api/computers/pair')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            status = 200 if im.mode == 'wrong_status' else 201
            if im.mode == 'unavailable':
                status = 404
            result = dict(companyId='workspace', employeeId='employee', ownerId='owner',
                          computerId=COMPUTER, instance='instance', request_id=im.rid, deviceToken=DEVICE)
            if im.mode == 'wrong_id':
                result['request_id'] = '0' * 32
            if im.mode == 'extra':
                result['extra'] = MEMBER
            if im.mode == 'secret_identifier':
                result['computerId'] = 'comp-' + MEMBER
            if im.mode == 'bad_token':
                result['deviceToken'] = 'not-a-device-token'
            if im.mode == 'truncated':
                self.reply(status, b'{"deviceToken":' + canon(DEVICE))
                return
            if im.mode == 'duplicate':
                self.reply(status, b'{"deviceToken":"extra",' + canon(result)[1:])
                return
        elif self.path == '/api/computers/me/agents?providerProfiles=1' and self.command == 'GET' and who == 'device':
            result = [dict(id='employee')]
            if im.mode == 'shared_device':
                result.append(dict(id='other'))
        elif self.path == '/api/participants' and self.command == 'GET' and who == 'owner':
            result = [dict(id='employee', kind='agent', departedAt=None,
                           computerId='other' if im.mode == 'other_computer' else COMPUTER),
                      dict(id='owner', kind='human', departedAt=None, computerId=None)]
            if im.mode == 'shared_roster':
                result.append(dict(id='other', kind='agent', departedAt=None, computerId=COMPUTER))
        elif self.path == DM and self.command == 'POST' and who == 'owner':
            self.assertion(args == dict(otherId='employee'))
            if im.mode == 'dm_crash':
                os.kill(im.broker_pid, signal.SIGKILL)
                self.close_connection = True
                return
            status = 200 if im.mode == 'reuse' else 201
            result = dict(id=ROOM, created=status == 201)
        elif self.path == '/api/conversations' and self.command == 'GET' and who == 'owner':
            members = ['owner', 'employee']
            if im.mode == 'extra_member':
                members.append('other')
            if im.mode == 'duplicate_member':
                members = ['owner', 'owner']
            result = [dict(id=ROOM, kind='group' if im.mode == 'group' else 'direct', members=members)]
        else:
            im.violations.append((self.command, self.path, who))
            status, result = 404, {}
        self.reply(status, canon(result))

    do_GET = do_POST = handle_request

    def assertion(self, ok):
        if not ok:
            self.server.violations.append('invalid wire')
            raise AssertionError('invalid fixture wire')

    def reply(self, status, data):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def listener(root, mode):
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    if mode == 'publish_crash':
        write_new = tenant_pairing.write_new

        def crash_after_registration(path, data, **options):
            write_new(path, data, **options)
            if path.suffix == '.json':
                os.kill(os.getpid(), signal.SIGKILL)

        tenant_pairing.write_new = crash_after_registration
    tenant_pairing.PairingBroker(root / 'pair', root / 'state', root / 'activate',
                                 TARGET['tenant'], TARGET['employee']).serve(stop)


def client(path):
    data = sys.stdin.buffer.read()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(8)
        sock.connect(path)
        peer = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        assert peer[1] == 0, 'untrusted server peer'
        try:
            sock.sendall(data)
            sock.shutdown(socket.SHUT_WR)
        except BrokenPipeError:
            pass
        with sock.makefile('rb') as f:
            sys.stdout.buffer.write(f.readline(4097))


@unittest.skipUnless(sys.platform == 'linux' and os.geteuid() == 0, 'Linux root and SO_PEERCRED required')
class Pairing(unittest.TestCase):
    def setUp(self):
        parent = os.environ.get('WEYAI_PAIR_TEST_PARENT', '/run/user')
        tmp = tempfile.TemporaryDirectory(prefix='pair-', dir=parent)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.root.chmod(0o755)
        for name, mode in (('pair', 0o755), ('activate', 0o755), ('state', 0o700)):
            (self.root / name).mkdir(mode)
        self.sock = self.root / 'pair' / (KEY + '.sock')
        self.state = self.root / 'state'
        self.approval = self.state / (KEY + '.pair-approval')
        self.signer = Ed25519PrivateKey.generate()
        self.public = self.signer.public_key().public_bytes(serialization.Encoding.Raw,
                                                             serialization.PublicFormat.Raw).hex()
        im = self.im = HTTPServer(('127.0.0.1', 0), Native)
        im.rid, im.calls, im.mode, im.violations = secrets.token_hex(16), [], '', []
        im.broker_pid = None
        thread = threading.Thread(target=im.serve_forever, kwargs={'poll_interval': .02}, daemon=True)
        thread.start()
        self.addCleanup(im.server_close)
        self.addCleanup(thread.join, 4)
        self.addCleanup(im.shutdown)
        self.addCleanup(lambda: self.assertEqual(im.violations, []))
        self.cfg = dict(BINDING, public=self.public, im_base=f'http://127.0.0.1:{im.server_port}',
                        model_base='http://127.0.0.1:123/v1', user='nobody')
        import pwd
        self.uid = pwd.getpwnam(self.cfg['user']).pw_uid
        self.write(self.approval, canon(self.cfg))
        self.write(self.state / (KEY + '.im-manage'), ADMIN.encode() + b'\n')
        self.write(self.state / (KEY + '.im-member'), MEMBER.encode())
        self.proc = None
        self.addCleanup(self.stop)

    @staticmethod
    def write(path, data, mode=0o600):
        path.touch(mode=mode)
        path.write_bytes(data)

    def start(self):
        self.proc = subprocess.Popen([sys.executable, '-B', __file__, 'listen', str(self.root), self.im.mode],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.im.broker_pid = self.proc.pid
        for _ in range(150):
            if self.proc.poll() is not None:
                self.fail(self.proc.communicate()[1].decode())
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                    probe.connect(str(self.sock))
                    break
            except (FileNotFoundError, ConnectionRefusedError):
                time.sleep(.02)
        else:
            self.fail('listener not ready')
        meta = self.sock.lstat()
        self.assertTrue(stat.S_ISSOCK(meta.st_mode))
        self.assertEqual((meta.st_uid, stat.S_IMODE(meta.st_mode)), (self.uid, 0o600))

    def stop(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
        out, err = self.proc.communicate(timeout=8)
        self.assertEqual((out, err), (b'', b''))
        self.proc = None

    def signed(self, kind='de-pair/1', signer=None, **changes):
        ticket = dict(BINDING, format=kind, expires=int(time.time()) + 60, request_id=self.im.rid)
        ticket.update(changes)
        return canon(dict(ticket=ticket, signature=(signer or self.signer).sign(canon(ticket)).hex())) + b'\n'

    def request(self, raw=None, *, uid=None):
        r = subprocess.run([sys.executable, '-B', __file__, 'client', str(self.sock)],
                           input=self.signed() if raw is None else raw, capture_output=True, timeout=10,
                           user=self.uid if uid is None else uid, group=GID, extra_groups=[])
        self.assertEqual((r.returncode, r.stderr), (0, b''))
        for secret in (ADMIN, MEMBER, DEVICE):
            self.assertNotIn(secret.encode(), r.stdout)
        return json.loads(r.stdout) if r.stdout else None

    def expected(self):
        return dict(BINDING, format='de-paired/1', request_id=self.im.rid, computer=COMPUTER, room=ROOM)

    def posts(self):
        return [(path, actor) for method, path, actor, _ in self.im.calls if method == 'POST']

    def test_success_private_artifacts_and_replay_across_restart(self):
        self.start()
        self.assertEqual(self.request(), self.expected())
        self.assertEqual(self.posts(), [(PAIR, 'management'), (DM, 'owner')])
        self.assertEqual([(method, path, actor) for method, path, actor, _ in self.im.calls], [
            ('GET', '/api/auth/me', 'management'), ('GET', '/api/auth/me', 'owner'),
            ('POST', PAIR, 'management'), ('GET', '/api/computers/me/agents?providerProfiles=1', 'device'),
            ('GET', '/api/participants', 'owner'), ('GET', '/api/auth/me', 'owner'),
            ('POST', DM, 'owner'), ('GET', '/api/conversations', 'owner'),
        ])
        reg, device = (self.state / (KEY + ext) for ext in ('.json', '.device'))
        body = json.loads(reg.read_bytes())
        reg_binding = {k: body[k] for k in ('target', 'revision', 'digest', 'computer', 'room')}
        self.assertTrue(valid_binding(reg_binding))
        expected_cfg = dict(self.cfg, computer=COMPUTER, room=ROOM)
        del expected_cfg['owner']
        self.assertEqual(body, expected_cfg)
        self.assertEqual(device.read_bytes().strip(), DEVICE.encode())
        for path in (reg, device):
            self.assertEqual((path.stat().st_uid, stat.S_IMODE(path.stat().st_mode)), (0, 0o600))
        calls = list(self.im.calls)
        files = {p.name: (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes()) for p in self.state.iterdir()}
        self.stop()
        self.start()
        self.assertEqual(self.request(self.signed('de-pair-status/1')), self.expected())
        self.assertEqual(self.request(self.signed()), self.expected())
        self.assertIn('error', self.request(self.signed(request_id='f' * 32)))
        self.assertEqual(self.im.calls, calls)
        self.assertEqual(files, {p.name: (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes()) for p in self.state.iterdir()})

    def test_no_writes_for_peer_signature_binding_and_unknown_status(self):
        self.start()
        invalid = [self.signed('de-pair-status/1'), self.signed(signer=Ed25519PrivateKey.generate()),
                   self.signed(target=dict(TARGET, workspace='other')), self.signed(target=dict(TARGET, host='other')),
                   self.signed(owner='other'), self.signed(revision=True), self.signed(revision=8),
                   self.signed(digest='b' * 64), self.signed(expires=int(time.time()) - 1),
                   self.signed(expires=int(time.time()) + 1000), self.signed(request_id='0' * 31),
                   self.signed() + b'{}\n', b'{"ticket":{},"ticket":{},"signature":""}\n', b'x' * 4100]
        for data in invalid:
            with self.subTest(raw_len=len(data)):
                self.assertIn('error', self.request(data))
        self.assertIn('error', self.request(uid=0))
        self.assertEqual(self.im.calls, [])
        self.assertFalse((self.state / (KEY + '.pair-attempt')).exists())

    def test_existing_artifact_is_never_replaced(self):
        old = self.state / (KEY + '.device')
        self.write(old, b'old')
        self.start()
        self.assertIn('error', self.request())
        self.assertEqual(self.im.calls, [])
        self.assertEqual(old.read_bytes(), b'old')

    def test_permissions_rechecked_before_attempt(self):
        self.start()
        creds = self.state / (KEY + '.im-member')
        creds.chmod(0o640)
        self.assertIn('error', self.request())
        self.assertFalse((self.state / (KEY + '.pair-attempt')).exists())
        self.assertEqual(self.im.calls, [])
        creds.chmod(0o600)
        self.state.chmod(0o755)
        self.assertIn('error', self.request())
        self.assertEqual(self.im.calls, [])

    def test_status_refuses_artifact_drift_without_mutating(self):
        self.start()
        self.assertEqual(self.request(), self.expected())
        old = (self.state / (KEY + '.json')).read_bytes()
        (self.state / (KEY + '.device')).chmod(0o644)
        calls = list(self.im.calls)
        self.assertEqual(self.request(self.signed('de-pair-status/1')), {'error': 'PAIR_RECONCILE_REQUIRED'})
        self.assertEqual(self.request(), {'error': 'PAIR_RECONCILE_REQUIRED'})
        self.assertEqual(self.im.calls, calls)
        self.assertEqual((self.state / (KEY + '.json')).read_bytes(), old)

    def test_retirement_fence_denies_pair_and_status(self):
        self.start()
        self.write(self.root / 'activate' / (KEY + '-retired'), b'')
        self.assertIn('error', self.request())
        self.assertIn('error', self.request(self.signed('de-pair-status/1')))
        self.assertEqual(self.im.calls, [])

    def test_reuses_room_under_actual_member(self):
        self.im.mode = 'reuse'
        self.start()
        self.assertEqual(self.request(), self.expected())
        self.assertEqual(self.posts(), [(PAIR, 'management'), (DM, 'owner')])

    def denied(self, mode, posts):
        self.im.mode = mode
        self.start()
        self.assertIn('error', self.request())
        self.assertEqual(self.posts(), posts)
        self.assertFalse((self.state / (KEY + '.json')).exists())
        self.assertFalse((self.state / (KEY + '.device')).exists())
        calls = list(self.im.calls)
        self.assertIn('error', self.request())
        self.assertIn('error', self.request(self.signed('de-pair-status/1')))
        self.assertEqual(self.im.calls, calls)

    def test_crash_after_pair_post_is_never_reissued(self):
        self.crash('crash', [(PAIR, 'management')])

    def test_crash_after_direct_post_is_never_reissued(self):
        self.crash('dm_crash', [(PAIR, 'management'), (DM, 'owner')])

    def test_crash_after_registration_does_not_invent_completion(self):
        self.crash('publish_crash', [(PAIR, 'management'), (DM, 'owner')], artifacts=True)

    def crash(self, mode, posts, *, artifacts=False):
        self.im.mode = mode
        self.start()
        self.assertIsNone(self.request())
        self.assertEqual(self.proc.wait(timeout=5), -signal.SIGKILL)
        self.assertTrue((self.state / (KEY + '.pair-attempt')).exists())
        self.stop()
        self.im.mode = ''
        self.start()
        for request in (self.signed(), self.signed('de-pair-status/1'), self.signed(request_id='f' * 32)):
            self.assertIn('error', self.request(request))
        self.assertEqual(self.posts(), posts)
        self.assertEqual((self.state / (KEY + '.json')).exists(), artifacts)
        self.assertEqual((self.state / (KEY + '.device')).exists(), artifacts)
        self.assertFalse((self.state / (KEY + '.pair-done')).exists())


def define_case(mode, posts):
    def case(self):
        self.denied(mode, posts)
    return case


for mode in ('owner', 'platform', 'foreign_membership'):
    setattr(Pairing, 'test_reject_principal_' + mode, define_case(mode, []))
for mode in ('redirect', 'unavailable', 'wrong_status', 'wrong_id', 'extra', 'truncated', 'duplicate',
             'bad_token', 'secret_identifier', 'shared_device', 'other_computer', 'shared_roster'):
    setattr(Pairing, 'test_reject_pair_' + mode, define_case(mode, [(PAIR, 'management')]))
for mode in ('extra_member', 'duplicate_member', 'group'):
    setattr(Pairing, 'test_reject_room_' + mode, define_case(mode, [(PAIR, 'management'), (DM, 'owner')]))

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'listen':
        listener(Path(sys.argv[2]), sys.argv[3])
    elif len(sys.argv) > 1 and sys.argv[1] == 'client':
        client(sys.argv[2])
    else:
        unittest.main()
