import sys,tempfile,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_turn_host import DEFAULT,revision_digest,TurnHost,Peer
from resident_capability import validate
from model_bridge import ModelBridge
from unittest.mock import patch
import online_model

class Budget100(unittest.TestCase):
    def test_real_bridge_fake_transport(self):
        p=validate(DEFAULT|dict(model='online',limit=100))
        with self.assertRaises(ValueError):validate(p|dict(limit=101))
        with tempfile.TemporaryDirectory() as tmp,patch.object(online_model.llm,'_config',return_value=('/v1/chat/completions','fixture-secret-xyz')),patch.object(online_model.llm,'_post',return_value=b'{"model":"gpt-6.2-sol","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"ok"}}]}') as post:
            d=Path(tmp)/'employee';d.mkdir()
            rec=dict(profile=p,digest=revision_digest(p))
            with self.assertRaises(ValueError):ModelBridge(d,rec['digest'],'online',101)
            for start,end in [(0,55),(55,100)]:
                with TurnHost(Peer(),d,rec) as host:
                    host.resume(time.time()+120)
                    for i in range(start,end):
                        job=dict(origin='m-budget'+str(i),messages=[dict(role='system',content='base'),dict(role='user',content='test')])
                        self.assertEqual(host.respond(job)['text'],'ok')
                    self.assertEqual(host.bridge.used(),end)
                    if end==100:
                        with self.assertRaisesRegex(ValueError,'MODEL_LIMIT'):host.respond(job|dict(origin='m-over'))
            self.assertEqual(post.call_count,100)
            import json
            packet=json.loads(post.call_args.args[2]);self.assertEqual(packet['model'],'gpt-6.2-sol')
            for key in ('soul','agent','memory','rules'):
                self.assertIn(key.upper()+'.md：'+p[key],packet['messages'][0]['content'])
            host.remove_workspace()
if __name__=='__main__':unittest.main()
