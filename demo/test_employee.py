"""Employee routing tests: the native integration is covered separately in the product demo."""
from dataclasses import replace
import unittest

from employee import ACK, ASK, EMPLOYEE, MODE, REQUESTER, Desk, Message, scripted_response

OWNER = 'A-peer'
DM, MANAGER = 'room-requester', 'room-manager'


class NativeIO:
    def __init__(self):
        self.live = {DM: REQUESTER, MANAGER: OWNER}
        self.messages = {}
        self.posts = []
        self.calls = []
        self.after_tool = lambda: None

    def add(self, room, mid, author, text, quote=None):
        self.messages[room, mid] = Message(mid, author, text, quote)
        return self.messages[room, mid]

    def verified(self, room, mid):
        return self.messages.get((room, mid))

    def authorized(self, room, author):
        return self.live.get(room) == author

    def post(self, room, text, quote):
        mid = f'post-{len(self.posts)}'
        self.posts.append((room, text, quote))
        self.add(room, mid, EMPLOYEE, text, quote)
        return mid

    def compute(self, view):
        self.calls.append(view)
        self.after_tool()
        return f'approved aggregate ({view})'


class Workflow(unittest.TestCase):
    def setUp(self):
        self.io = NativeIO()
        self.desk = Desk(self.io, OWNER, MANAGER, DM, self.io.compute)

    def action(self, room, mid, author, text, quote=None):
        self.io.add(room, mid, author, text, quote)
        self.desk.receive(room, mid)

    def openings(self):
        self.action(DM, 'origin-total', REQUESTER, '本周销售总计，退款怎么处理？')
        self.action(DM, 'origin-region', REQUESTER, '本周销售按区域汇总，退款怎么处理？')
        self.assertEqual([(r, q) for r, _, q in self.io.posts], [(MANAGER, None)] * 2)
        self.assertIn('总计', self.io.posts[0][1])
        self.assertIn('区域', self.io.posts[1][1])
        self.assertEqual(self.io.calls, [])

    def test_owner_can_request_own_report_if_explicit_basis(self):
        self.action(MANAGER, 'direct', OWNER, '汇总本周销售，按退款日扣除。')
        self.assertEqual(self.io.calls, ['total'])
        self.assertEqual(self.io.posts, [(MANAGER, 'approved aggregate (total)', 'direct')])
        self.action(DM, 'net', REQUESTER, '本周销售净额是多少？')
        self.assertIn('退款', self.io.posts[-1][1])
        self.assertEqual(self.io.calls, ['total'])
        self.action(MANAGER, 'quoted', OWNER, '按退款日扣除', 'post-1')
        self.assertEqual(self.io.calls, ['total', 'total'])
        self.assertEqual(self.io.posts[-2:], [(DM, 'approved aggregate (total)', 'net'), (MANAGER, ACK, 'quoted')])

    def test_two_pending_out_of_order_by_native_quote(self):
        self.openings()
        self.action(MANAGER, 'confirmed-region', OWNER, '确认：按退款日扣除退款。', 'post-1')
        self.assertEqual(self.io.calls, ['region'])
        self.assertEqual(self.io.posts[-2:], [(DM, 'approved aggregate (region)', 'origin-region'), (MANAGER, ACK, 'confirmed-region')])
        self.action(MANAGER, 'duplicate-confirmation', OWNER, '扣除', 'post-1')
        self.action(MANAGER, 'confirmed-total', OWNER, '扣除', 'post-0')
        self.desk.receive(DM, 'origin-total')
        self.assertEqual(self.io.calls, ['region', 'total'])
        self.assertEqual(self.io.posts[-2:], [(DM, 'approved aggregate (total)', 'origin-total'), (MANAGER, ACK, 'confirmed-total')])
        self.assertEqual(len(self.io.posts), 6)

    def test_unquoted_wrong_actor_wrong_room_or_negated_cannot_run_tool(self):
        self.openings()
        self.action(MANAGER, 'namesake', 'A-backup', '扣除', 'post-0')
        self.action(DM, 'requester-confirm', REQUESTER, '扣除', 'post-0')
        self.action('room-other', 'unassigned', OWNER, '扣除', 'post-0')
        self.action(MANAGER, 'unquoted', OWNER, '扣除')
        self.assertEqual(self.io.posts[-1], (MANAGER, ASK, 'unquoted'))
        self.action(MANAGER, 'wrong-quote', OWNER, '扣除', 'unquoted')
        self.action(MANAGER, 'declined', OWNER, '确认不扣除', 'post-0')
        self.assertEqual(self.io.calls, [])
        self.assertTrue(all(r == MANAGER for r, _, _ in self.io.posts))

    def test_changed_request_or_owner_departure_denies(self):
        self.openings()
        key = (DM, 'origin-total')
        self.io.messages[key] = replace(self.io.messages[key], text='修改后的销售问题')
        self.action(MANAGER, 'changed', OWNER, '扣除', 'post-0')
        del self.io.live[MANAGER]
        self.action(MANAGER, 'departed', OWNER, '扣除', 'post-1')
        self.assertEqual(self.io.calls, [])
        self.assertEqual(len(self.io.posts), 2)

    def test_membership_rechecked_after_tool_and_never_delivers(self):
        self.openings()
        self.io.after_tool = lambda: self.io.live.pop(MANAGER)
        self.action(MANAGER, 'approved', OWNER, '扣除', 'post-1')
        self.assertEqual(self.io.calls, ['region'])
        self.assertEqual(len(self.io.posts), 2)


class ScriptedPeer(unittest.TestCase):
    def test_peer_produces_tool_call_then_only_formats_actual_result(self):
        prompt = 'fixture prompt'
        req = {'stream': True, 'model': 'deployment-chat', 'tools': [{'function': {'name': 'read_weekly_sales'}}],
               'messages': [{'role': 'user', 'content': prompt}]}
        delta, finish = scripted_response(req, prompt, 'total', 'call-test')
        self.assertEqual(finish, 'tool_calls')
        self.assertEqual(delta['tool_calls'][0]['function']['name'], 'read_weekly_sales')
        req['messages'] += [{'role': 'assistant', 'tool_calls': [{k:v for k,v in delta['tool_calls'][0].items() if k!='index'}]},
                            {'role': 'tool', 'tool_call_id': 'call-test', 'content': '{"sales":791,"refunds":42,"net":749}'}]
        reply, finish = scripted_response(req, prompt, 'total', 'call-test')
        self.assertEqual(finish, 'stop')
        self.assertIn('销售791元，退款42元，净额749元', reply['content'])
        self.assertIn('scripted', MODE)


if __name__ == '__main__':
    unittest.main()
