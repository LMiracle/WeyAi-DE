"""Offline unit contracts. Synthetic SDK frames test validation, not native execution."""
import importlib.util
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location('weekly_engine', ROOT/'de-client/weekly-addon/weekly_engine.py')
W = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(W)
SID = 'de-f0491f0d962c1b69e5cad997'  # Retained weekly-tool-dsh receipt session shape.
CALL = 'call_original-id:7'
MID = 'message-1'
ARGS = '{"dataset":"weekly-sales","view":"total"}'
RESULT = '{"sales":17,"refunds":2,"net":15}'
PERSONA = '你是销售助手。'
Q = '把本周销售汇总一下。'
ANSWER = '汇总好了。'
HISTORY = [{'user':'你好', 'assistant':'您好。'}, {'user':'确认口径', 'assistant':'退款按退款日统计。'}]
HOME = '/private/call-123'


def wire(x, tail=None):
    return {'model':'deployment-chat','stream':True,'stream_options':{'include_usage':True},
            'store':False,'max_completion_tokens':1024,'tools':[W.TOOL],
            'messages':[{'role':'system','content':x.sdk_persona},
                        {'role':'user','content':[{'type':'text','text':x.text}]},
                        {'role':'user','content':x.reminder}] + (tail or [])}


def stream(delta, finish):
    chunks = [{'choices':[{'index':0,'delta':{'role':'assistant', **delta},'finish_reason':None}]},
              {'choices':[{'index':0,'delta':{},'finish_reason':finish}]}]
    return b''.join(b'data: '+json.dumps(c).encode()+b'\n\n' for c in chunks)+b'data: [DONE]\n\n'


def select_tool(name='read_weekly_sales', args=ARGS):
    return stream({'tool_calls':[{'index':0,'type':'function','id':CALL,
                                  'function':{'name':name,'arguments':args}}]},'tool_calls')


def continuation(content=RESULT, cid=CALL):
    return [{'role':'assistant','content':None,'tool_calls':[{'type':'function','id':cid,
            'function':{'name':'read_weekly_sales','arguments':ARGS}}]},
            {'role':'tool','tool_call_id':cid,'content':content}]


def events(q=Q, used=True, result=RESULT):
    def event(kind, **data):
        return {'type':kind,'data':{'turn':1,**data}}
    def assistant(content, step):
        return event('assistant/message', step=step, message={'role':'assistant','content':content,
            'source':{'kind':'model','provider':'de-local','model':'deployment-chat'}})
    out = [event('agent/inbox/spliced', inserted=[{'id':MID,'content':[{'type':'text','text':q}]}]), event('turn/start')]
    if used:
        out.extend([assistant([{'type':'tool-call','id':CALL,'name':'read_weekly_sales','arguments':ARGS}],1),
                    event('tool/call', step=1, callId=CALL, name='read_weekly_sales', arguments=ARGS),
                    event('tool/result', step=1, message={'role':'tool','id':'result-1','toolCallId':CALL,
                        'isError':not result.startswith('{'),'source':{'kind':'tool','callId':CALL},'content':[{'type':'text','text':result}]})])
    out.extend([assistant([{'type':'text','text':ANSWER}],2 if used else 1),event('turn/end', reason={'kind':'completed'})])
    return out


def audit():
    base = {'sessionId':SID,'callId':CALL,'revision':2}
    return [dict(base,type='decision',allow=True),
            *[dict(base,type=t,file=f) for f in ('sales.csv','refunds.csv') for t in ('data-open','data-read')],
            dict(base,type='complete')]


class Contract(unittest.TestCase):
    def exchange(self, text=Q, history=HISTORY):
        return W._Exchange(Path(HOME), PERSONA, text, W._history(history))

    def business(self, result=RESULT):
        x = self.exchange()
        x.request(wire(x))
        x.response(select_tool())
        body = x.request(wire(x, continuation(result)))
        self.assertEqual(body['messages'][-1], continuation(result)[-1])
        x.response(stream({'content':ANSWER}, 'stop'))
        return x

    def test_confirmed_history_is_sent_in_order_without_sdk_runtime_path(self):
        x = self.exchange()
        payload = x.request(wire(x))
        self.assertIn('退款按退款日统计', x.sdk_persona)
        self.assertEqual(payload['messages'], [{'role':'system','content':PERSONA},
            {'role':'user','content':'你好'}, {'role':'assistant','content':'您好。'},
            {'role':'user','content':'确认口径'}, {'role':'assistant','content':'退款按退款日统计。'},
            {'role':'user','content':Q}])
        self.assertNotIn(HOME, json.dumps(payload))
        self.assertEqual(payload['tools'], [W.TOOL])

    def test_native_call_id_result_and_readback(self):
        x = self.business(); e = events(); a = audit()
        answer, proof = W._proof(x, SID, MID, e, a, 0)
        self.assertEqual(answer, ANSWER)
        self.assertEqual((proof['sdk_exit'], proof['session'], proof['history_pairs']), (0,SID,2))
        call, = proof['calls']
        self.assertEqual((call['id'], call['view'], call['result'], call['audit']), (CALL,'total',json.loads(RESULT),a))
        self.assertEqual(call['data_reads'], {'sales.csv':1,'refunds.csv':1})
        self.assertEqual(call['result_id'], 'result-1')

    def test_sdk_may_reencode_model_arguments_but_not_change_the_view(self):
        x = self.exchange()
        x.request(wire(x)); x.response(select_tool(args='{ "view": "total", "dataset": "weekly-sales" }'))
        tail = continuation()
        tail[0]['tool_calls'][0]['function']['arguments'] = '{"dataset":"weekly-sales","view":"region"}'
        with self.assertRaisesRegex(W.EngineError, 'MODEL_CALL_CONTEXT'):
            x.request(wire(x, tail))
        x.request(wire(x, continuation()))
        x.response(stream({'content':ANSWER}, 'stop'))
        _, p = W._proof(x, SID, MID, events(), audit(), 0)
        self.assertEqual(p['calls'][0]['id'], CALL)

    def test_native_binding_denial_retains_zero_read_evidence(self):
        result = 'ACCESS_DENIED'; x = self.business(result)
        a = [{'sessionId':SID,'callId':CALL,'type':'decision','allow':False,'code':'ACCESS_DENIED'}]
        _, p = W._proof(x, SID, MID, events(result=result), a, 0)
        self.assertEqual(p['calls'][0]['result'], result)
        self.assertTrue(p['calls'][0]['is_error'])
        self.assertEqual(p['calls'][0]['data_reads'], {})

    def test_no_tool_greeting_requires_no_native_tool_and_no_audit(self):
        text = '你好！'; x = self.exchange(text, [])
        x.request(wire(x)); x.response(stream({'content':ANSWER}, 'stop'))
        _, p = W._proof(x, SID, MID, events(text, False), [], 0)
        self.assertEqual(p['history_pairs'], 0)
        self.assertEqual(p['calls'], [])
        x = self.exchange(text, []); x.request(wire(x))
        with self.assertRaisesRegex(W.EngineError,'MODEL_TOOL_FORBIDDEN'):
            x.response(select_tool())

    def test_refuses_altered_wire_tool_and_unconfirmed_sdk_content(self):
        x = self.exchange(); body = wire(x)
        body['tools'] = [W.TOOL, {'type':'function','function':{'name':'other'}}]
        with self.assertRaisesRegex(W.EngineError,'MODEL_TOOLS'):
            x.request(body)
        body = wire(x); body['messages'][0]['content'] += 'unconfirmed history'
        with self.assertRaisesRegex(W.EngineError,'MODEL_CONTEXT'):
            x.request(body)

    def test_refuses_unknown_tool_malformed_args_and_second_call(self):
        for output in (select_tool('execute'), select_tool(args='{"dataset":"weekly-sales","view":"other"}'),
                       select_tool(args='{"dataset":"../sales","view":"total"}'),
                       select_tool(args='{"dataset":"weekly-sales","view":"total","view":"region"}')):
            with self.subTest(output=output):
                x = self.exchange(); x.request(wire(x))
                with self.assertRaises(W.EngineError): x.response(output)
        x = self.exchange(); x.request(wire(x)); x.response(select_tool())
        with self.assertRaisesRegex(W.EngineError,'MODEL_CALL_CONTEXT'):
            x.request(wire(x, continuation(cid='different-id')))
        with self.assertRaisesRegex(W.EngineError,'MODEL_RESULT'):
            x.request(wire(x, continuation('{"sales":1,"refunds":0,"net":1,"raw_rows":[1]}')))
        x.request(wire(x, continuation()))
        with self.assertRaisesRegex(W.EngineError,'MODEL_TOOL_FORBIDDEN'):
            x.response(select_tool())

    def test_refuses_mismatched_native_proof_and_unsanitized_audit(self):
        for kind in ('id','csv','extra-read','wire-result','sdk-exit','foreign-session','audit-extra-key'):
            with self.subTest(kind=kind):
                x = self.business(); e = events(); a = audit(); rc = 0
                if kind=='id': e[3]['data']['callId'] = 'different'
                if kind=='csv': a[1]['file'] = '/secret/sales.csv'
                if kind=='extra-read': a.insert(2,a[2].copy())
                if kind=='wire-result': e[4]['data']['message']['content'][0]['text'] = '{"sales":18,"refunds":2,"net":16}'
                if kind=='sdk-exit': rc = 1
                if kind=='foreign-session': a[0]['sessionId'] = 'other-session'
                if kind=='audit-extra-key': a[0]['path'] = '/secret'
                with self.assertRaises(W.EngineError): W._proof(x,SID,MID,e,a,rc)

    def test_public_input_fail_closed_before_starting_sdk(self):
        params = (Path('/active'),Path(HOME),'http://127.0.0.1:9000/v1',PERSONA,'A','A-sales','room',Q)
        with patch.object(W,'_run', side_effect=AssertionError('runtime was started')):
            for bad in ('http://localhost:9000/v1','http://127.0.0.1:65536/v1','http://user@127.0.0.1:9000/v1','http://127.0.0.1:9000/v1?x=1'):
                with self.assertRaisesRegex(W.EngineError,'MODEL_BASE'):
                    W.answer(*params[:2],bad,*params[3:],[])
            for bad in (None, [HISTORY[0]]*5,[{'user':Q,'assistant':ANSWER,'room':'other'}],[{'user':Q,'assistant':'\x00'}]):
                with self.assertRaisesRegex(W.EngineError,'HISTORY'):
                    W.answer(*params,bad)
        with patch.object(W,'_run', return_value=('text', {'sdk_exit':0})) as run:
            self.assertEqual(W.answer(*params,HISTORY), ('text', {'sdk_exit':0}))
            self.assertEqual(run.call_args.args[2], 9000)
            self.assertEqual(run.call_args.args[-1], W._history(HISTORY))

    def test_loopback_hop_keeps_headers_private_and_rejects_auth(self):
        requests = []
        reply = stream({'content':'test transport marker'}, 'stop')

        class Peer(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                requests.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        with HTTPServer(('127.0.0.1',0), Peer) as peer:
            thread = threading.Thread(target=peer.serve_forever, daemon=True)
            thread.start()
            try:
                for auth in ('None','Bearer not-a-real-secret'):
                    x = self.exchange(history=[])
                    with W._guard(peer.server_port,x,time.monotonic()+5) as url:
                        conn = http.client.HTTPConnection('127.0.0.1', int(url.split(':')[-1].split('/')[0]), timeout=3)
                        try:
                            conn.request('POST','/v1/chat/completions',json.dumps(wire(x)),{'Authorization':auth})
                            res = conn.getresponse(); raw = res.read()
                            if auth == 'None':
                                self.assertEqual((res.status,raw,x.reply),(200,reply,'test transport marker'))
                            else:
                                self.assertEqual((res.status,x.error),(403,'UNEXPECTED_AUTH'))
                        finally:
                            conn.close()
                request, = requests
                self.assertEqual(request[0],'/v1/chat/completions')
                self.assertNotIn('Authorization',request[1])
                self.assertNotIn(HOME,json.dumps(request[2]))
            finally:
                peer.shutdown(); thread.join(2)


if __name__ == '__main__':
    unittest.main()
