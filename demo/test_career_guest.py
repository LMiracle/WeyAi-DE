"""Run with py -3 -B -X utf8 demo/test_career_guest.py [--wsl].

The opt-in uses only a new CareerSeat. Model completions are literal local
mailbox fixtures; no network provider or existing seat is used.
"""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from career_guest import Career, CareerMailbox, Workspace, checked_paths
from career_seat import CareerSeat

RUN_WSL = '--wsl' in sys.argv
if RUN_WSL:
    sys.argv.remove('--wsl')
CONFIG = {'name': '离职验收同事-A', 'server': 'wsl-local', 'capability': 'intro'}
PROFILE = 'a' * 64
DEVICE = 'comp-owned-42'
CLEAN = ('agent_stopped', 'workspace_removed', 'install_removed', 'device_revoked', 'history_preserved')


class ContractTests(unittest.TestCase):
    def test_unbound_and_wrong_target_cannot_admit_or_seal_mailbox(self):
        box = CareerMailbox()
        guest = Career(Mock(), Mock(), box, 'unused', 'test-owner')
        off = {'op': 'offboard', 'profile': PROFILE, 'device': DEVICE}
        with self.assertRaisesRegex(ValueError, '^DEPARTURE_NOT_BOUND$'):
            guest.handle(off)
        guest.reviewed = {'profile': PROFILE}
        guest.snapshot = lambda: {'device': DEVICE, 'online': True}
        guest.exclusive_binding = Mock(return_value=DEVICE)
        for change in ({'profile': 'b' * 64}, {'device': DEVICE.upper()}, {'employee': 'A-peer'}, {'device': []}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, '^DEPARTURE_(BAD_REQUEST|NOT_BOUND)$'):
                guest.handle({**off, **change})
        guest.exclusive_binding.assert_not_called()
        guest.exclusive_binding.return_value = 'comp-different'
        with self.assertRaisesRegex(ValueError, '^DEPARTURE_NOT_BOUND$'):
            guest.handle(off)
        box.submit({'model': 'local-fixture'})
        self.assertIsNotNone(box.take())
        with self.assertRaisesRegex(ValueError, '^DEPARTURE_NOT_ADMITTED$'):
            guest.handle({'op': 'departure_audit'})

    def test_seal_discards_queued_or_issued_without_releasing_worker_early(self):
        for issued in (False, True):
            with self.subTest(issued=issued):
                box = CareerMailbox()
                token = box.submit({'model': 'local-fixture'})
                if issued:
                    self.assertEqual(box.take()['id'], token)
                got = []
                waiter = threading.Thread(target=lambda: got.append(box.wait(token, 30)), daemon=True)
                waiter.start()
                box.seal()
                self.assertIsNone(box.take())
                self.assertFalse(box.finish(token, {'choices': []}))
                self.assertTrue(waiter.is_alive())
                box.cancel()
                waiter.join(2)
                self.assertFalse(waiter.is_alive())
                self.assertEqual(got, [{'error': 'EMPLOYEE_DEPARTED'}])
                with self.assertRaisesRegex(ValueError, '^EMPLOYEE_DEPARTED$'):
                    box.submit({'model': 'local-fixture'})

    def test_reaps_only_zombie_children_of_private_pid_one_in_worker_namespace(self):
        workspace = Workspace('mnt:[420]', 'pid:[421]', '422')
        with patch.object(Workspace, 'members', return_value={14: ('Z', 1), 15: ('Z', 23), 16: ('S', 1)}), \
                patch('career_guest.os.WNOHANG', 1, create=True), \
                patch('career_guest.os.waitpid') as waitpid:
            workspace.reap_orphans()
        waitpid.assert_called_once_with(14, 1)

    def test_no_cleanup_through_symlink_or_nested_mount(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            owned = root / 'target'
            owned.mkdir()
            self.assertEqual(checked_paths(root, [owned], []), [owned])
            with self.assertRaisesRegex(ValueError, '^DEPARTURE_INSTALL_SCOPE$'):
                checked_paths(root, [root], [])
            with self.assertRaisesRegex(ValueError, '^DEPARTURE_INSTALL_SCOPE$'):
                checked_paths(root, [owned], [owned / 'mount'])
            child = owned / 'child'
            with self.assertRaisesRegex(ValueError, '^DEPARTURE_INSTALL_SCOPE$'):
                checked_paths(root, [child], [owned])
            above = root / 'elsewhere'
            above.mkdir()
            link = root / 'link'
            try:
                link.symlink_to(above, target_is_directory=True)
            except OSError:  # Windows may disable creation outside a dev session.
                return
            with self.assertRaisesRegex(ValueError, '^DEPARTURE_INSTALL_SCOPE$'):
                checked_paths(root, [link / 'child'], [])
            with self.assertRaisesRegex(ValueError, '^DEPARTURE_INSTALL_SCOPE$'):
                checked_paths(root, [link], [])

    def test_partial_failure_locks_writes_and_audit_reobserves(self):
        guest = Career(Mock(), Mock(), CareerMailbox(), 'unused', 'test-owner')
        guest.reviewed = {'profile': PROFILE}
        guest.snapshot = lambda: {'device': DEVICE, 'online': True}
        guest.exclusive_binding = Mock(return_value=DEVICE)
        guest._retire = Mock(side_effect=ValueError('DEPARTURE_INSTALL_SCOPE'))
        facts = dict.fromkeys(CLEAN, False)
        guest._observe = Mock(side_effect=[facts, {**facts, 'device_revoked': True}, facts])
        r = guest.handle({'op': 'offboard', 'profile': PROFILE, 'device': DEVICE})
        self.assertEqual(r['error'], 'DEPARTURE_INSTALL_SCOPE')
        self.assertEqual({k: r[k] for k in CLEAN}, facts)
        readonly = guest.handle(dict(op='native_web', action='rest', method='POST', target='/api/conversations/direct', body={'otherId': 'A-sales'}))
        self.assertEqual(readonly, {'status': 410, 'body': {'error': 'EMPLOYEE_DEPARTED'}})
        self.assertIsNone(guest.handle({'op': 'model_take'}))
        self.assertFalse(guest.handle({'op': 'model_finish', 'id': 'x', 'result': {}}))
        with self.assertRaisesRegex(ValueError, '^EMPLOYEE_DEPARTED$'):
            guest.handle({'op': 'review', 'config': CONFIG})
        self.assertIs(guest.handle({'op': 'departure_audit'})['device_revoked'], True)
        self.assertIs(guest.handle({'op': 'offboard', 'profile': PROFILE, 'device': DEVICE})['device_revoked'], False)
        guest._retire.assert_called_once()


@unittest.skipUnless(RUN_WSL, 'requires --wsl for a fresh dedicated guest')
class RealSeatTests(unittest.TestCase):
    def test_live_dm_then_offboard_in_flight_without_destroying_im(self):
        seat = CareerSeat()
        try:
            seat.boot()

            def call(op, **fields):
                answer = seat.call({'op': op, **fields})
                self.assertIs(answer.get('ok'), True, answer)
                return answer['data']

            def rest(path, method='GET', body=None):
                return call('native_web', action='rest', method=method, target=path, body=body)

            def get(path):
                reply = rest(path)
                self.assertEqual(reply['status'], 200, reply)
                return reply['body']

            def await_fact(read, predicate=bool):
                until = time.monotonic() + 25
                while time.monotonic() < until:
                    value = read()
                    if predicate(value):
                        return value
                    time.sleep(.15)
                self.fail('timed out waiting for local fixture')

            def send(path, body):
                reply = rest(path, 'POST', {'body': body})
                self.assertEqual(reply['status'], 202, reply)
                return reply['body']['id']

            def member():
                return next(p for p in get('/api/participants') if p['id'] == 'A-sales')

            initial_me = get('/api/auth/me')
            self.assertEqual([(x['id'], x['role']) for x in initial_me['companies']], [('A', 'member')])
            self.assertIsNone(member()['departedAt'])
            self.assertFalse(seat.call({'op': 'departure_audit'})['ok'])
            seals = call('review', config=CONFIG)
            active = call('deploy', **seals)
            audit = call('audit')
            self.assertIs(audit['ssh_verified'], True)
            self.assertIs(active['online'], True)
            self.assertEqual(audit['display_name'], CONFIG['name'])
            self.assertEqual(audit['binding'], dict(org='A', employee='A-sales', device=active['device'], heartbeat=True))
            self.assertIsNone(call('model_take'))
            request = dict(profile=seals['profile'], device=active['device'])
            for change in ({'profile': 'f' * 64}, {'device': active['device'] + '-typo'}):
                self.assertEqual(seat.call({'op': 'offboard', **(request | change)}), {'ok': False, 'error': 'DEPARTURE_NOT_BOUND'})
            self.assertIs(call('audit')['worker']['online'], True)
            room, = [r['id'] for r in get('/api/conversations') if r['kind'] == 'direct']
            path = '/api/conversations/' + room + '/messages'
            first = send(path, '本地验收：请回复测试代号青禾七号。')
            job = await_fact(lambda: call('model_take'))
            self.assertEqual(job['origin'], {'room': room, 'id': first})
            self.assertNotIn('CAREER_ORIGIN', json.dumps(job['body']))
            self.assertIn('青禾七号', json.dumps(job['body'], ensure_ascii=False))
            self.assertIs(call('model_finish', id=job['id'], result={'choices': [
                {'message': {'role': 'assistant', 'content': '青禾七号'}, 'finish_reason': 'stop'}]}), True)
            rows = await_fact(lambda: get(path), lambda x: len(x) == 2)
            self.assertEqual((rows[1]['authorId'], rows[1]['body'], rows[1]['quotedMessageId']), ('A-sales', '青禾七号', first))
            blocked = send(path, '本地验收：离职期间不得完成这一回合。')
            pending = await_fact(lambda: call('model_take'))
            self.assertEqual(pending['origin'], {'room': room, 'id': blocked})
            self.assertNotEqual(job['id'], pending['id'])
            before = get(path)
            self.assertEqual([r['id'] for r in before], [first, rows[1]['id'], blocked])

            result = call('offboard', **request)
            readback = call('departure_audit')
            for x in (result, readback):
                self.assertEqual({k: x[k] for k in ('profile', 'device')}, request)
                self.assertEqual((x['org'], x['employee']), ('A', 'A-sales'))
                for key in CLEAN:
                    self.assertIs(x[key], True, x)
                self.assertEqual(x['history_room'], room)
                self.assertEqual(x['history_counts']['own_dm'], 3)
                self.assertEqual(x['workspace']['filesystem'], 'tmpfs')
                self.assertTrue(x['installation_paths'])
            self.assertTrue(member()['departedAt'])
            self.assertEqual(member()['name'], CONFIG['name'])
            self.assertEqual(get('/api/auth/me')['companies'], initial_me['companies'])
            self.assertEqual(rest(path, 'POST', {'body': '离职后不得写入'}), {'status': 410, 'body': {'error': 'EMPLOYEE_DEPARTED'}})
            self.assertEqual(rest('/api/conversations/direct', 'POST', {'otherId': 'A-sales'})['status'], 410)
            self.assertIs(call('model_finish', id=pending['id'], result={'choices': []}), False)
            self.assertIsNone(call('model_take'))
            self.assertEqual(get(path), before)
            self.assertEqual(call('offboard', **request), call('departure_audit'))
            print('DEPARTURE VERIFIED', json.dumps(readback, ensure_ascii=True), flush=True)
        finally:
            seat.close()
            self.assertTrue(seat.cleaned)
            print('CLEANUP VERIFIED', seat.unit, flush=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
