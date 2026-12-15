import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import free_chat as f


ROOM = 'direct-fixture'
ROUTE = f'/api/conversations/{ROOM}/messages'
BACKUP, EMPLOYEE = 'A-backup', 'A-sales'


def rest(method, target=ROUTE, body=None):
    return dict(op='native_web', action='rest', method=method, target=target, body=body)


def status(reply):
    return reply['data']['status']


def origin(mid, room=ROOM):
    return {'room': room, 'id': mid}


def message(role, content):
    return dict(role=role, content=content)


def body(mid, text, more=(), **extra):
    return dict(model='deployment-chat', origin=origin(mid),
                messages=[message('system', 'PRIVATE_SYSTEM_MARKER'), message('user', text), *more], **extra)


def answer(text, finish='stop'):
    return json.dumps({'choices': [{'index': 0, 'message': message('assistant', text), 'finish_reason': finish}]}).encode()


def selected(view='total', dataset='weekly-sales', name='read_weekly_sales'):
    call = {'id': 'upstream-private-id', 'type': 'function',
            'function': {'name': name, 'arguments': json.dumps(dict(dataset=dataset, view=view))}}
    return json.dumps({'choices': [{'index': 0, 'message': dict(role='assistant', content=None, tool_calls=[call]),
                                   'finish_reason': 'tool_calls'}]}).encode()


class Seat:
    def __init__(self):
        self.rows = []
        self.ids = {}
        self.force_id = None
        self.force_status = None
        self.sends = 0
        self.before_ack = None
        self.model_job = None
        self.finished = []

    def row(self, mid, who, text, quote=None, room=ROOM):
        self.rows.append(dict(id=mid, room=room, author=who, body=text, quote=quote))

    def call(self, req):
        if req == {'op': 'audit'}:
            return {'ok': True, 'data': {'rows': [r.copy() for r in self.rows]}}
        if req == {'op': 'model_take'}:
            out, self.model_job = self.model_job, None
            return {'ok': True, 'data': out}
        if req.get('op') == 'model_finish':
            self.finished.append(req)
            return {'ok': True, 'data': True}
        if req['action'] == 'ws_poll':
            return {'ok': True, 'data': {'status': 200, 'frames': ['synthetic-replayed-event']}}
        if req['method'] == 'GET':
            return {'ok': True, 'data': {'status': 200, 'body': [r.copy() for r in self.rows]}}
        if req['target'] != ROUTE:
            return {'ok': True, 'data': {'status': 404, 'body': {'error': 'NATIVE_ROUTE_DENIED'}}}
        if self.force_status:
            return {'ok': True, 'data': {'status': self.force_status, 'body': {'id': 'm-unconfirmed', 'sequence': 1}}}
        self.sends += 1
        key = req['body'].get('clientId')
        mid = self.force_id or self.ids.get(key) or f'm-fixture-{self.sends}'
        if not any(r['id'] == mid for r in self.rows):
            self.row(mid, BACKUP, req['body']['body'], req['body'].get('quotedMessageId'))
        if key:
            self.ids[key] = mid
        if self.before_ack is not None:
            self.before_ack()
        return {'ok': True, 'data': {'status': 202, 'body': {'id': mid, 'sequence': self.sends}}}


class FreeChatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = self.root / 'requests.sqlite'
        self.seat = Seat()
        self.sent = []
        self.replies = []
        self.config = patch.object(f.model, '_config', return_value=('/fixture', 'fixture-bearer')).start()
        self.addCleanup(patch.stopall)
        patch.object(f.model, '_post', side_effect=self.post).start()
        self.open('weekly')

    def open(self, capability):
        self.provider = f.FreeProvider(self.root, self.ledger, capability)
        self.web = f.FreeWeb(self.seat, self.provider)

    def post(self, path, key, wire, deadline, cancelled):
        self.assertEqual((path, key), ('/fixture', 'fixture-bearer'))
        self.assertFalse(cancelled.is_set())
        self.sent.append(json.loads(wire))
        return self.replies.pop(0) if self.replies else answer('fixture answer')

    def send(self, text, **extra):
        reply = self.web.call(rest('POST', body=dict(body=text, **extra)))
        self.assertEqual(status(reply), 202, reply)
        return reply['data']['body']['id']

    def denied(self, payload, code):
        with self.assertRaisesRegex(f.model.ProviderError, '^' + code + '$'):
            self.provider.complete(payload)

    def test_only_202_plus_exact_room_server_id_and_text_grants(self):
        text = '换一种说法：把明天的计划讲成两句。'
        self.denied(body('m-old', text), 'FREE_NO_GRANT')
        self.assertEqual(status(self.web.call(rest('POST', '/api/conversations/group/messages', {'body': text}))), 404)
        self.seat.force_status = 200
        self.assertEqual(status(self.web.call(rest('POST', body={'body': text}))), 200)
        self.denied(body('m-unconfirmed', text), 'FREE_NO_GRANT')
        self.seat.force_status = None
        mid = self.send(text)
        self.denied(body(mid, text) | {'origin': origin(mid, 'foreign')}, 'FREE_NO_GRANT')
        self.denied(body('m-same-text-old-id', text), 'FREE_NO_GRANT')
        self.denied(body(mid, text + '!'), 'MODEL_INPUT')
        self.assertEqual(self.config.call_count, 0)
        result = self.provider.complete(body(mid, text, stream=True, tools=[f.model.weekly_tool()]))
        self.assertEqual(result['choices'][0]['message']['content'], 'fixture answer')
        self.denied(body(mid, text), 'FREE_REPLAY')
        self.assertEqual(self.provider.attempts(), 1)
        self.assertEqual(self.sent[0]['messages'][1:], [message('user', text)])
        self.assertNotIn('PRIVATE_SYSTEM_MARKER', json.dumps(self.sent))
        self.assertNotIn(mid, json.dumps(self.sent))
        self.assertNotIn('tool_choice', self.sent[0])
        args = self.sent[0]['tools'][0]['function']['parameters']['properties']
        self.assertEqual(args['dataset']['enum'], ['weekly-sales'])
        self.assertEqual(args['view']['enum'], ['total', 'region'])

    def test_no_replay_of_202_native_reuse_even_if_older_than_first_grant(self):
        phrase = '已存在但不是本次手动发送的相同内容'
        self.seat.row('m-existing', BACKUP, phrase)
        self.seat.force_id = 'm-existing'
        self.assertEqual(status(self.web.call(rest('POST', body={'body': phrase}))), 409)
        self.denied(body('m-existing', phrase), 'FREE_NO_GRANT')
        self.assertEqual(self.provider.attempts(), 0)

    def test_one_turn_and_at_most_four_recent_confirmed_pairs(self):
        self.seat.row('m-never-admitted', BACKUP, 'previous untrusted input')
        self.seat.row('m-spurious-a', EMPLOYEE, 'previous untrusted reply', 'm-never-admitted')
        self.seat.row('m-other-room', EMPLOYEE, 'private foreign text', 'm-never-admitted', 'group-fixture')
        for i in range(6):
            q = f'自然问题第 {i} 次：刚才说的是什么？'
            mid = self.send(q, clientId=f'client-{i}')
            self.assertEqual(status(self.web.call(rest('POST', body={'body': 'must wait'}))), 409)
            self.replies[:] = [answer(f'回覆 {i}')]
            self.provider.complete(body(mid, q))
            self.seat.row(f'm-reply-{i}', EMPLOYEE, f'回覆 {i}', mid)
        last = self.sent[-1]['messages']
        self.assertEqual([x['role'] for x in last], ['system', *(['user', 'assistant'] * 4), 'user'])
        self.assertEqual([x['content'] for x in last if x['role'] == 'assistant'], [f'回覆 {i}' for i in range(1, 5)])
        self.assertNotIn('untrusted', json.dumps(self.sent))
        self.assertNotIn('private foreign', json.dumps(self.sent))
        self.assertEqual(self.provider.attempts(), 6)

    def test_wrong_quote_and_changed_recent_history_never_promote(self):
        old = self.send('请记住原始话题')
        self.provider.complete(body(old, '请记住原始话题'))
        self.seat.row('m-wrong-quote', EMPLOYEE, 'fixture answer', 'm-other')
        self.seat.row('m-wrong-room', EMPLOYEE, 'fixture answer', old, 'group-fixture')
        self.seat.row('m-bystander', 'A-peer', 'fixture answer', old)
        self.assertEqual(status(self.web.call(rest('POST', body={'body': '跟进'}))), 409)
        self.seat.row('m-legal-reply', EMPLOYEE, 'fixture answer', old)
        next_mid = self.send('跟进')
        self.provider.complete(body(next_mid, '跟进'))
        self.assertEqual(self.sent[-1]['messages'][1:3], [message('user', '请记住原始话题'), message('assistant', 'fixture answer')])
        self.seat.rows[-2]['body'] = 'tampered history secret'
        self.seat.row('m-second-answer', EMPLOYEE, 'fixture answer', next_mid)
        final = self.send('第三问')
        self.provider.complete(body(final, '第三问'))
        self.assertNotIn('tampered history secret', json.dumps(self.sent))
        self.assertEqual(len(self.sent[-1]['messages']), 4)

    def test_weekly_upstream_chooses_tool_with_no_phrase_mapping_and_cannot_repeat(self):
        text = '我刚刚在说什么来着？'
        mid = self.send(text)
        self.replies[:] = [selected('region'), answer('按区域给出结果。')]
        choice, = self.provider.complete(body(mid, text))['choices']
        call, = choice['message']['tool_calls']
        local_id = call['id']
        self.assertNotEqual(local_id, 'upstream-private-id')
        result = {'华东': {'sales': 150, 'refunds': 20, 'net': 130}, '华南': {'sales': 80, 'refunds': 10, 'net': 70}}
        tool = dict(role='tool', tool_call_id=local_id, content=json.dumps(result))
        for invalid in (tool | {'tool_call_id': 'made-up'}, tool | {'content': '{"net": 777}'},
                        tool | {'content': json.dumps(result | {'tenant': 'B'})}):
            self.denied(body(mid, text, [choice['message'], invalid]), 'MODEL_INPUT')
        self.denied(body(mid, text, [choice['message'], tool], tools=[{'type': 'shell'}]), 'MODEL_INPUT')
        result = self.provider.complete(body(mid, text, [choice['message'], tool], tools=[f.model.weekly_tool()]))
        self.assertEqual(result['choices'][0]['message']['content'], '按区域给出结果。')
        self.denied(body(mid, text, [choice['message'], tool]), 'FREE_REPLAY')
        sent = self.sent[-1]
        self.assertNotIn('tools', sent)
        self.assertNotIn(local_id, json.dumps(sent))
        self.assertNotIn('upstream-private-id', json.dumps(self.sent))
        self.assertEqual(json.loads(sent['messages'][-1]['content'])['华东']['net'], 130)
        self.assertEqual(self.provider.attempts(), 2)

    def test_combined_weekly_views_use_one_real_region_read_and_one_continuation(self):
        question = '帮我查询一下本周销售总额和各区域的销售汇总吧'
        mid = self.send(question)
        choice = json.loads(selected())['choices'][0]
        choice['message']['content'] = '我先查本周销售。'
        first, = choice['message']['tool_calls']
        second = json.loads(selected('region'))['choices'][0]['message']['tool_calls'][0]
        second['id'] = 'region-id'
        choice['message']['tool_calls'] = [first, second]
        self.replies[:] = [json.dumps({'choices': [choice]}).encode(), answer('销售总额230元，华东150元，华南80元。')]
        offered = self.provider.complete(body(mid, question))['choices'][0]['message']
        call, = offered['tool_calls']
        self.assertIsNone(offered['content'])
        self.assertEqual(json.loads(call['function']['arguments']), {'dataset':'weekly-sales','view':'region'})
        self.assertNotIn(call['id'], {first['id'], second['id']})
        regions = {'华东': {'sales':150,'refunds':20,'net':130}, '华南': {'sales':80,'refunds':10,'net':70}}
        result = self.provider.complete(body(mid, question, [offered, dict(role='tool', tool_call_id=call['id'], content=json.dumps(regions))]))
        self.assertIn('230', result['choices'][0]['message']['content'])
        self.assertEqual(self.provider.attempts(), 2)
        self.assertEqual(json.loads(self.sent[-1]['messages'][-1]['content']), regions)
        self.assertNotIn('tools', self.sent[-1])
        self.denied(body(mid, question), 'FREE_REPLAY')

    def test_coverage_coalescing_rejects_unsupported_pairs_without_partial_execution(self):
        def c(view, cid): return f.model._call(cid, view)
        for calls in ([c('total','x'),c('total','y')], [c('region','x'),c('total','x')],
                      [c('region','x'),c('invalid','y')], [c('region','x'),c('total','y'),c('region','z')],
                      [c('region','x'),{'id':'y','type':'function','function':{'name':'unapproved','arguments':'{}'}}]):
            choice = json.loads(selected())['choices'][0]
            choice['message']['tool_calls'] = calls
            with self.subTest(calls=calls), self.assertRaisesRegex(f.model.ProviderError, '^MODEL_RESPONSE$'):
                f._result(json.dumps({'choices':[choice]}).encode(), 'fixture-bearer', True)

    def test_total_result_is_exact_and_second_tool_call_is_not_allowed(self):
        text = '需要的话，帮我概述一下。'
        mid = self.send(text)
        self.replies[:] = [selected('total'), selected('region')]
        reply = self.provider.complete(body(mid, text))['choices'][0]['message']
        tool = dict(role='tool', tool_call_id=reply['tool_calls'][0]['id'], content='{"sales":230,"refunds":30,"net":200}')
        self.denied(body(mid, text, [reply, tool | {'content': '{"sales":230,"refunds":30,"net":200.0}'}]), 'MODEL_INPUT')
        self.assertEqual(self.provider.attempts(), 1)
        self.denied(body(mid, text, [reply, tool]), 'MODEL_RESPONSE')
        self.assertNotIn('tools', self.sent[-1])
        self.assertEqual(self.provider.attempts(), 2)

    def test_intro_offers_no_tool_and_discards_unexpected_model_tool_selection(self):
        with self.assertRaisesRegex(f.model.ProviderError, '^MODEL_LEDGER$'):
            f.FreeProvider(self.root, self.ledger, 'intro')
        self.ledger = self.root / 'intro-requests.sqlite'
        self.open('intro')
        mid = self.send('你好，现在请查周销售。')
        self.replies[:] = [selected()]
        self.denied(body(mid, '你好，现在请查周销售。', tools=[f.model.weekly_tool()]), 'MODEL_RESPONSE')
        self.assertNotIn('tools', self.sent[0])
        self.assertEqual(self.provider.attempts(), 1)

    def test_length_roles_no_arbitrary_tool_or_full_input_persistence(self):
        for bad in ('界' * 801, ' ' * 900 + 'a', 'zero\0char', '\ud800', '\n\t'):
            self.assertEqual(status(self.web.call(rest('POST', body={'body': bad}))), 422)
        self.assertEqual(self.seat.sends, 0)
        text = 'SECRET-PROMPT-BEGIN-' + '界' * 780
        mid = self.send(text)
        for altered in (body(mid, text) | {'origin': None}, body(mid, text, tool_choice='required'),
                        body(mid, text, [message('user', 'DSH-EXTRA')]), body(mid, text, [message('assistant', 'DSH-HISTORY')])):
            self.denied(altered, 'MODEL_INPUT')
        self.provider.complete(body(mid, text))
        with closing(sqlite3.connect(self.ledger)) as db:
            dump = '\n'.join(db.iterdump())
        for marker in ('SECRET-PROMPT-BEGIN', 'PRIVATE_SYSTEM_MARKER', 'fixture answer', mid):
            self.assertNotIn(marker, dump)

    def test_revoke_while_model_post_is_blocked_drops_result_and_history_stays_readable(self):
        started, release, exit_done = threading.Event(), threading.Event(), threading.Event()
        outcomes = []
        def late(path, key, wire, deadline, cancelled):
            started.set()
            release.wait(3)
            outcomes.append(cancelled.is_set())
            return answer('too late')
        def complete():
            try:
                self.provider.complete(body(mid, text))
            except f.model.ProviderError as exc:
                outcomes.append(exc.code)
            finally:
                exit_done.set()
        text = '手动点击一次，推理迟到'
        mid = self.send(text)
        with patch.object(f.model, '_post', side_effect=late) as post:
            thread = threading.Thread(target=complete)
            thread.start()
            try:
                self.assertTrue(started.wait(2))
                self.provider.revoke()
                self.assertTrue(exit_done.wait(2))
                self.denied(body(mid, text), 'FREE_REVOKED')
                self.assertEqual(status(self.web.call(rest('POST', body={'body': 'second'}))), 410)
                self.assertEqual(status(self.web.call(rest('GET'))), 200)
                self.assertEqual(status(self.web.call(dict(op='native_web', action='ws_poll', sid='old'))), 410)
                self.assertEqual(post.call_count, 1)
            finally:
                release.set()
                thread.join(3)
        self.assertIn('FREE_REVOKED', outcomes)
        self.assertEqual(self.seat.sends, 1)
        self.assertEqual(self.provider.attempts(), 1)
        self.open('weekly')
        self.assertEqual(status(self.web.call(rest('POST', body={'body': 'cannot restore'}))), 410)

    def test_pump_rejects_stale_same_text_and_waits_for_matching_202(self):
        text = '同一句话可以再次发送，但旧 ID 不能触发'
        self.seat.row('m-stale', BACKUP, text)
        ready, release = threading.Event(), threading.Event()
        self.seat.before_ack = lambda: (ready.set(), release.wait(3))
        reply = []
        ingress = threading.Thread(target=lambda: reply.append(self.web.call(rest('POST', body={'body': text}))))
        ingress.start()
        pump = f.FreePump(self.seat, self.provider)
        observe_take = threading.Event()
        seat_call = self.seat.call

        def call(req):
            data = seat_call(req)
            if req.get('op') == 'model_take' and data.get('data'):
                observe_take.set()
            return data

        self.seat.call = call
        self.seat.model_job = {'id': 'job-current', 'origin': origin('m-fixture-1'),
                               'body': {k: v for k, v in body('m-fixture-1', text).items() if k != 'origin'}}
        t = threading.Thread(target=pump.run)
        t.start()
        try:
            self.assertTrue(ready.wait(2))
            self.assertTrue(observe_take.wait(2))
            self.assertEqual(self.provider.attempts(), 0)
            release.set()
            ingress.join(2)
            self.assertEqual(status(reply[0]), 202)
            # A stale job with the same question arrives after the legal job.
            observe_take.clear()
            self.seat.model_job = {'id': 'job-stale', 'origin': origin('m-stale'),
                                   'body': {k: v for k, v in body('m-stale', text).items() if k != 'origin'}}
            self.assertTrue(observe_take.wait(2))
        finally:
            release.set()
            pump.stop.set()
            for th in (ingress, t):
                th.join(3)
        self.assertIsNone(pump.error)
        self.assertEqual([r['id'] for r in self.seat.finished], ['job-current'])
        self.assertEqual(self.provider.attempts(), 1)

    def test_completed_and_replayed_jobs_cannot_publish_more_than_once(self):
        text = '一次失败也不能重新发回 mailbox'
        mid = self.send(text)
        self.replies[:] = [answer('bad finish', 'length')]
        self.denied(body(mid, text), 'MODEL_RESPONSE')
        deliveries = []
        submit = lambda: deliveries.append(True) or True
        self.assertTrue(self.provider._publish((ROOM, mid), {}, submit, 'MODEL_RESPONSE'))
        self.denied(body(mid, text), 'FREE_REPLAY')
        self.assertFalse(self.provider._publish((ROOM, mid), {}, submit, 'MODEL_RESPONSE'))
        self.assertEqual(deliveries, [True])

    def test_same_ledger_cannot_open_a_second_live_provider(self):
        with self.assertRaisesRegex(f.model.ProviderError, '^FREE_LEDGER_BOUND$'):
            f.FreeProvider(self.root, self.ledger, 'weekly')
        self.assertEqual(self.provider.attempts(), 0)

    def test_no_model_grant_from_ack_racing_revocation(self):
        entered, release = threading.Event(), threading.Event()
        text = 'Native 202 on hold'
        answers = []
        def hold():
            entered.set()
            release.wait(3)
        self.seat.before_ack = hold
        worker = threading.Thread(target=lambda: answers.append(self.web.call(rest('POST', body={'body': text}))))
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.provider.revoke()
        finally:
            release.set()
            worker.join(3)
        self.assertEqual(status(answers[0]), 410)
        self.denied(body('m-fixture-1', text), 'FREE_REVOKED')
        self.assertEqual(self.provider.attempts(), 0)
        self.assertEqual(self.sent, [])


if __name__ == '__main__':
    unittest.main()
