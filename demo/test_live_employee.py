"""Contract of the live DM desk, including scope and non-retry."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import employee
import live_employee as live
import live_worker as worker


class FakeIM:
    def __init__(self):
        self.room = 'owner-dm'
        self.msg = employee.Message('original', 'A-backup', '  请回答合成问题。\n第二行。  ', None)
        self.posts = []
        self.auth = True

    def authorized(self, room, who):
        return self.auth and room == self.room and who == 'A-backup'

    def verified(self, room, mid):
        if (room, mid) == (self.room, self.msg.mid):
            return self.msg

    def post(self, room, text, mid):
        self.posts.append((room, text, mid))
        return 'reply'


class DeskTests(unittest.TestCase):
    def setUp(self):
        self.im = FakeIM()
        self.events, self.calls = [], []
        self.out = live.Outcome('可以提供演示汇总。\n第二行：原样引用。', 'answered', 1)

    def desk(self, after=None):
        def answer(text):
            self.calls.append(text)
            if after:
                after()
            return self.out
        return live.Desk(self.im, self.im.room, answer, lambda *args, **kwargs: self.events.append((args, kwargs)))

    def test_exact_question_and_quote_once(self):
        desk = self.desk()
        desk.receive('peer-dm', self.im.msg.mid)
        desk.receive(self.im.room, self.im.msg.mid)
        desk.receive(self.im.room, self.im.msg.mid)
        self.assertEqual(self.calls, [self.im.msg.text])
        self.assertEqual(self.im.posts, [(self.im.room, self.out.reply, self.im.msg.mid)])
        self.assertEqual(self.events, [(('turn',), {'outcome': 'answered', 'model_requests': 1})])

    def test_other_author_or_unverified_input_never_reaches_dsh(self):
        desk = self.desk()
        self.im.msg = replace(self.im.msg, author='A-peer')
        desk.receive(self.im.room, self.im.msg.mid)
        desk.receive(self.im.room, 'unknown')
        self.assertFalse(self.calls or self.im.posts or self.events)

    def test_authority_change_after_turn_does_not_post(self):
        desk = self.desk(lambda: setattr(self.im, 'auth', False))
        desk.receive(self.im.room, self.im.msg.mid)
        self.assertEqual(self.calls, [self.im.msg.text])
        self.assertFalse(self.im.posts or self.events)

    def test_changed_origin_after_turn_does_not_post(self):
        desk = self.desk(lambda: setattr(self.im, 'msg', replace(self.im.msg, text='withdrawn')))
        desk.receive(self.im.room, self.im.msg.mid)
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.im.posts or self.events)

    def test_ambiguous_post_is_not_retried(self):
        def lossy_post(room, reply, mid):
            self.im.posts.append((room, reply, mid))
            raise RuntimeError('UNKNOWN')
        self.im.post = lossy_post
        desk = self.desk()
        with self.assertRaisesRegex(RuntimeError, '^UNKNOWN$'):
            desk.receive(self.im.room, self.im.msg.mid)
        desk.receive(self.im.room, self.im.msg.mid)
        self.assertEqual(len(self.im.posts), 1)
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.events)


class EngineAdapterTests(unittest.TestCase):
    class Error(RuntimeError):
        pass

    def setUp(self):
        self.invocations = []
        self.expected_session = 'de-test-session'
        self.result = (r'-- 普通文字  \\n', {'session': self.expected_session, 'sdk_exit': 0,
                                             'finish': 'completed', 'model_requests': 1, 'calls': []})
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def turn(self, prompt='   一条实际原问。\n第二行。'):
        def answer(*args):
            self.invocations.append(args)
            self.assertTrue(args[1].is_dir())
            self.assertFalse(list(args[1].iterdir()))
            if isinstance(self.result, Exception):
                raise self.result
            return self.result
        engine = SimpleNamespace(EngineError=self.Error, answer=answer)
        outcome = live.DshTurn(engine, Path('/fixed/active'), Path(self.tmp.name),
                               'http://127.0.0.1:24823/v1', 'owner-dm', self.expected_session)(prompt)
        self.assertEqual(len(self.invocations), 1)
        active, home, url, persona, org, emp, room, text, history = self.invocations[0]
        self.assertEqual((active, url, org, emp, room, text, history),
                         (Path('/fixed/active'), 'http://127.0.0.1:24823/v1', 'A', 'A-sales', 'owner-dm', prompt, []))
        self.assertIn('read_weekly_sales', persona)
        self.assertFalse(home.exists())
        return outcome

    def test_plain_model_reply_needs_no_tool(self):
        state = self.turn()
        self.assertEqual(state.reply, self.result[0])
        self.assertEqual((state.kind, state.model_requests, state.tool), ('answered', 1, None))

    def test_genuine_dsh_call_proof_permits_free_text(self):
        reply, proof = self.result
        aggregates = {'sales': 120, 'refunds': 20, 'net': 100}
        proof.update(model_requests=2, calls=[{'id':'call_approved', 'view':'total', 'result':aggregates,
                     'is_error':False, 'data_reads':{'sales.csv':1,'refunds.csv':1}}])
        state = self.turn()
        self.assertEqual(state.reply, reply)
        self.assertEqual((state.kind, state.model_requests, state.tool['call_id'], state.tool['view']),
                         ('answered', 2, 'call_approved', 'total'))
        self.assertEqual(state.tool['result_sha256'], employee.sha(employee.canon(aggregates)))

    def test_refusal_not_rendered_as_business_data(self):
        self.result[1].update(model_requests=2, calls=[{'id':'call_denied', 'view':'total', 'result':'ACCESS_DENIED',
                                                     'is_error':True, 'data_reads':{}}])
        state = self.turn()
        self.assertEqual(state, live.Outcome(live.DENIED, 'access_denied', 2))

    def test_error_is_safe_without_retry(self):
        self.result = self.Error('raw upstream error and details should not appear')
        state = self.turn()
        self.assertEqual(state, live.Outcome(live.UNAVAILABLE, 'unavailable', 0))
        self.assertIn('未自动重试', state.reply)
        self.assertNotIn('details', state.reply)

    def test_unverified_model_output_not_posted_as_answer(self):
        self.result = ('<tool_call>不可显示</tool_call>', self.result[1])
        self.assertEqual(self.turn().kind, 'unavailable')


class WorkerContractTests(unittest.TestCase):
    def test_command_retains_isolation_mounts_and_uses_live_layer(self):
        slot, layer = Path('/testing/old'), Path('/testing/new')
        argv = worker.command(slot, layer)
        self.assertIn('--clearenv', argv)
        self.assertIn('--reuid=61124', argv)
        self.assertEqual(argv[-1], '/de-live/live_employee.py')
        bind = argv.index(str(layer))
        self.assertEqual(argv[bind-1:bind+2], ['--ro-bind', str(layer), '/de-live'])
        self.assertIn(str(slot/'employee.py'), argv)
        self.assertNotIn('--bind', argv)

    def test_status_does_not_confuse_live_or_failed_with_offline(self):
        status = worker.Status(SimpleNamespace(poll=lambda: None), 'comp-test')
        status.accept({'event':'ready','computer':'comp-test','mode':live.MODE})
        status.accept({'event':'turn','outcome':'unavailable','model_requests':0})
        status.accept({'event':'turn','outcome':'answered','model_requests':1})
        snapshot = status.snapshot()
        self.assertTrue(snapshot['online'])
        self.assertEqual((snapshot['mode'], snapshot['turns'], snapshot['failures'], snapshot['tool_calls']),
                         (live.MODE, 2, 1, 0))
        with self.assertRaisesRegex(RuntimeError, '^EMPLOYEE_FRAME$'):
            status.accept({'event':'turn','outcome':'unavailable','model_requests':0,'raw':'hidden'})


if __name__ == '__main__':
    unittest.main(verbosity=2)
