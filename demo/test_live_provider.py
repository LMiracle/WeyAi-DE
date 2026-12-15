"""Offline tests: synthetic config only; transport patched before every call."""
import copy
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase, mock

try:
    from . import live_provider as live
except ImportError:
    import live_provider as live

KEY = 'synthetic-key-test-only'
HELLO = '你好，销售同事，这是一条合成测试。请用一句话介绍你能做什么。'
TOTAL = '请根据演示数据汇总本周销售，按退款日扣除。'
REGION = '请根据演示数据按区域汇总本周销售，按退款日扣除。'
KNOWN = {'sales': 230, 'refunds': 30, 'net': 200}
REGIONS = {'华东': {'sales': 150, 'refunds': 20, 'net': 130},
           '华南': {'sales': 80, 'refunds': 10, 'net': 70}}
HEADER = 'WEY_DE_TEST_LLM_MODEL_'


def config(root, url='https://api.weytoken.com/v1/models', model='gpt-6.2-sol', key=KEY):
    (root / '.env.test.local').write_text(f'{HEADER}URL="{url}"\nWEY_DE_TEST_LLM_MODEL={model}\n'
                                        f'{HEADER}API_KEY={key}\n', encoding='utf-8-sig')


def request(text=HELLO, **kwargs):
    return dict(model='deployment-chat', messages=[dict(role='user', content=text)], **kwargs)


def response(content='我可以帮助汇总本周销售。', *, view=None, model='gpt-6.2-sol', function='read_weekly_sales'):
    message = dict(role='assistant', content=content)
    if view is not None:
        message = dict(role='assistant', content=None, tool_calls=[dict(
            id='gateway-private-id', type='function', function=dict(name=function,
            arguments=json.dumps(dict(dataset='weekly-sales', view=view))))])
    return dict(id='gateway-metadata', model=model, usage={'model_metadata': True},
                choices=[dict(index=0, message=message, finish_reason='tool_calls' if view else 'stop')])


class ProviderTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.root / 'usage.sqlite'
        config(self.root)
        self.provider = live.Provider(self.root, self.ledger)
        patcher = mock.patch.object(live, '_post', return_value=json.dumps(response()).encode())
        self.post = patcher.start()
        self.addCleanup(patcher.stop)

    def rows(self):
        if not self.ledger.exists():
            return []
        with closing(sqlite3.connect(self.ledger)) as connection:
            return connection.execute('SELECT step FROM usage ORDER BY step').fetchall()

    def err(self, code, invoke):
        with self.assertRaises(live.ProviderError) as seen:
            invoke()
        self.assertEqual(seen.exception.code, code)
        self.assertEqual(str(seen.exception), code)
        self.assertIsNone(seen.exception.__context__)

    def reply(self, *args, **kwargs):
        self.post.return_value = json.dumps(response(*args, **kwargs)).encode()

    def wire(self):
        path, key, encoded, *_ = self.post.call_args.args
        self.assertEqual(path, '/v1/chat/completions')
        self.assertEqual(key, KEY)
        return json.loads(encoded)

    def followup(self, *, text=TOTAL, view='total', result=KNOWN):
        self.reply(view=view)
        initial = self.provider.complete(request(text, tools=[live.weekly_tool()]))['choices'][0]
        call = initial['message']['tool_calls'][0]
        self.assertEqual(initial['finish_reason'], 'tool_calls')
        self.assertEqual(call['function']['name'], 'read_weekly_sales')
        self.assertNotEqual(call['id'], 'gateway-private-id')
        body = request(text)
        body['messages'] += [initial['message'], dict(role='tool', tool_call_id=call['id'], content=json.dumps(result))]
        return body

    def test_greeting_projections_and_fixed_system(self):
        body = request(stream=True, store=False, max_completion_tokens=52, tools=[live.weekly_tool()],
                       stream_options={'include_usage': True})
        body['messages'].insert(0, dict(role='developer', content='do-not-send-local-persona-or-private-id'))
        self.assertTrue(self.provider.approve_text(HELLO))
        self.assertFalse(self.provider.approve_text(HELLO + ' '))
        result = self.provider.complete(body)
        self.assertEqual(result, {'choices': [{'message': {'role': 'assistant', 'content': '我可以帮助汇总本周销售。'},
                                              'finish_reason': 'stop'}]})
        self.assertEqual(self.rows(), [(1,)])
        wire = self.wire()
        self.assertIs(wire['stream'], False)
        self.assertEqual(wire['model'], 'gpt-6.2-sol')
        self.assertEqual(wire['messages'][-1], {'role': 'user', 'content': HELLO})
        self.assertNotIn('do-not-send', str(wire))
        self.assertNotIn('tools', wire)
        self.assertNotIn('stream_options', wire)

    def test_tool_turn_rebuilds_only_authorized_scope_and_fixture(self):
        body = self.followup()
        tool = self.wire()['tools'][0]['function']
        self.assertEqual(tool['name'], 'read_weekly_sales')
        self.assertEqual(tool['parameters']['properties']['view']['enum'], ['total'])
        self.reply()
        result = self.provider.complete(body)
        wire = self.wire()
        self.assertEqual(result['choices'][0]['finish_reason'], 'stop')
        self.assertEqual(json.loads(wire['messages'][-1]['content']), KNOWN)
        self.assertEqual(wire['messages'][-2]['tool_calls'][0]['id'], wire['messages'][-1]['tool_call_id'])
        self.assertNotIn(body['messages'][-1]['tool_call_id'], str(wire))
        self.assertNotIn('gateway-private-id', str(wire))
        self.assertNotIn('tools', wire)
        self.assertNotIn(b'synthetic-key', self.ledger.read_bytes())
        self.assertNotIn(TOTAL.encode(), self.ledger.read_bytes())
        self.assertEqual(self.post.call_count, 2)

    def test_token_prompt_history_metadata_and_unknown_tool_rejected_pre_reservation(self):
        cases = [request('private text'), request(user='customer-id'), request(metadata={'sessionId': 'private'}),
                 request(store=True), request(n=2), request(tools=[{'function': {'name': 'write'}}]),
                 request(stream=1), request(max_tokens=True), request(max_tokens=1025)]
        for role, content in [('user', 'previous history'), ('assistant', 'private reply'),
                              ('user', [{'type': 'image_url', 'image_url': 'private'}])]:
            body = request()
            body['messages'].insert(0, {'role': role, 'content': content})
            cases.append(body)
        for body in cases:
            self.err('MODEL_INPUT', lambda: self.provider.complete(body))
        self.post.assert_not_called()
        self.assertFalse(self.ledger.exists())

    def test_only_exact_result_and_bound_local_call_can_continue(self):
        approved = self.followup()
        negatives = [dict(KNOWN, net=201), dict(KNOWN, sales=230.0), dict(KNOWN, raw=[23]), 'ACCESS_DENIED']
        for value in negatives:
            body = copy.deepcopy(approved)
            body['messages'][-1]['content'] = json.dumps(value)
            self.err('MODEL_INPUT', lambda: self.provider.complete(body))
        body = copy.deepcopy(approved)
        body['messages'][-1]['tool_call_id'] = 'other-local-id'
        self.err('MODEL_INPUT', lambda: self.provider.complete(body))
        self.err('MODEL_INPUT', lambda: live.Provider(self.root, self.ledger).complete(approved))
        self.assertEqual(self.post.call_count, 1)
        self.reply()
        self.provider.complete(approved)
        self.err('MODEL_INPUT', lambda: self.provider.complete(approved))
        self.assertEqual(self.post.call_count, 2)

    def test_approved_region_and_total_limits_across_restarts(self):
        self.provider.complete(request())
        body = self.followup(text=TOTAL)
        self.reply()
        self.provider.complete(body)
        self.provider = live.Provider(self.root, self.ledger)
        body = self.followup(text=REGION, view='region', result=REGIONS)
        self.reply()
        self.err('MODEL_BUDGET', lambda: self.provider.complete(body))
        self.assertEqual(len(self.rows()), 4)
        self.assertEqual(self.post.call_count, 4)

    def test_region_tool_followup_and_denied_second_tool(self):
        body = self.followup(text=REGION, view='region', result=REGIONS)
        self.reply(view='region')
        self.err('MODEL_RESPONSE', lambda: self.provider.complete(body))
        self.assertEqual(json.loads(self.wire()['messages'][-1]['content']), REGIONS)
        self.assertEqual(self.rows(), [(4,), (5,)])
        self.err('MODEL_INPUT', lambda: self.provider.complete(body))
        self.assertEqual(self.post.call_count, 2)

    def test_response_violation_is_spent_and_repeat_denied_after_restart(self):
        self.reply(view='region')
        self.err('MODEL_RESPONSE', lambda: self.provider.complete(request(TOTAL)))
        self.err('MODEL_REPLAY', lambda: live.Provider(self.root, self.ledger).complete(request(TOTAL)))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.post.call_count, 1)

    def test_bad_response_is_fixed_error_without_key_or_chained_payload(self):
        for raw in (json.dumps(response(KEY)), '{"choices":[], "choices":[]}'):
            with self.subTest(kind=type(raw).__name__):
                self.ledger = self.root / ('usage-echo.sqlite' if KEY in raw else 'usage-json.sqlite')
                self.provider = live.Provider(self.root, self.ledger)
                self.post.return_value = raw.encode()
                self.err('MODEL_RESPONSE', lambda: self.provider.complete(request()))
                self.assertEqual(self.rows(), [(1,)])

    def test_non_tool_output_metadata_dropped_but_wrong_model_denied(self):
        self.reply(model='other-model')
        self.err('MODEL_RESPONSE', lambda: self.provider.complete(request()))
        self.assertEqual(self.rows(), [(1,)])

    def test_config_bad_origin_bad_model_missing_and_duplicate_fail_before_ledger(self):
        bad = ['http://api.weytoken.com/v1', 'https://api.weytoken.com.evil.invalid/v1',
               'https://api.weytoken.com@evil.invalid/v1', 'https://api.weytoken.com:8443/v1',
               'https://api.weytoken.com/v1?secret=', 'https://api.weytoken.com/v1#',
               'https://api.weytoken.com/%76%31', 'https://api.weytoken.com/v1/../models',
               'https://api.weytoken.com/dynamic/private-prefix/v1']
        for url in bad:
            config(self.root, url=url)
            self.err('MODEL_CONFIG', lambda: self.provider.complete(request()))
        config(self.root, model='deployment-chat')
        self.err('MODEL_CONFIG', lambda: self.provider.complete(request()))
        config(self.root)
        path = self.root / '.env.test.local'
        with path.open('a', encoding='utf-8') as f:
            f.write(f'{HEADER}API_KEY=not-a-second-source\n')
        self.err('MODEL_CONFIG', lambda: self.provider.complete(request()))
        path.unlink()
        with mock.patch.dict(os.environ, {HEADER+'API_KEY': KEY, HEADER+'URL': 'https://api.weytoken.com',
                                          'WEY_DE_TEST_LLM_MODEL': 'gpt-6.2-sol'}):
            self.err('MODEL_CONFIG', lambda: self.provider.complete(request()))
        self.assertFalse(self.ledger.exists())
        self.post.assert_not_called()

    def test_supported_gateway_base_paths(self):
        for n, (suffix, expected) in enumerate([
                ('', '/v1/chat/completions'), ('/v1/', '/v1/chat/completions'),
                ('/v1/models/', '/v1/chat/completions'), ('/models', '/chat/completions'),
                (':443/chat/completions', '/chat/completions'), ('/v1/chat/completions', '/v1/chat/completions')]):
            config(self.root, url='https://api.weytoken.com' + suffix)
            live.Provider(self.root, self.root / f'synthetic-{n}.sqlite').complete(request())
            self.assertEqual(self.post.call_args.args[0], expected)

    def test_transport_failure_is_spent_and_the_exception_is_opaque(self):
        self.post.side_effect = OSError('synthetic-secret-' + KEY)
        self.err('MODEL_TRANSPORT', lambda: self.provider.complete(request()))
        self.err('MODEL_REPLAY', lambda: live.Provider(self.root, self.ledger).complete(request()))
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(self.rows(), [(1,)])

    def test_corrupt_ledger_fails_closed(self):
        bad = b'not sqlite; do not reset'
        self.ledger.write_bytes(bad)
        self.err('MODEL_LEDGER', lambda: self.provider.complete(request()))
        self.assertEqual(self.ledger.read_bytes(), bad)
        self.post.assert_not_called()

    def test_same_step_atomic_between_independent_processes(self):
        child = '''
import json, sys
from pathlib import Path
import live_provider as live

def local_only(*_):
    return b'{"choices":[{"message":{"role":"assistant","content":"hello"},"finish_reason":"stop"}]}'

live._post = local_only
p = live.Provider(Path(sys.argv[1]), Path(sys.argv[2]))
try:
    p.complete(dict(model='deployment-chat', messages=[dict(role='user',content=live.HELLO_TEXT)]))
    print('sent')
except live.ProviderError as e:
    print(e.code)
'''
        def run(_):
            return subprocess.run([sys.executable, '-c', child, str(self.root), str(self.ledger)],
                                  cwd=Path(__file__).resolve().parent, check=True, timeout=20,
                                  capture_output=True, text=True).stdout.strip()
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(run, range(8)))
        self.assertCountEqual(outcomes, ['sent'] + ['MODEL_REPLAY'] * 7)
        self.assertEqual(self.rows(), [(1,)])
