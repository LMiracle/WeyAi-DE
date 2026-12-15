"""HTTP gateway and real clean Cumora: no installation, model requests or test secret output."""
from contextlib import closing
from pathlib import Path
import http.client
import json
import sys
import threading
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import launch

class Operator(unittest.TestCase):
    def test_interactive_config(self):
        with launch.environment() as seat,launch.Http(('127.0.0.1',0),launch.Page) as srv:
            srv.seat=seat;srv.hostport=f'127.0.0.1:{srv.server_port}';srv.stopping=threading.Event()
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            def post(obj,origin=None,host=None):
                headers={'Content-Type':'application/json','Origin':origin or 'http://'+srv.hostport,'Host':host or srv.hostport}
                with closing(http.client.HTTPConnection('127.0.0.1',srv.server_port,timeout=10)) as conn:
                    conn.request('POST','/api',launch.encoded(obj),headers);r=conn.getresponse();return r.status,json.loads(r.read())
            try:
                self.assertEqual(post({'op':'state'})[1]['data']['phase'],'draft')
                self.assertEqual(post({'op':'approve','revision':0})[1]['error'],'SAVE_REQUIRED')
                self.assertEqual(post({'op':'save','owner':'not-a-member'})[1]['error'],'OWNER_UNKNOWN')
                self.assertEqual(post({'op':'save','owner':'A-peer'},origin='http://example.invalid')[0],403)
                self.assertEqual(post({'op':'state'},host='example.invalid')[0],403)
                self.assertEqual(post({'op':'_audit'})[0],404)
                self.assertEqual(post({'op':'save','owner':'A-peer'})[1]['data']['revision'],1)
                self.assertEqual(post({'op':'approve','revision':1})[1]['data']['phase'],'approved')
                self.assertEqual(post({'op':'save','owner':'A-backup'})[1]['data']['phase'],'saved')
                self.assertEqual(post({'op':'deploy','revision':1})[1]['error'],'REVISION_CHANGED')
                self.assertEqual(post({'op':'deploy','revision':2})[1]['error'],'APPROVAL_REQUIRED')
                for actor in ('A-requester','A-backup','A-peer'):
                    self.assertEqual(post({'op':'history','actor':actor})[1]['data']['rows'],[])
                self.assertFalse(post({'op':'state'})[1]['data']['installed'])
                launch.stop(srv.server_port);self.assertTrue(srv.stopping.is_set())
            finally:srv.shutdown();t.join(4)

if __name__=='__main__':unittest.main(verbosity=2)
