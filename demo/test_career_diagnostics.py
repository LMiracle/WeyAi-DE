"""Career diagnostics through native-readback fixtures and owned loopback only."""
from contextlib import ExitStack, closing
import hashlib
import http.client
import importlib.util
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import career_employee as worker
from career_guest import Career, CareerMailbox
import free_chat as f
import live_relay
from test_free_chat import ROOM, Seat, answer, body, rest


SOURCE = Path(__file__).resolve().parents[1] / 'de-client/weekly-addon/weekly_engine.py'
SPEC = importlib.util.spec_from_file_location('career_weekly_engine_fixture', SOURCE)
engine = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(engine)


def digest(mid):
    return hashlib.sha256(f'{ROOM}:{mid}'.encode('ascii')).hexdigest()


class NativeDesk(Seat):
    def authorized(self, room, owner):
        return (room, owner) == (ROOM, worker.OWNER)

    def verified(self, room, mid):
        return next((SimpleNamespace(author=r['author'], text=r['body']) for r in self.rows
                     if (r['room'], r['id']) == (room, mid)), None)

    def post(self, room, text, quote):
        self.row('m-reply-' + quote, worker.EMPLOYEE, text, quote, room)


class CareerDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.ledger = self.root / 'requests.sqlite'

    def read_failures(self):
        with closing(sqlite3.connect(self.ledger.as_uri() + '?mode=ro', uri=True)) as db:
            tables = {r[0] for r in db.execute('SELECT name FROM sqlite_master')}
            return (db.execute('SELECT digest,code FROM free_failures ORDER BY digest').fetchall()
                    if 'free_failures' in tables else [])

    def test_safe_local_layers_do_not_treat_unproven_code_as_quota(self):
        mid = 'm-fixture-diagnostic'
        backend = SimpleNamespace(EngineError=engine.EngineError, answer=Mock())
        turn = worker.DshTurn(backend, self.root, self.root, 'not-used', ROOM, 'fixture-private-session')
        for cause, expected in ((engine.EngineError('MODEL_HTTP'), '模型通信'),
                                (engine.EngineError('SDK_TIMEOUT'), '超时'),
                                (engine.EngineError('SDK_RPC'), '本地助手'),
                                (engine.EngineError('MODEL_BUDGET'), '原因未确认'),
                                (engine.EngineError('FIXTURE_BEARER_PRIVATE'), '原因未确认'),
                                (OSError('fixture path bearer'), '原因未确认')):
            with self.subTest(cause=type(cause), expected=expected):
                backend.answer.reset_mock(side_effect=True)
                backend.answer.side_effect = cause
                outcome = turn('fixture private question', mid)
                self.assertEqual((outcome.kind, outcome.model_requests, outcome.tool), ('unavailable', 0, None))
                self.assertIn(expected, outcome.reply)
                self.assertIn('未自动重试', outcome.reply)
                self.assertTrue(outcome.reply.endswith('诊断编号：' + digest(mid)))
                for forbidden in ('额度', 'fixture', 'BEARER', 'MODEL_', 'SDK_'):
                    self.assertNotIn(forbidden, outcome.reply)
                backend.answer.assert_called_once()

        backend.answer.side_effect = None
        backend.answer.return_value = ('unverified reply', dict(session='other', sdk_exit=0, finish='completed'))
        outcome = turn('fixture private question', mid)
        self.assertEqual((outcome.kind, outcome.model_requests, outcome.tool), ('unavailable', 0, None))
        self.assertIn('校验', outcome.reply)
        self.assertNotIn('unverified reply', outcome.reply)
        self.assertTrue(outcome.reply.endswith('诊断编号：' + digest(mid)))

    def test_mailbox_http_loses_relay_code_but_quoted_reply_joins_read_only_ledger(self):
        server_codes, finishes, posted = [], [], []
        native = NativeDesk()
        box = CareerMailbox()
        stack = self.enterContext(ExitStack())
        guest = Career(SimpleNamespace(rooms={worker.OWNER: ROOM}), stack, box, None, None)

        def bridge(msg):
            if msg['op'] == 'model_finish':
                finishes.append(msg)
            return dict(ok=True, data=guest.handle(msg))

        def post(path, key, raw, deadline, cancelled):
            posted.append(json.loads(raw))
            if len(posted) == 1:
                raise f.model.ProviderError('MODEL_HTTP')
            return answer('fixture successful reply')

        # Execute the pinned engine's actual HTTP guard; replace only the installed
        # Linux SDK runtime with an owned HTTP caller using the same validated shape.
        def run(_active, home, port, persona, org, employee, room, text, history):
            self.assertEqual(history, ())
            exchange = engine._Exchange(home, persona, text, history)
            request = dict(model='deployment-chat', stream=True, tools=[engine.TOOL], messages=[
                dict(role='system', content=persona), dict(role='user', content=text)])
            with engine._guard(port, exchange, time.monotonic() + 5) as url:
                with closing(http.client.HTTPConnection('127.0.0.1', worker.port_of(worker.MODEL_BASE, url), timeout=6)) as conn:
                    conn.request('POST', '/v1/chat/completions', json.dumps(request), {'Authorization': 'None'})
                    response = conn.getresponse()
                    server_codes.append(response.status)
                    response.read()
            if exchange.error:
                raise engine.EngineError(exchange.error)
            return exchange.reply, dict(session='fixture-session', sdk_exit=0, finish='completed', calls=[], model_requests=1)

        question, next_question = 'fixture private first question', 'fixture private next question'
        provider = f.FreeProvider(self.root, self.ledger, 'weekly')
        web = f.FreeWeb(native, provider)
        pump = f.FreePump(SimpleNamespace(call=bridge), provider)
        frames = []
        with (patch.object(live_relay, 'employee_socket', return_value=True),
              patch.object(engine, '_run', side_effect=run),
              patch.object(f.model, '_config', return_value=('/fixture', 'fixture-private-bearer')),
              patch.object(f.model, '_post', side_effect=post), live_relay.listener(box) as url):
            desk = worker.Desk(native, ROOM, worker.DshTurn(engine, self.root, self.root, url, ROOM, 'fixture-session'),
                               lambda event, **fields: frames.append(dict(event=event, **fields)))
            relay = threading.Thread(target=pump.run, daemon=True)
            relay.start()
            try:
                first = web.call(rest('POST', body=dict(body=question)))['data']
                self.assertEqual(first['status'], 202)
                mid = first['body']['id']
                desk.receive(ROOM, mid)
                desk.receive(ROOM, mid)  # duplicate wake cannot run or post twice
                quoted = [r for r in native.rows if r['quote'] == mid]
                self.assertEqual(len(quoted), 1)
                failure_reply = quoted[0]['body']
                second = web.call(rest('POST', body=dict(body=next_question)))['data']
                self.assertEqual(second['status'], 202)
                desk.receive(ROOM, second['body']['id'])
            finally:
                pump.stop.set()
                relay.join(4)
            self.assertFalse(relay.is_alive())
        self.assertIsNone(pump.error)
        self.assertEqual(server_codes, [403, 200])
        self.assertEqual(frames, [dict(event='turn', outcome='unavailable', model_requests=0),
                                  dict(event='turn', outcome='answered', model_requests=1)])
        self.assertEqual([set(r) for r in finishes], [{'op', 'id', 'result'}] * 2)
        self.assertEqual(finishes[0]['result'], {})
        self.assertEqual(pump.events[0], {'stage': 'refused', 'reason': 'MODEL_HTTP'})
        self.assertEqual(len(posted), provider.attempts())
        self.assertEqual(len(posted), 2)
        self.assertEqual(len(posted[1]['messages']), 2)
        self.assertEqual(posted[1]['messages'][-1]['content'], next_question)
        with self.subTest('local guard gives a bounded hint, not a relay cause'):
            self.assertIn('模型通信', failure_reply)
            self.assertNotIn('额度', failure_reply)
            self.assertNotIn('MODEL_HTTP', failure_reply)
            self.assertTrue(failure_reply.endswith('诊断编号：' + digest(mid)))
        with self.subTest('failure code is on disk and joined by the same ID'):
            self.assertEqual(self.read_failures(), [(digest(mid), 'MODEL_HTTP')])
        with closing(sqlite3.connect(self.ledger)) as db:
            dump = '\n'.join(db.iterdump())
        for private in (ROOM, mid, question, next_question, 'fixture-private-bearer', failure_reply):
            self.assertNotIn(private, dump)

    def test_unknown_relay_exception_code_is_redacted_even_with_lost_ack(self):
        native = NativeDesk()
        p = f.FreeProvider(self.root, self.ledger, 'intro')
        text = 'local fixture text'
        mid = f.FreeWeb(native, p).call(rest('POST', body={'body': text}))['data']['body']['id']
        job = {'id': 'fixture-job', 'origin': {'room': ROOM, 'id': mid},
               'body': {k: v for k, v in body(mid, text).items() if k != 'origin'}}
        finish = []

        def call(msg):
            if msg['op'] == 'model_take':
                return {'ok': True, 'data': job}
            finish.append(msg)
            pump.stop.set()
            return {'ok': True, 'data': False}

        pump = f.FreePump(SimpleNamespace(call=call), p)
        with (patch.object(f.model, '_config', return_value=('/fixture', 'fixture-private-bearer')),
              patch.object(f.model, '_post', side_effect=f.model.ProviderError('PRIVATE_EXCEPTION_BEARER')) as post):
            pump.run()
        post.assert_called_once()
        self.assertIsNone(pump.error)
        self.assertEqual(pump.events, [])  # legacy events still require an ACK
        self.assertEqual(finish, [dict(op='model_finish', id='fixture-job', result={})])
        self.assertEqual(self.read_failures(), [(digest(mid), 'MODEL_REFUSED')])
        self.assertNotIn(b'PRIVATE_EXCEPTION_BEARER', self.ledger.read_bytes())

    def test_successful_model_output_without_mailbox_ack_has_channel_diagnostic(self):
        native = NativeDesk()
        p = f.FreeProvider(self.root, self.ledger, 'intro')
        text = 'local fixture text'
        mid = f.FreeWeb(native, p).call(rest('POST', body={'body': text}))['data']['body']['id']
        job = {'id': 'fixture-job', 'origin': {'room': ROOM, 'id': mid},
               'body': {k: v for k, v in body(mid, text).items() if k != 'origin'}}
        finished = []

        def call(msg):
            if msg['op'] == 'model_take':
                return {'ok': True, 'data': job}
            finished.append(msg)
            pump.stop.set()
            raise OSError('fixture sensitive channel exception')

        pump = f.FreePump(SimpleNamespace(call=call), p)
        with (patch.object(f.model, '_config', return_value=('/fixture', 'fixture-private-bearer')),
              patch.object(f.model, '_post', return_value=answer('unpublished fixture answer')) as post):
            pump.run()
        post.assert_called_once()
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0]['result']['choices'][0]['message']['content'], 'unpublished fixture answer')
        self.assertEqual(pump.events, [])
        self.assertEqual(pump.error, 'MODEL_CHANNEL_CLOSED')
        self.assertEqual(self.read_failures(), [(digest(mid), 'MODEL_CHANNEL_CLOSED')])
        self.assertNotIn(b'fixture sensitive channel exception', self.ledger.read_bytes())

    def test_career_classifies_only_observed_http_status_without_reading_error_body(self):
        native = NativeDesk()
        p = f.FreeProvider(self.root, self.ledger, 'intro')
        web = f.FreeWeb(native, p)
        seen = []
        for status, code in ((401, 'MODEL_HTTP_401'), (402, 'MODEL_HTTP_402'), (403, 'MODEL_HTTP_403'),
                             (429, 'MODEL_HTTP_429'), (502, 'MODEL_HTTP_5XX'), (422, 'MODEL_HTTP')):
            with self.subTest(status=status):
                peer = Mock(status=status, reason='fixture sensitive reason')

                text = 'fixture private question'
                admitted = web.call(rest('POST', body={'body': text}))['data']
                self.assertEqual(admitted['status'], 202)
                mid = admitted['body']['id']
                job = {'id': 'fixture-job', 'origin': {'room': ROOM, 'id': mid},
                       'body': {k: v for k, v in body(mid, text).items() if k != 'origin'}}

                def call(msg):
                    if msg['op'] == 'model_take':
                        return {'ok': True, 'data': job}
                    self.assertEqual(msg, dict(op='model_finish', id='fixture-job', result={}))
                    pump.stop.set()
                    return {'ok': True, 'data': True}

                pump = f.FreePump(SimpleNamespace(call=call), p)
                with (socket.socket() as sock,
                      patch.object(f.model, '_config', return_value=('/fixture', 'fixture-private-bearer')),
                      patch.object(http.client, 'HTTPSConnection') as dialer):
                    dialer.return_value.sock = sock
                    dialer.return_value.getresponse.return_value = peer
                    pump.run()
                self.assertIsNone(pump.error)
                self.assertEqual(pump.events, [dict(stage='refused', reason='MODEL_HTTP')])
                dialer.assert_called_once()
                dialer.return_value.request.assert_called_once()
                peer.read.assert_not_called()
                peer.getheader.assert_not_called()
                seen.append((digest(mid), code))
                # Release the failed turn through the existing native readback; it is not context.
                native.post(ROOM, 'fixture safe failure reply', mid)
                self.assertEqual(dict(self.read_failures()).get(digest(mid)), code)
        self.assertEqual(self.read_failures(), sorted(seen))

    def test_legacy_bound_ledger_is_not_reopened_but_revoked_ledger_can_migrate(self):
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.executescript('''CREATE TABLE free_state(id INTEGER PRIMARY KEY, revoked INTEGER, capability TEXT);
                INSERT INTO free_state VALUES (1,0,'intro');
                CREATE TABLE free_origins(digest TEXT PRIMARY KEY NOT NULL);
                CREATE TABLE free_attempts(digest TEXT NOT NULL,step INTEGER NOT NULL,PRIMARY KEY(digest,step));''')
            db.execute('INSERT INTO free_origins VALUES (?)', (digest('m-old'),))
            db.execute('INSERT INTO free_attempts VALUES (?,1)', (digest('m-old'),))
        with self.assertRaisesRegex(f.model.ProviderError, '^FREE_LEDGER_BOUND$'):
            f.FreeProvider(self.root, self.ledger, 'intro')
        with closing(sqlite3.connect(self.ledger)) as db, db:
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='free_failures'").fetchone())
            db.execute('UPDATE free_state SET revoked=1 WHERE id=1')
        p = f.FreeProvider(self.root, self.ledger, 'intro')
        self.assertTrue(p.revoked)
        self.assertEqual(p.attempts(), 1)
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE name='free_failures'").fetchone(),
                             ('free_failures',))
        self.assertEqual(self.read_failures(), [])


if __name__ == '__main__':
    unittest.main()
