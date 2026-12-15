"""No credential access and no network. Test boundaries independently of live acceptance."""
import os, sys, unittest, tempfile, json
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/p) for p in ('de-server/pilot','de-server/sales','deploy/pilot-suite','demo')]
import sales_model as local
import menu


class Routes(unittest.TestCase):
    def test_explorer_no_ollama_path(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as folder:
            target=Path(folder)/'Programs/Ollama/ollama.exe'
            target.parent.mkdir(parents=True);target.touch()
            with patch.dict(os.environ,{'LOCALAPPDATA':folder,'PATH':''},clear=True):
                self.assertEqual(Path(local.ollama_executable()),target)
                target.unlink()
                with self.assertRaisesRegex(ValueError,'OLLAMA_MISSING'):local.ollama_executable()

    def test_mode_explicit_no_default_charge(self):
        with patch('builtins.print'),patch('subprocess.call',return_value=0) as launch:
            for choice,expected in [('',False),('1',False),('2',False),('3',True)]:
                with patch('builtins.input',return_value=choice):self.assertEqual(menu.main([]),0)
                self.assertEqual('--online' in launch.call_args.args[0],expected)
            self.assertEqual(launch.call_count,4)
            for choice in ('0','x'):
                with patch('builtins.input',return_value=choice):menu.main([])
            self.assertEqual(launch.call_count,4)

    def test_projection_not_examples(self):
        import online_model as online
        msgs=[{'role':'system','content':'private profile'}, {'role':'user','content':'我的周报草稿是晴天'},
              {'role':'assistant','content':'晴天'}, {'role':'user','content':'请润色成简洁标题'}]
        packet=online.project(msgs)
        self.assertEqual(packet['messages'][1:],msgs[1:])
        self.assertNotIn('private profile',str(packet));self.assertNotIn('tools',packet)
        self.assertFalse(packet['store']);self.assertEqual(packet['model'],'gpt-6.2-sol')
        for bad in [msgs[:-1],msgs+[{'role':'tool','content':'{}'}],msgs[:1]+msgs[1:3]*5+msgs[-1:],
                    msgs[:1]+[dict(msgs[-1],recipient='other')],msgs[:1]+[dict(role='user',content='')]]:
            with self.assertRaises(ValueError):online.project(bad)

    def test_credential_scope_and_tool_denial(self):
        import online_model as online,live_provider as llm
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as folder:
            with self.assertRaises(llm.ProviderError):online.Online(Path(folder))
        with self.assertRaises(llm.ProviderError):
            llm._response(b'{"choices":[{"finish_reason":"tool_calls","message":{"role":"assistant","tool_calls":[]}}]}','not-used',None)
        with self.assertRaises(llm.ProviderError):
            llm._response(b'{"model":"different","choices":[]}', 'not-used',None)

    def test_online_worker_pinned_no_sample_data(self):
        import pilot_bundle as bundle
        files=bundle.read_online()
        self.assertFalse(any(n.endswith('.csv')for n in files))
        self.assertIn(b'ONLINE_RULE',files['tenant_worker.py'])
        self.assertNotEqual(bundle.ONLINE_PIN['worker'],bundle.PINS['1.0.0']['worker'])
        import pilot_model
        box=pilot_model.Mailbox(online=True);self.assertGreater(box.wait_seconds,14)
        box.seal();self.assertIsNone(box.take()['work']);self.assertFalse(box.finish({})['recorded'])

    def test_same_body_foreign_origin_rejected(self):
        import pilot_model,online_model as online
        box=pilot_model.Mailbox(online=True);box.admit('m-first','相同的正文')
        post=dict(model='deployment-chat',stream=True,origin='m-foreign',messages=[dict(role='user',content='相同的正文')])
        with self.assertRaisesRegex(ValueError,'WRONG_QUESTION'):box.publish(post)
        post.update(origin='m-first',tools=[{}])
        with self.assertRaisesRegex(ValueError,'ONLINE_TEXT_ONLY'):box.publish(post)
        self.assertEqual(box.calls,[])
        box.seal()
        with self.assertRaisesRegex(ValueError,'DEPARTURE_FENCED'):box.admit('m-first','相同的正文')

    def test_count_timeout_duplicate_and_retirement(self):
        import online_model as online,live_provider as llm,threading
        job=dict(origin='m-first',messages=[dict(role='system',content='private'),dict(role='user',content='帮我润色')])
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as folder, patch.object(llm,'_config',return_value=('/v1/chat/completions','fixture-only-secret')),patch.object(llm,'_post',side_effect=TimeoutError) as post:
            remote=online.Online(ROOT,Path(folder))
            with self.assertRaisesRegex(ValueError,'MODEL_TIMEOUT'):remote.infer(job)
            with self.assertRaisesRegex(ValueError,'DUPLICATE_ORIGIN'):remote.infer(job)
            for mid in ('m-b','m-c','m-d'):
                with self.assertRaisesRegex(ValueError,'MODEL_TIMEOUT'):remote.infer(dict(job,origin=mid))
            with self.assertRaisesRegex(ValueError,'ONLINE_LIMIT'):remote.infer(dict(job,origin='m-e'))
            self.assertEqual(post.call_count,4);self.assertEqual(remote.stats['accepted'],0)
            self.assertTrue(all('fixture-only-secret' not in p.read_text() for p in Path(folder).glob('*.json')))
            remote.close()
            with self.assertRaisesRegex(ValueError,'ONLINE_STOPPED'):remote.infer(job)

    def test_inflight_close_no_late_answer(self):
        import online_model as online,live_provider as llm,threading
        entered=threading.Event();disconnected=threading.Event();codes=[]
        def held(path,key,wire,deadline,cancel):
            entered.set();cancel._stopped.wait(3)
            if cancel.is_set():disconnected.set()
            raise TimeoutError()
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as folder, patch.object(llm,'_config',return_value=('/v1/chat/completions','fixture-only-secret')),patch.object(llm,'_post',side_effect=held) as post:
            remote=online.Online(ROOT,Path(folder))
            def run():
                try:remote.infer(dict(origin='m-a',messages=[dict(role='system',content='private'),dict(role='user',content='文字')]))
                except ValueError as e:codes.append(str(e))
            worker=threading.Thread(target=run);worker.start();self.assertTrue(entered.wait(3));remote.close();worker.join(3)
            self.assertTrue(disconnected.wait(3) and not worker.is_alive());self.assertIn(codes[0],('MODEL_TIMEOUT','ONLINE_STOPPED'))
            self.assertEqual((post.call_count,remote.stats['accepted']),(1,0))

    def test_online_workspace_matches_retirement_reader(self):
        import ast,pilot_bundle
        files=pilot_bundle.read_online()
        def binding(archive):
            tree=ast.parse(archive['tenant_worker.py'])
            row,=[n for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='binding' for t in n.targets)]
            return ast.unparse(row.value)
        self.assertEqual(binding(files),binding(pilot_bundle.read()))
        self.assertEqual(files['tenant_retire.py'],pilot_bundle.read()['tenant_retire.py'])
        self.assertIn(b'len(scope) == 4',files['tenant_retire.py'])

if __name__=='__main__':unittest.main()
