"""Contract and installed-binary checks; the integration peer is scripted, not inference."""
import http.client
import http.server
import importlib.util
import json
import os
from pathlib import Path
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
ENGINE = ROOT / 'de-client/employee/engine.py'

def module():
    spec = importlib.util.spec_from_file_location('installed_dm_engine', ENGINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

class Contract(unittest.TestCase):
    def test_public_entrypoint(self):
        self.assertTrue(ENGINE.is_file(), 'installed DM engine is missing')
        import inspect
        self.assertEqual(list(inspect.signature(module().answer).parameters),
                         ['active','home','model_base','persona','org','employee','room','text'])

    def test_bad_urls_denied_before_boot(self):
        for url in ('https://127.0.0.1:22/v1', 'http://localhost:80/v1',
                    'http://127.0.0.1:23/v1?x', 'http://127.0.0.1:65536/v1',
                    'http://127.0.0.1:0/v1', 'http://user@127.0.0.1:80/v1'):
            with self.subTest(url=url), self.assertRaisesRegex(RuntimeError, '^MODEL_BASE$'):
                module().answer(Path('/unused'),Path('/unused'),url,'Test','A','A-sales','room','Hi')

    def test_only_installed_persona_and_dm_reach_peer(self):
        from pathlib import PurePosixPath
        e=module(); home=PurePosixPath('/state/private-turn'); q='测试'; persona='岗位：销售'; sysmsg={'role':'system','content':persona}; user={'role':'user','content':q}
        reminder={'role':'user','content':'<system-reminder>\nThe following information describes your current session:\n\nCurrent working directory: "/state/private-turn".\n</system-reminder>'}
        packet=dict(model='deployment-chat',stream=True,messages=[sysmsg,reminder,user]);wire=json.loads(e._model_packet(packet,q,persona,home));self.assertEqual(wire['messages'],[sysmsg,user]);self.assertNotIn(str(home),json.dumps(wire))
        for invalid in (dict(packet,messages=[sysmsg,{'role':'user','content':'unrelated text'},user]), dict(packet,tools=[{'type':'function'}]), dict(packet,messages=[{'role':'system','content':'different'},user])):
            with self.assertRaises(e.EngineError):e._model_packet(invalid,q,persona,home)

    def test_guard_never_strips_offered_tools(self):
        engine = module()
        base = {'model':'deployment-chat','stream':True,'messages':[{'role':'user','content':'Hello'}]}
        engine._check_request(base,'Hello')
        for extra in ({'tools':[{'type':'function'}]}, {'functions':[{}]}, {'tool_choice':'required'},
                      {'messages':[{'role':'user','content':'different'}]}):
            with self.subTest(extra=extra), self.assertRaises(RuntimeError):
                engine._check_request(dict(base, **extra),'Hello')


@unittest.skipUnless(os.environ.get('DM_ENGINE_TEST_ACTIVE'), 'requires a verified installed tree in a private loopback namespace')
class Installed(unittest.TestCase):
    def test_offered_builtin_never_reaches_model(self):
        # The fd is listening but never accepts: any forwarding leaves a pending connection.
        import select
        import socket
        with socket.socket() as probe:
            probe.bind(('127.0.0.1',0)); probe.listen(1)
            with module()._guard(probe.getsockname()[1],'Hello',time.monotonic()+3) as (url,state):
                client=http.client.HTTPConnection('127.0.0.1',int(url.split(':')[-1].split('/')[0]),timeout=2)
                try:
                    body={'model':'deployment-chat','stream':True,'messages':[{'role':'user','content':'Hello'}],
                          'tools':[{'type':'function','function':{'name':'fixture_tool'}}]}
                    client.request('POST','/v1/chat/completions',json.dumps(body),{'Authorization':'None'})
                    self.assertEqual(client.getresponse().status,403)
                    self.assertEqual((state['error'],state['requests']),('TOOLS_PRESENT',0))
                    self.assertFalse(select.select([probe],[],[],0)[0])
                finally: client.close()

    def test_real_one_turn(self):
        text = 'Return the synthetic room marker DM-CHECK.'
        persona = 'You are a synthetic isolated test employee.'
        output = 'DM-CHECK'
        observations = []
        class Peer(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                observations.append((self.path, self.headers.get('Authorization'), body))
                chunks = []
                for delta, why in [({'role':'assistant','content':output},None),({},'stop')]:
                    chunk = {'id':'chatcmpl-fixture','object':'chat.completion.chunk','created':1,'model':'deployment-chat',
                             'choices':[{'index':0,'delta':delta,'finish_reason':why}]}
                    chunks.append('data: '+json.dumps(chunk)+'\n\n')
                data = (''.join(chunks)+'data: [DONE]\n\n').encode()
                self.send_response(200); self.send_header('Content-Type','text/event-stream'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
        with http.server.HTTPServer(('127.0.0.1',0),Peer) as peer:
            thread = threading.Thread(target=peer.serve_forever,daemon=True); thread.start()
            try:
                result, stats = module().answer(Path(os.environ['DM_ENGINE_TEST_ACTIVE']),Path(os.environ['DM_ENGINE_TEST_HOME']),
                    f'http://127.0.0.1:{peer.server_port}/v1',persona,'A','A-sales','room-1',text)
            finally:
                peer.shutdown(); thread.join(2)
        self.assertEqual(len(observations),1)
        path, auth, body = observations[0]
        self.assertEqual(path,'/v1/chat/completions'); self.assertIsNone(auth)
        self.assertEqual(body['model'],'deployment-chat'); self.assertIs(body['stream'],True); self.assertFalse(body.get('tools'))
        self.assertIn(text,json.dumps(body['messages'])); self.assertIn(persona,json.dumps(body['messages']))
        self.assertEqual(result,output); self.assertEqual(stats['sdk_exit'],0); self.assertEqual(stats['finish'],'completed')
        self.assertEqual(stats['cli_version'],'0.2.3-alpha.3'); self.assertEqual(stats['runtime_name'],'deepseek-harness-sdk-runtime')
        self.assertTrue(stats['session'] and stats['message_id']); print(json.dumps(stats,sort_keys=True))

if __name__=='__main__': unittest.main(verbosity=2)
