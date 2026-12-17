from pathlib import Path
import sys,time,tempfile,unittest,json
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_turn_host import Peer,TurnHost,DEFAULT,revision_digest
class AgentTest(unittest.TestCase):
 def test_loop(self):
    with tempfile.TemporaryDirectory() as d:
        p=DEFAULT|dict(model='online',limit=4)
        with TurnHost(Peer(),Path(d),dict(profile=p,digest=revision_digest(p))) as h:
            h.resume(time.time()+75);calls=[]
            def model(mid,rows):
                calls.append(rows)
                return ['{"tool":"fetch","arg":"https://top.baidu.com/board?tab=realtime"}','{"tool":"final","arg":"测试结果"}'][len(calls)-1]
            h.bridge._infer=model
            with patch('public_web.fetch',return_value='公开页面标记'):
                result=h.respond(dict(origin='m-news',messages=[dict(role='system',content='base'),dict(role='user',content='能帮我获取百度热搜吗？')]))
            self.assertIn('公开页面标记',str(calls[-1]));self.assertIn('top.baidu.com',result['text'])
            self.assertEqual(h.bridge.activity()['messages'],1);self.assertEqual(h.bridge.used(),2)
            self.assertEqual(h.bridge.activity()['tools'][0]['tool'],'fetch')
 def test_scope(self):
    from public_web import fetch
    for url in ['https://127.0.0.1','https://top.baidu.com@localhost/','file:///etc/passwd','https://top.baidu.com/board?tab=realtime&data=secret']:
        with self.assertRaises(ValueError):fetch(url)
if __name__=='__main__':unittest.main()
