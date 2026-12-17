import sys, tempfile, unittest, threading, concurrent.futures, json, http.client
from pathlib import Path
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'de-server/resident'))
from directory_store import Directory
from control import Admin

class Lifecycle(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory(dir=ROOT/'dist')
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/'control.sqlite'
        self.events=[]
        self.live='draft'
        self.identity='device-A'
        self.dir=self.open()

    def open(self):
        return Directory(self.path,self.execute,lambda p:p)

    def execute(self,action,record):
        if action=='chat':return {'imUrl':'http://127.0.0.1:41234/enter/one'}
        if action!='state':self.events.append(action)
        self.live={'onboard':'running','pause':'paused','resume':'running','retire':'retired'}.get(action,self.live)
        return dict(status=self.live,device=self.identity,heartbeat='now',workspace='persistent',
                    digest=record['digest'],used=0)

    def save(self):
        before=self.dir('state',{})
        p=before['profile'] | {'name':'林溪'}
        return self.dir('save',dict(revision=before['revision'],profile=p))

    def test_reopen_no_auto_onboard(self):
        s=self.save()
        self.dir=self.open()
        self.assertEqual(self.dir('state',{}),s)
        self.assertEqual(self.events,[])
        self.assertNotIn('2026-12-01',json.dumps(s))
        with self.assertRaisesRegex(ValueError,'STALE'):self.dir('onboard',{'revision':s['revision']-1})
        self.assertEqual(self.events,[])
        for op,expected in [('onboard','running'),('pause','paused'),('resume','running'),('restart','running'),('retire','retired')]:
            s=self.dir(op,{'revision':s['revision']})
            self.assertEqual(s['status'],expected)
            self.dir=self.open()
            self.assertEqual(self.dir('state',{})['status'],expected)
        self.assertEqual(self.events,['onboard','pause','resume','restart','retire'])
        self.assertNotIn('table',s)
        with self.assertRaisesRegex(ValueError,'TRANSITION'):self.dir('resume',{'revision':s['revision']})

    def test_lost_response_never_replays(self):
        s=self.save()
        def lost(op,record):
            self.execute(op,record)
            raise TimeoutError()
        with self.assertRaises(TimeoutError):Directory(self.path,lost,lambda x:x)('onboard',{'revision':s['revision']})
        self.assertEqual(self.open()('state',{})['status'],'unknown')
        with self.assertRaises(ValueError):self.open()('onboard',{'revision':s['revision']})
        self.assertEqual(self.events,['onboard'])

    def test_wrong_device_and_unsafe_payload(self):
        s=self.save()
        with self.assertRaises(ValueError):self.dir('save',dict(revision=s['revision'],profile=s['profile']|{'model':'online'},csv=None))
        s=self.dir('onboard',{'revision':s['revision']})
        self.identity='wrong'
        self.assertEqual(self.dir('state',{})['status'],'unknown')
        with self.assertRaises(ValueError):self.dir('retire',{'revision':s['revision']})
        self.assertEqual(self.events,['onboard'])

    def test_admin_restart_real_http(self):
        with Admin(self.dir) as a:
            def call(op,obj=None):
                u=urlsplit(a.start()); c=http.client.HTTPConnection(u.netloc,timeout=5)
                c.request('GET' if obj is None else 'POST','/'+op,None if obj is None else json.dumps(obj),
                          {'Origin':'http://'+u.netloc,'Authorization':'Bearer '+u.fragment,'Content-Type':'application/json'})
                r=c.getresponse();d=json.loads(r.read());c.close();self.assertEqual(r.status,200,d);return d
            s=call('state'); p=s['profile']|{'name':'销售小林','memory':'仅此账号'}
            saved=call('save',dict(profile=p,revision=s['revision']))
            a.stop();self.assertEqual(call('state'),saved)
            self.assertEqual(saved['profile'],p)

if __name__=='__main__':unittest.main()
