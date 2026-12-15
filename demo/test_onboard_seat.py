"""Contracts: py -3 -B -X utf8 demo/test_onboard_seat.py
Real seat (no sends or model requests): append --wsl.
"""
import re
import sys
import unittest

from onboard_guest import validate_config, profile_bytes
from onboard_seat import OnboardSeat


CONFIG = {'name': '销售 同事-A_7', 'server': 'wsl-local', 'capability': 'intro'}
RUN_WSL = '--wsl' in sys.argv
if RUN_WSL:
    sys.argv.remove('--wsl')


class ContractTests(unittest.TestCase):
    def test_exact_config_and_name_boundaries(self):
        self.assertEqual(validate_config(CONFIG), CONFIG)
        for name in ('A', '张' * 24, '𠮷-9', '_A-'):
            self.assertEqual(validate_config({**CONFIG, 'name': name})['name'], name)
        for name in ('', ' ', ' A', '张 ', 'A\n', 'A\tB', 'A/张', '🙂', 'é', '张' * 25, 1):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, '^BAD_CONFIG$'):
                validate_config({**CONFIG, 'name': name})
        for config in (None, [], {'name': 'A'}, {**CONFIG, 'owner': 'A-peer'},
                       {**CONFIG, 'server': 'remote'}, {**CONFIG, 'capability': 'all'}):
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, '^BAD_CONFIG$'):
                validate_config(config)

    def test_profile_is_canonical_and_binds_config_and_both_digests(self):
        base, live = 'a' * 64, 'b' * 64
        baseline = profile_bytes(CONFIG, base, live)
        self.assertEqual(profile_bytes(dict(reversed(list(CONFIG.items()))), base, live), baseline)
        for config, b, l in (({**CONFIG, 'name': '新昵称'}, base, live),
                             ({**CONFIG, 'capability': 'weekly'}, base, live),
                             (CONFIG, 'c' * 64, live), (CONFIG, base, 'c' * 64)):
            self.assertNotEqual(profile_bytes(config, b, l), baseline)


@unittest.skipUnless(RUN_WSL, 'enable disposable WSL smoke with --wsl')
class RealSeatTests(unittest.TestCase):
    def test_deploy_verify_real_cumora_and_cleanup_without_model_requests(self):
        seat = OnboardSeat()
        try:
            seat.boot()

            def call(op, **fields):
                answer = seat.call({'op': op, **fields})
                self.assertIs(answer.get('ok'), True, answer.get('error'))
                return answer['data']

            def rest(path):
                data = call('native_web', action='rest', method='GET', target=path, body=None)
                self.assertEqual(data['status'], 200)
                return data['body']

            def named(rows, id_):
                match = [row for row in rows if row['id'] == id_]
                self.assertEqual(len(match), 1)
                return match[0]

            pre = named(rest('/api/participants'), 'A-sales')
            self.assertNotEqual(pre['name'], CONFIG['name'])
            self.assertEqual(pre['kind'], 'agent')
            me = rest('/api/auth/me')
            self.assertEqual(me['user']['id'], 'A-backup')
            self.assertEqual([(x['id'], x['role']) for x in me['companies']], [('A', 'member')])
            rooms = [room for room in rest('/api/conversations') if room['kind'] == 'direct']
            self.assertEqual(len(rooms), 1)
            room = rooms[0]['id']
            self.assertEqual(rooms[0]['title'], pre['name'])
            self.assertEqual(seat.call({'op': 'audit'}), {'ok': False, 'error': 'OFFLINE'})
            first = call('review', config={**CONFIG, 'capability': 'weekly'})
            reviewed = call('review', config=CONFIG)
            self.assertEqual(set(reviewed), {'base', 'live', 'profile'})
            self.assertTrue(all(re.fullmatch(r'[a-f0-9]{64}', v) for v in reviewed.values()))
            self.assertEqual({k: first[k] for k in ('base', 'live')}, {k: reviewed[k] for k in ('base', 'live')})
            self.assertNotEqual(first['profile'], reviewed['profile'])
            with self.subTest(refusal='stale review'):
                self.assertEqual(seat.call({'op': 'deploy', **first}), {'ok': False, 'error': 'APPROVAL_REQUIRED'})
            with self.subTest(refusal='forged release'):
                self.assertEqual(seat.call({'op': 'deploy', **{**reviewed, 'live': 'f' * 64}}),
                                 {'ok': False, 'error': 'APPROVAL_REQUIRED'})
            self.assertEqual(named(rest('/api/participants'), 'A-sales')['name'], pre['name'])
            self.assertIsNone(call('model_take'))
            self.assertIs(call('model_finish', id='0' * 32, result={'error': 'NO_JOB'}), False)

            deploy = call('deploy', **reviewed)
            self.assertIs(deploy['online'], True)
            self.assertIs(deploy['account_preseeded'], True)
            self.assertEqual(seat.call({'op': 'deploy', **reviewed}), {'ok': False, 'error': 'APPROVAL_REQUIRED'})
            audit = call('audit')
            self.assertEqual({k: audit[k] for k in reviewed}, reviewed)
            self.assertEqual(audit['config'], CONFIG)
            self.assertEqual(audit['display_name'], CONFIG['name'])
            self.assertIs(audit['ssh_verified'], True)
            self.assertIs(audit['worker']['online'], True)
            self.assertEqual(audit['binding'], {'org': 'A', 'employee': 'A-sales', 'device': deploy['device'], 'heartbeat': True})
            self.assertEqual(audit['rows'], [])
            self.assertEqual(named(rest('/api/participants'), 'A-sales')['name'], CONFIG['name'])
            self.assertEqual(named(rest('/api/conversations'), room)['title'], CONFIG['name'])
            self.assertEqual(rest('/api/conversations/' + room + '/messages'), [])
            sid = '1' * 32
            self.assertEqual(call('native_web', action='ws_open', sid=sid), {'status': 101})
            self.assertEqual(call('native_web', action='ws_poll', sid=sid)['status'], 200)
            self.assertEqual(call('native_web', action='ws_close', sid=sid), {'status': 200})
            self.assertIsNone(call('model_take'))
            self.assertEqual((audit['worker']['turns'], audit['worker']['tool_calls']), (0, 0))
            print('PASS real SSH receipt, installed profile, Cumora member and DM name, no sends:',
                  audit['display_name'], audit['binding']['employee'], flush=True)
        finally:
            seat.close()
        self.assertTrue(seat.cleaned)
        print('CLEANUP VERIFIED', seat.unit, flush=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
