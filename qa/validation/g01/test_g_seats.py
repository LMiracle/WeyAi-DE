"""Offline G-01 contracts; no browser, sandbox launch, IM or provider."""
from copy import deepcopy
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import g_seats as seats
from g_seats import FINANCE, SALES, _policy, _seat, _session

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location('turn', ROOT/'de-client/group/g01-turn.py')
TURN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TURN)


def seat(employee):
    return dict(org='A', employee=employee, group='shared-group',
                dm='sales-dm' if employee == SALES else None, human='A-backup',
                employees=[dict(id=SALES, aliases=['销售']), dict(id=FINANCE, aliases=['财务'])],
                instance='fixture-'+employee)


class SeatContract(unittest.TestCase):
    def test_allowlist_is_only_finance_group(self):
        sales, finance = seat(SALES), seat(FINANCE)
        self.assertEqual(_policy(_seat(SALES, sales)), {})
        policy = _policy(_seat(FINANCE, finance))
        binding = policy['binding.json']
        self.assertEqual(binding['session_id'], _session('A', FINANCE, 'shared-group'))
        self.assertNotEqual(binding['session_id'], _session('A', SALES, 'shared-group'))
        self.assertNotEqual(binding['session_id'], _session('A', FINANCE, 'sales-dm'))
        self.assertEqual(set(binding)-{'session_id'}, {'org_id','employee_id','instance_id'})
        grant = policy['grants.json']
        self.assertEqual({k: binding[k] for k in binding if k != 'session_id'},
                         {k: grant[k] for k in binding if k != 'session_id'})
        self.assertEqual((grant['datasets'], grant['week_start'], grant['utc_offset'], grant['enabled']),
                         (['weekly-sales'], '2026-11-30', '+08:00', True))

    def test_strict_seat_shape(self):
        valid = seat(SALES)
        self.assertIsNot(_seat(SALES, valid), valid)
        for bad in (dict(valid, token='unused'), dict(valid, employee=FINANCE),
                    dict(valid, instance='../other'), dict(valid, dm=valid['group']),
                    dict(valid, org='B'), dict(valid, employees=valid['employees'][:1])):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'G01_SEAT'):
                _seat(SALES, bad)

    def test_layout_projects_only_the_exact_installed_runtime_and_legacy_engine(self):
        with TemporaryDirectory() as tmp, patch.object(seats.os, 'chown', create=True) as chown:
            root = Path(tmp).resolve()
            node = root/'node-sample'
            node.write_bytes(b'node fixture')
            worker = root/'node-worker.mjs'
            worker.write_bytes(b'// fixture worker source\n')
            installed = {'active/'+k: sha256(k.encode()).hexdigest() for k in
                         (seats.EXE, seats.NATIVE, seats.SYSTEM)}
            installed['app/engine.py'] = sha256(b'legacy fixture').hexdigest()
            app = dict(seats.APP, **{'g01-device.mjs': str(worker)})
            for employee in (SALES, FINANCE):
                cfg = seat(employee)
                slot = root/employee
                slot.mkdir()
                with patch.object(seats, 'NODE', node), patch.object(seats, 'APP', app):
                    mounts, hashes = seats._layout(slot, cfg, 24561, installed)
                self.assertEqual(set(p.relative_to(slot/'runtime').as_posix()
                                     for p in (slot/'runtime').rglob('*') if p.is_file()), set(installed))
                self.assertEqual({name: mounts[seats.w.STORE/'current'/name] for name in installed},
                                 {name: seats.IMAGE+'/'+name for name in installed})
                self.assertEqual({name: hashes[seats.IMAGE+'/'+name] for name in installed}, installed)
                self.assertNotIn(seats.w.STORE/'current', mounts)
                self.assertEqual(json.loads((slot/'cfg/seat.json').read_bytes()), cfg)
                self.assertEqual(json.loads((slot/'provider/provider.json').read_bytes()), {'port':24561})
                self.assertEqual({p.name for p in (slot/'data').iterdir()},
                                 set(seats.DATA) if employee == FINANCE else set())
                self.assertEqual({p.name for p in (slot/'deployment').iterdir()}, set(_policy(cfg)))
                command = seats._command(slot, cfg, mounts, hashes)
                compile(seats._PROBE, '<sandbox pre-exec probe>', 'exec')
                self.assertIn('--reuid='+str(seats.UID[employee]), command)
                self.assertIn('--unshare-pid', command)
                self.assertEqual(command[command.index(str(slot/'state')) - 1:][:3],
                                 ['--bind', str(slot/'state'), '/state'])
                # The probe event goes through A02's bounded JSON reader.
                event = dict(event='sandbox', uid=seats.UID[employee], readback_sha256=hashes,
                             ns={k:k+':[4026532272]' for k in ('mnt','pid','net')})
                self.assertLessEqual(len(json.dumps(event).encode())+1, 4096)
            self.assertEqual([call.args[1] for call in chown.call_args_list],
                             [seats.UID[SALES]]*2 + [seats.UID[FINANCE]]*2)

    def test_start_admits_actual_readback_before_one_stdin_frame_and_redacts_inventory(self):
        cfg = seat(SALES)
        ns = {'mnt':'mnt:worker', 'pid':'pid:worker', 'net':'net:fixture'}
        expected = {'/cfg/seat.json':'hash1','/turn-config/provider.json':'hash2'}
        probe = dict(event='sandbox', uid=seats.UID[SALES], ns=ns, readback_sha256=expected)
        ready = dict(event='ready', employee=SALES, computer='comp-synthetic')
        process = MagicMock()
        process.__enter__.return_value = process
        process.poll.return_value = None
        with patch.multiple(seats, _ACTIVE={}, _LAST={}), patch.object(seats, '_scope'), \
             patch.object(seats, '_installed', return_value=('sales-provenance',{})), \
             patch.object(seats, 'TemporaryDirectory', return_value=MagicMock()), \
             patch.object(seats, '_layout', return_value=({},expected)), \
             patch.object(seats, '_command', return_value=['sandbox-command']), \
             patch.object(seats.sp, 'Popen', return_value=process) as spawn, \
             patch.object(seats.os, 'readlink', side_effect=['mnt:fixture', 'pid:fixture', 'net:fixture']), \
             patch.object(seats.w, 'event', side_effect=[probe,ready]) as event:
            with seats.running(SALES,cfg,23566,'comp-synthetic','synthetic-unit-marker',23567) as (actual, receipt):
                self.assertIs(actual, process)
                self.assertEqual(receipt, ready)
                self.assertEqual(event.call_args_list[0].args, (process,'sandbox',25))
                self.assertNotIn('synthetic-unit-marker', repr(spawn.call_args))
                process.stdin.write.assert_called_once()
                self.assertEqual(json.loads(process.stdin.write.call_args.args[0]),
                                 dict(im='http://127.0.0.1:23566',computer='comp-synthetic',token='synthetic-unit-marker'))
                process.stdin.close.assert_called_once()
                evidence = seats.inventory(cfg)
                self.assertEqual(evidence['origin_sales_release_sha256'], 'sales-provenance')
                self.assertEqual(evidence['source_sha256'], {'/cfg/seat.json':'hash1'})
                self.assertEqual(evidence['readback_sha256'], evidence['source_sha256'])
                self.assertNotIn('synthetic-unit-marker', repr(evidence))
            process.terminate.assert_called_once()
            process.wait.assert_called_once_with(5)


class TurnContract(unittest.TestCase):
    def request(self, cfg, text='请核对本周退款'):
        return dict(room=cfg['dm'] or cfg['group'], text=text, employee=cfg['employee'],
                    org=cfg['org'], instance=cfg['instance'])

    def proof(self, cfg, calls):
        request = self.request(cfg)
        return dict(session=_session('A', cfg['employee'], request['room']), calls=calls,
                    sdk_exit=0, model_requests=1+len(calls))

    def test_wrong_room_identity_and_extra_fields_are_refused_before_engine(self):
        fin = seat(FINANCE)
        good = self.request(fin)
        for bad in (dict(good, room='sales-dm'), dict(good, employee=SALES),
                    dict(good, instance='other'), dict(good, token='unused')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'TURN_SCOPE'):
                TURN._route(fin, bad)
        sales = seat(SALES)
        with self.assertRaisesRegex(ValueError, 'TURN_SCOPE'):
            TURN._route(sales, self.request(sales))  # not a greeting
        self.assertEqual(TURN._route(sales, self.request(sales, '你好')), sales['dm'])

    def test_wire_is_bounded_unique_strict_utf8_json(self):
        for raw in (b'', b'{"employee":"x","employee":"y"}', b'{"x":Infinity}', b'\xff', b' '*33):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                TURN._decode(raw, 32)
        self.assertEqual(TURN._decode('{"text":"你好"}'.encode(), 32), {'text':'你好'})

    def test_native_projection_hash_and_file_order(self):
        fin = seat(FINANCE)
        p = self.proof(fin, [dict(id='call_real:9', result={'华东':{'sales':17,'refunds':2,'net':15}},
                                  is_error=False, data_reads={'refunds.csv':1,'sales.csv':1})])
        out = TURN._project(fin, self.request(fin), '本周退款2元。', p)
        self.assertEqual(out, dict(answer='本周退款2元。', session=p['session'],
                                  calls=[dict(id='call_real:9', result_sha256=TURN._digest(p['calls'][0]['result']),
                                              read_files=['sales.csv','refunds.csv'])],
                                  model_requests=2, sdk_exit=0))
        # Freeze canonical UTF-8 with Unicode keys rather than Python insertion or escape ordering.
        self.assertEqual(TURN._digest({'华东': 2, 'a': 1}),
                         sha256('{"a":1,"华东":2}'.encode()).hexdigest())
        for change in ({'data_reads':{'sales.csv':1}}, {'is_error':True}, {'id': ''}):
            bad = deepcopy(p)
            bad['calls'][0].update(change)
            with self.assertRaisesRegex(ValueError, 'TURN_PROOF'):
                TURN._project(fin, self.request(fin), '回答', bad)

    def test_run_calls_weekly_engine_with_fixed_mounts_and_no_history_or_credentials(self):
        fin = seat(FINANCE)
        request = self.request(fin)
        p = self.proof(fin, [dict(id='call_x', result={'sales':17,'refunds':2,'net':15},
                                  is_error=False, data_reads={'sales.csv':1,'refunds.csv':1})])
        with patch.object(TURN, '_scope', return_value=(fin, 23567)), \
             patch.object(TURN, '_engine') as load, patch.object(TURN, 'TemporaryDirectory') as tmp:
            tmp.return_value.__enter__.return_value = '/state/turn-private'
            load.return_value.answer.return_value = ('回答', p)
            self.assertEqual(TURN._turn(request)['session'], p['session'])
            args, kwargs = load.return_value.answer.call_args
            self.assertEqual((args[0], str(args[1]).replace('\\','/'), args[2], args[4:], kwargs),
                             (TURN.ACTIVE, '/state/turn-private', 'http://127.0.0.1:23567/v1',
                              ('A', FINANCE, 'shared-group', request['text'], []), {}))

    def test_greeting_has_no_tool_and_calls_must_be_native(self):
        sales, fin = seat(SALES), seat(FINANCE)
        p = self.proof(sales, [])
        self.assertEqual(TURN._project(sales, self.request(sales, '你好'), '你好。', p)['calls'], [])
        for cfg, req, proof in ((sales, self.request(sales, '你好'), self.proof(sales,[{}])),
                                (fin, self.request(fin), self.proof(fin, [])),
                                (sales, self.request(sales, '你好'), dict(p, sdk_exit=1)),
                                (sales, self.request(sales, '你好'), dict(p, session='wrong'))):
            with self.assertRaisesRegex(ValueError, 'TURN_PROOF'):
                TURN._project(cfg, req, '回答', proof)


if __name__ == '__main__':
    unittest.main()
