import http.client, json, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

class AdminTest(unittest.TestCase):
    def test_process_isolation(self):
        with subprocess.Popen([sys.executable, '-IB', str(ROOT/'de-server/resident/admin.py')],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
            try:
                assert p.stdout is not None and p.stdin is not None
                ready=json.loads(p.stdout.readline())
                host='127.0.0.1:'+str(ready['port'])
                c=http.client.HTTPConnection(host,timeout=3)
                def call(method,path,headers):
                    c.request(method,path,b'{}' if method=='POST' else None,headers)
                    r=c.getresponse(); data=r.read(); c.close(); return r.status,data
                token={'Authorization':'Bearer '+ready['grant']}
                self.assertEqual(call('GET','/state',{})[0],403)
                self.assertEqual(call('POST','/retire',dict(token,Origin='https://invalid.example'))[0],403)
                self.assertEqual(call('GET','/state',dict(token,Host='fake.local'))[0],403)
                p.stdin.write(b'{"status":"draft"}\n'); p.stdin.flush()
                code,b=call('GET','/state',token)
                self.assertEqual((code,json.loads(b)),(200,{'status':'draft'}))
                self.assertEqual(json.loads(p.stdout.readline()),['state',{}])
                self.assertNotIn(ready['grant'].encode(),b)
            finally:
                if p.poll() is None:p.terminate()
                p.wait(timeout=5)

    def test_restart_admin_retains_runtime(self):
        sys.path.insert(0,str(ROOT/'de-server/resident'))
        from control import Admin
        from urllib.parse import urlsplit
        seen=[]
        def dispatch(op,body):
            seen.append((op,body))
            return dict(revision=len(seen))
        with Admin(dispatch) as admin:
            for expected in (1,2):
                u=urlsplit(admin.start())
                c=http.client.HTTPConnection(u.netloc,timeout=3)
                c.request('POST','/pause',json.dumps({'revision':expected}),
                          {'Origin':'http://'+u.netloc,'Authorization':'Bearer '+u.fragment,
                           'Content-Type':'application/json'})
                response=c.getresponse()
                self.assertEqual(response.status,200)
                self.assertEqual(json.loads(response.read()),{'revision':expected})
                c.close()
                admin.stop()
                with self.assertRaises(OSError):
                    http.client.HTTPConnection(u.netloc,timeout=1).connect()
        self.assertEqual(seen,[('pause',{'revision':1}),('pause',{'revision':2})])

if __name__=='__main__':unittest.main()
