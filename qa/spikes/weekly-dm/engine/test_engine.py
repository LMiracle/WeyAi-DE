"""Run only against the isolated DSH and localhost synthetic SSE peer."""
import json
from pathlib import Path
import runpy
import unittest

HERE = Path(__file__).resolve().parent
SID = 'de-' + 'b' * 24
TURNS = (
    ('帮我汇总本周销售。', {'stage': 'clarify'}, '按退款日统计，并把退款单列吗？'),
    ('负责人已确认：按退款日统计，退款单列。', {'stage': 'total', 'sales': 230, 'refunds': 30, 'net': 200}, '本周销售230元，退款30元，净额200元。'),
    ('再按区域拆开。', {'stage': 'region', 'byRegion': {'华东': {'sales': 150, 'refunds': 20, 'net': 130}, '华南': {'sales': 80, 'refunds': 10, 'net': 70}}}, '华东：销售150元，退款20元，净额130元；华南：销售80元，退款10元，净额70元。'),
)

class Offline(unittest.TestCase):
    def test_three_turns(self):
        with runpy.run_path(str(HERE/'engine.py'))['engine'](mode='offline') as e:
            for text, facts, answer in TURNS:
                self.assertEqual(e.turn(SID, text, facts), answer)
            proof = json.loads(json.dumps(e.proof()))
            with self.assertRaisesRegex(ValueError,'^BUDGET$'): e.turn(SID,*TURNS[2][:2])
            self.assertEqual(e.proof()['loopbackRequests'],3)
        self.assertEqual(proof['session'], SID)
        self.assertEqual(proof['initializeCount'], 1)
        self.assertEqual(proof['providerRequests'], 0)
        self.assertEqual(proof['loopbackRequests'], 3)
        self.assertEqual([r['priorPairsObserved'] for r in proof['turns']], [0, 1, 2])
        self.assertEqual(len({r['sdk_message_id'] for r in proof['turns']}), 3)
        for r in proof['turns']:
            self.assertEqual(r['httpStatus'], 200)
            self.assertTrue(r['dshFinalMatchesModel'] and r['sdkSpliced'])
            self.assertEqual(r['modelTextSha256'],r['dshTextSha256'])
            self.assertEqual(len(r['rawWireRoles']),1+len(r['wireRoles']))
        print(json.dumps(proof, ensure_ascii=True))

    def test_reject_before_transfer(self):
        with runpy.run_path(str(HERE/'engine.py'))['engine'](mode='offline') as e:
            for sid, text, facts in [
                ('de-short', TURNS[0][0], TURNS[0][1]),
                (SID, '未授权的合成消息', TURNS[0][1]),
                (SID, TURNS[0][0], {'stage':'clarify','private':'不外发'}),
                (SID, TURNS[1][0], TURNS[1][1]),
            ]:
                with self.assertRaises(ValueError): e.turn(sid, text, facts)
            self.assertEqual(e.proof()['loopbackRequests'], 0)
            self.assertEqual(e.turn(SID, *TURNS[0][:2]), TURNS[0][2])
            with self.assertRaises(ValueError): e.turn('de-'+'c'*24, *TURNS[1][:2])
            self.assertEqual(e.proof()['loopbackRequests'], 1)

    def test_wire_gate_rejects_changed_native_history(self):
        # Inspect a REAL second SDK wire image; vary one field at a time before transfer.
        scenarios=[]
        with runpy.run_path(str(HERE/'engine.py'))['engine'](mode='offline') as e:
            policy=e.turn.__globals__['P']; original=policy['gate']
            def check(body, bound, header, n, slot, past, current):
                import copy
                if n!=2: return original(body,bound,header,n,slot,past,current)
                for case in ('wrong_session','missing_reply','changed_reply','extra_field','changed_reminder','extra_content_field','tool_schema'):
                    b=copy.deepcopy(body); h=header
                    if case=='wrong_session': h='de-'+'c'*24
                    elif case=='missing_reply': b['messages'].pop(3)
                    elif case=='changed_reply': b['messages'][3]['content']='其他会话的合成回复'
                    elif case=='extra_field': b['private']='not approved'
                    elif case=='changed_reminder': b['messages'][2]['content'][0]['text']+=' extra'
                    elif case=='extra_content_field': b['messages'][-1]['content'][0]['metadata']='not approved'
                    elif case=='tool_schema': b['tools']=[{'name':'ignored'}]
                    with self.assertRaises(ValueError): original(b,bound,h,n,slot,past,current)
                    scenarios.append(case)
                body['messages'].pop(3)
                return original(body,bound,header,n,slot,past,current)
            policy['gate']=check
            e.turn(SID,*TURNS[0][:2]);
            with self.assertRaisesRegex(ValueError,'^WIRE_MESSAGE_COUNT$'): e.turn(SID,*TURNS[1][:2])
            with self.assertRaisesRegex(ValueError,'^ENGINE_ABORTED$'): e.turn(SID,*TURNS[1][:2])
            self.assertEqual(e.proof()['loopbackRequests'],1)
            self.assertEqual(e.proof()['providerRequests'],0)
        self.assertEqual(len(scenarios),7)

    def test_wrong_http_answer_is_not_repaired(self):
        with runpy.run_path(str(HERE/'engine.py'))['engine'](mode='offline') as e:
            e.turn(SID,*TURNS[0][:2]); bad={'stage':'total','sales':231,'refunds':30,'net':201}
            with self.assertRaisesRegex(ValueError,'^MODEL_ANSWER_OUTSIDE_CONTRACT$'): e.turn(SID,TURNS[1][0],bad)
            p=e.proof(); self.assertEqual(len(p['turns']),1);self.assertEqual(p['loopbackRequests'],2)
            self.assertEqual(p['failedTurn']['httpStatus'],200)
            self.assertEqual(p['failedTurn']['priorPairsObserved'],1)

if __name__ == '__main__': unittest.main()
