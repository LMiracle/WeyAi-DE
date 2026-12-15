"""Pinned Cumora REST contract over a disposable loopback socket (not real IM)."""
import copy
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import stat
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'de-client' / 'service'))
import tenant_im_departure as im

MANAGEMENT = 'M' * 43
READER = 'R' * 43
WORKSPACE = 'fixture-ws'
DM = '/api/conversations/dm-one/messages'
DEVICE = '/api/computers/paired-one'
EMPLOYEE = '/api/agents/emp-one'
CHECKS = dict(device_revoked=True, employee_departed=True, history_preserved=True)
STAMP = '2026-01-02T03:04:05.000Z'


def message(seq, body='synthetic question'):
    return dict(id=f'msg-{seq}', sequence=seq, conversationId='dm-one', authorId='reader',
                kind='text', body=body, quotedMessageId=None, quoted=None)


class Peer(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(('127.0.0.1', 0), Handler)
        self.events = []
        self.mode = None
        self.seats = dict(id='paired-one', company_id=WORKSPACE, kind='local', status='online',
                          paired_at=STAMP, last_seen_at=datetime.now(timezone.utc).isoformat(), revoked_at=None)
        self.people = [dict(id='emp-one', kind='agent', computerId='paired-one', departedAt=None),
                       dict(id='reader', kind='human', computerId=None, departedAt=None)]
        self.member_role = 'member'
        self.management_role = 'admin'
        self.workspace = WORKSPACE
        self.room = dict(id='dm-one', kind='direct', members=['reader', 'emp-one'])
        self.rows = [message(1), message(2, 'synthetic reply') | dict(
            authorId='emp-one', quotedMessageId='msg-1', quoted={
                k: v for k, v in message(1).items() if k in {'id', 'body', 'sequence', 'authorId', 'kind'}
            })]
        self.revoked = self.departed = False

    def route(self, method, path, actor):
        url = urlsplit(path)
        self.events.append((method, path, actor))
        if method == 'GET' and path == '/api/auth/me':
            role = self.management_role if actor == 'management' else self.member_role
            return 200, dict(user=dict(id=actor, isAdmin=False), activeCompanyId=self.workspace,
                             companies=[dict(id=self.workspace, role=role)])
        if method == 'GET' and path == '/api/computers' and actor == 'management':
            if self.mode == 'unknown_device' or (self.revoked and self.mode == 'readback_404'):
                return 404, {'error': 'not found'}
            return 200, [] if self.revoked and self.mode != 'still_listed' else [self.seats]
        if method == 'GET' and path == '/api/participants' and actor == 'reader':
            rows = copy.deepcopy(self.people)
            if self.departed:
                rows[0]['departedAt'] = STAMP if self.mode != 'no_tombstone' else None
            if self.revoked and self.mode == 'moved_after_revoke':
                rows[0]['computerId'] = 'paired-other'
            return 200, rows
        if method == 'GET' and path == '/api/conversations' and actor == 'reader':
            if self.revoked and self.mode == 'wrong_room_after_revoke':
                return 200, [self.room | {'members': ['other', 'emp-one']}]
            return 200, [] if self.departed else [self.room]
        if method == 'GET' and url.path == DM and actor == 'reader':
            if self.mode == 'redirect':
                return 302, {'not': 'history'}
            query = parse_qs(url.query, strict_parsing=True)
            limit, = query['limit']
            before, = query.get('before', ['2147483648'])
            rows = [r for r in copy.deepcopy(self.rows) if r['sequence'] < int(before)][-int(limit):]
            if self.departed and self.mode == 'changed_text':
                rows[-1]['body'] = 'different body'
            if self.departed and self.mode == 'changed_quote':
                rows[-1]['quotedMessageId'] = None
                rows[-1]['quoted'] = None
            if self.departed and self.mode == 'hidden_history':
                return 404, {'error': 'conversation not found'}
            return 200, rows
        if method == 'DELETE' and path == DEVICE and actor == 'management':
            self.revoked = True
            if self.mode == 'lost_revoke':
                return None, None
            if self.mode == 'bad_revoke_ack':
                return 200, {'ok': 1}
            return 200, {'ok': True}
        if method == 'DELETE' and path == EMPLOYEE and actor == 'management':
            if not self.revoked:
                return 409, {'error': 'fixture requires device first'}
            self.departed = True
            if self.mode == 'lost_depart':
                return None, None
            return 200, {'ok': True, 'departedAt': STAMP}
        return 403, {'error': 'unexpected fixture route or credential'}


class Handler(BaseHTTPRequestHandler):
    def perform(self):
        actor = {'Bearer ' + MANAGEMENT: 'management', 'Bearer ' + READER: 'reader'}.get(
            self.headers.get('Authorization'))
        if not actor or self.headers.get('X-Company-Id') != WORKSPACE or self.headers.get('Cookie'):
            self.send_error(401)
            return
        status, data = self.server.route(self.command, self.path, actor)
        if status is None:
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        if status == 302:
            self.send_header('Location', '/api/auth/me')
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_DELETE = perform

    def log_message(self, *args):
        pass


class DepartureTest(unittest.TestCase):
    def setUp(self):
        self.peer = Peer()
        thread = threading.Thread(target=self.peer.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        self.addCleanup(self.peer.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.peer.shutdown)
        self.binding = dict(target=dict(tenant='org-one', workspace=WORKSPACE, employee='emp-one',
                                        host='host-one', instance='instance-one'), revision=3,
                            digest='a' * 64, computer='paired-one', room='dm-one')
        self.cfg = self.binding | dict(public='b' * 64, user='seat',
                                       im_base=f'http://127.0.0.1:{self.peer.server_port}',
                                       model_base='http://127.0.0.1:8888/v1')
        self.base = Path('/etc/weyai-de/tenant-runtime')
        self.key = hashlib.sha256(b'["org-one","emp-one"]').hexdigest()
        self.lock_calls = []

        @contextmanager
        def provisioned(base, key, workspace):
            self.assertEqual((base, key, workspace), (self.base, self.key, WORKSPACE))
            self.lock_calls.append('held')
            try:
                yield MANAGEMENT, READER
            finally:
                self.lock_calls.append('released')

        context = patch.object(im, '_provisioned', provisioned)
        context.start()
        self.addCleanup(context.stop)
        self.run_departure = im.make_im_departure(self.cfg, self.base, self.key)

    def writes(self):
        return [e for e in self.peer.events if e[0] == 'DELETE']

    def reject(self, code, changes=(), binding=None):
        with self.assertRaisesRegex(im.DepartureError, f'^{code}$'):
            self.run_departure(self.binding if binding is None else binding)
        self.assertEqual(self.writes(), [('DELETE', path, 'management') for path in changes])

    def test_exact_scope_and_two_member_snapshots(self):
        self.assertEqual(self.run_departure(self.binding), CHECKS)
        self.assertEqual(self.writes(), [('DELETE', DEVICE, 'management'), ('DELETE', EMPLOYEE, 'management')])
        events = self.peer.events
        history = [i for i, (_, path, _) in enumerate(events) if path.startswith(DM + '?')]
        self.assertEqual(len(history), 2)
        self.assertEqual([events[i][2] for i in history], ['reader', 'reader'])
        self.assertLess(history[0], events.index(('DELETE', DEVICE, 'management')))
        self.assertGreater(history[1], events.index(('DELETE', EMPLOYEE, 'management')))
        self.assertEqual(self.lock_calls, ['held', 'released'])

    def test_history_checks_older_page(self):
        self.peer.rows = [message(i) for i in range(1, 103)]
        self.assertEqual(self.run_departure(self.binding), CHECKS)
        self.assertEqual([parse_qs(urlsplit(p).query).get('before') for _, p, _ in self.peer.events
                          if p.startswith(DM + '?')], [None, ['3'], None, ['3']])

    def test_binding_base_and_key_are_fixed(self):
        for k, v in [('digest', '1' * 64), ('computer', 'paired-other'), ('room', 'dm-other'),
                     ('target', self.binding['target'] | {'workspace': 'other'}), ('revision', 3.0)]:
            with self.subTest(k=k):
                self.reject('IM_BINDING', binding=self.binding | {k: v})
        self.assertEqual(self.peer.events, [])
        self.assertEqual(self.lock_calls, [])
        for endpoint in ['http://localhost:1234', self.cfg['im_base'] + '/api',
                         'http://127.0.0.1:1234@127.0.0.1:4321', 'http://127.0.0.1:65536']:
            with self.subTest(endpoint=endpoint), self.assertRaisesRegex(im.DepartureError, '^IM_ENDPOINT$'):
                im.make_im_departure(self.cfg | {'im_base': endpoint}, self.base, self.key)
        with self.assertRaisesRegex(im.DepartureError, '^IM_REGISTRATION$'):
            im.make_im_departure(self.cfg, self.base, '0' * 64)

    def test_bad_operator_member_or_workspace(self):
        for attr, value in [('management_role', 'member'), ('member_role', 'admin'), ('workspace', 'elsewhere')]:
            with self.subTest(attr=attr):
                before = getattr(self.peer, attr)
                setattr(self.peer, attr, value)
                self.reject('IM_PRINCIPAL')
                setattr(self.peer, attr, before)

    def test_missing_or_invalid_device_and_shared_assignment(self):
        for k, v in [('company_id', 'elsewhere'), ('id', 'paired-other'), ('status', 'offline'),
                     ('last_seen_at', STAMP), ('kind', 'cloud')]:
            with self.subTest(k=k):
                before = self.peer.seats[k]
                self.peer.seats[k] = v
                self.reject('IM_DEVICE')
                self.peer.seats[k] = before
        self.peer.people.append(dict(id='emp-other', kind='agent', computerId='paired-one', departedAt=STAMP))
        self.reject('IM_ASSIGNMENT')

    def test_agent_unknown_departed_or_reassigned(self):
        row = self.peer.people.pop(0)
        self.reject('IM_ASSIGNMENT')
        self.peer.people.insert(0, row | {'departedAt': STAMP})
        self.reject('IM_ASSIGNMENT')
        self.peer.people[0] = row | {'computerId': 'paired-other'}
        self.reject('IM_ASSIGNMENT')

    def test_wrong_room_recipient_or_malformed_history(self):
        original = self.peer.room
        for row in [original | {'id': 'unregistered'}, original | {'kind': 'group'},
                    original | {'members': ['outsider', 'emp-one']}]:
            self.peer.room = row
            self.reject('IM_ROOM')
        self.peer.room = original
        self.peer.rows[1]['quoted']['id'] = 'wrong-quote'
        self.reject('IM_HISTORY')

    def test_redirect_and_generic_404_are_not_proof(self):
        for mode in ['redirect', 'unknown_device']:
            self.peer.mode = mode
            self.reject('IM_READ_UNAVAILABLE')
        self.assertEqual([e for e in self.peer.events if e[2] == 'reader' and e[1] == DM], [])

    def test_lost_revoke_receipt_is_not_retried_or_followed_by_depart(self):
        self.peer.mode = 'lost_revoke'
        self.reject('IM_REVOKE_UNKNOWN', [DEVICE])
        self.assertTrue(self.peer.revoked)
        self.reject('IM_RETIRE_USED', [DEVICE])

    def test_lookup_404_after_revoke_is_not_absence_proof(self):
        self.peer.mode = 'readback_404'
        self.reject('IM_READ_UNAVAILABLE', [DEVICE])

    def test_still_listed_after_revoke(self):
        self.peer.mode = 'still_listed'
        self.reject('IM_REVOKE_UNPROVEN', [DEVICE])

    def test_malformed_revoke_receipt(self):
        self.peer.mode = 'bad_revoke_ack'
        self.reject('IM_REVOKE_UNKNOWN', [DEVICE])

    def test_changed_assignment_after_revoke_blocks_departure(self):
        self.peer.mode = 'moved_after_revoke'
        self.reject('IM_ASSIGNMENT', [DEVICE])

    def test_changed_room_after_revoke_blocks_departure(self):
        self.peer.mode = 'wrong_room_after_revoke'
        self.reject('IM_ROOM', [DEVICE])

    def test_lost_depart_receipt_is_not_replayed(self):
        self.peer.mode = 'lost_depart'
        self.reject('IM_DEPART_UNKNOWN', [DEVICE, EMPLOYEE])
        self.assertTrue(self.peer.departed)
        self.reject('IM_RETIRE_USED', [DEVICE, EMPLOYEE])

    def test_no_departure_tombstone_is_not_success(self):
        self.peer.mode = 'no_tombstone'
        self.reject('IM_DEPART_UNPROVEN', [DEVICE, EMPLOYEE])

    def test_changed_message_text_fails(self):
        self.peer.mode = 'changed_text'
        self.reject('IM_HISTORY_CHANGED', [DEVICE, EMPLOYEE])

    def test_changed_message_quote_fails(self):
        self.peer.mode = 'changed_quote'
        self.reject('IM_HISTORY_CHANGED', [DEVICE, EMPLOYEE])

    def test_unreadable_history_after_departure_fails(self):
        self.peer.mode = 'hidden_history'
        self.reject('IM_READ_UNAVAILABLE', [DEVICE, EMPLOYEE])


@unittest.skipUnless(sys.platform == 'linux' and os.geteuid() == 0, 'Linux root file/lock fixture')
class ProvisioningTest(unittest.TestCase):
    def setUp(self):
        # Synthetic files in Linux tmpfs only, never target registration/credentials.
        tmp = tempfile.TemporaryDirectory(dir='/dev/shm')
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.key = 'a' * 64
        self.lock = self.base / f'workspace-{WORKSPACE}.im-retire.lock'
        self.manage = self.base / (self.key + '.im-manage')
        self.member = self.base / (self.key + '.im-member')
        for path, data in ((self.lock, ''), (self.manage, MANAGEMENT), (self.member, READER + '\n')):
            path.write_text(data, encoding='ascii')
            path.chmod(stat.S_IRUSR | stat.S_IWUSR)

        @contextmanager
        def pinned(base):
            self.assertEqual(base, self.base)
            fd = os.open(base, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            try:
                yield fd
            finally:
                os.close(fd)

        for name, value in (('_private_network', lambda: None), ('_directory', pinned)):
            context = patch.object(im, name, value)
            context.start()
            self.addCleanup(context.stop)

    def provisioned(self):
        return im._provisioned(self.base, self.key, WORKSPACE)

    def deny(self, code):
        with self.assertRaisesRegex(im.DepartureError, f'^{code}$'):
            with self.provisioned():
                self.fail('unprovisioned fixture was admitted')

    def test_workspace_lock_contends_and_releases(self):
        with self.provisioned() as pair:
            self.assertTrue(pair == (MANAGEMENT, READER))
            self.deny('IM_WORKSPACE_BUSY')
        with self.provisioned() as pair:
            self.assertTrue(pair == (MANAGEMENT, READER))

    def test_missing_lock_does_not_open_credentials(self):
        self.lock.unlink()
        with patch.object(im, '_session', side_effect=AssertionError('credential was opened')):
            self.deny('IM_PROVISIONING')

    def test_insecure_file_and_links_rejected(self):
        self.manage.chmod(0o640)
        self.deny('IM_PROVISIONING')
        self.manage.chmod(0o600)
        alias = self.base / 'fixture-alias'
        os.link(self.manage, alias)
        self.deny('IM_PROVISIONING')
        self.manage.unlink()
        self.manage.symlink_to(alias)
        self.deny('IM_PROVISIONING')


if __name__ == '__main__':
    unittest.main()
