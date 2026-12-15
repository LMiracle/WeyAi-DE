"""Local-only spending-boundary tests; never read real keys or use a network."""
import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch, Mock
sys.path.insert(0,str(Path(__file__).resolve().parent))
import live_provider as p
from presentation_gateway import Presentation
from test_live_provider import request, response, KNOWN

class PresentationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.folder=Path(tmp.name)
        self.g=Presentation(self.folder,self.folder/'session.sqlite')
        self.cfg=patch.object(p,'_config',return_value=('/v1/chat/completions','fake-key')).start();self.addCleanup(patch.stopall)
        self.post=patch.object(p,'_post',return_value=json.dumps(response()).encode()).start()
    def test_repeated_manual_sends_over_old_limit(self):
        for i in range(7):
            self.g.accept('m-'+str(i),p.HELLO_TEXT)
            self.g.complete(request());self.assertRaises(p.ProviderError,self.g.complete,request())
        self.assertEqual(self.post.call_count,7);self.assertEqual(self.g.attempts(),7)
        self.assertRaises(p.ProviderError,self.g.accept,'m-0',p.HELLO_TEXT)
    def test_no_manual_post_no_network_unknown_question_no_grant(self):
        self.assertRaises(p.ProviderError,self.g.complete,request());self.assertRaises(p.ProviderError,self.g.accept,'m-x','private')
        self.g.accept('m-a',p.TOTAL_TEXT);self.assertRaises(p.ProviderError,self.g.complete,request());self.post.assert_not_called()
    def test_ambiguous_failure_spent_no_replay(self):
        self.g.accept('m-f',p.HELLO_TEXT);self.post.side_effect=TimeoutError
        for _ in range(2):self.assertRaises(p.ProviderError,self.g.complete,request())
        again=Presentation(self.folder,self.folder/'session.sqlite');self.assertRaises(p.ProviderError,again.accept,'m-f',p.HELLO_TEXT)
        self.assertEqual(again.attempts(),1);self.post.assert_called_once()
    def test_tool_continuation_is_tied_to_one_turn(self):
        self.g.accept('m-a',p.TOTAL_TEXT);self.post.return_value=json.dumps(response(view='total')).encode()
        msg=self.g.complete(request(p.TOTAL_TEXT))['choices'][0]['message']; cid=msg['tool_calls'][0]['id']
        body=request(p.TOTAL_TEXT);body['messages'] += [msg,dict(role='tool',tool_call_id=cid,content=json.dumps(KNOWN))];self.post.return_value=json.dumps(response()).encode()
        self.g.complete(body);self.assertRaises(p.ProviderError,self.g.complete,body)
        self.g.accept('m-b',p.TOTAL_TEXT);self.assertRaises(p.ProviderError,self.g.complete,body);self.assertEqual(self.g.attempts(),2)

if __name__=='__main__':unittest.main()
