"""Actual loopback HTTP requests to real admin/member handlers, no WSL, no model."""
import http.client,json,socket,sys,tempfile,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import onboard
from onboard_control import member_web,Hop

def freeport():
    with closing(socket.socket()) as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

def req(port,method,path,headers=None,obj=None):
    with closing(http.client.HTTPConnection('127.0.0.1',port,timeout=4)) as h:
        h.request(method,path,body=None if obj is None else json.dumps(obj).encode(),headers=headers or {});r=h.getresponse();return r.status,r.read(),dict(r.getheaders())

class Routes(unittest.TestCase):
    def test_admin_origin_and_saved_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'onboard.html').write_text('<title>Fixture</title>');port=freeport();d=onboard.Deployment(root,'rehearse',port,True);d.control.start=Mock()
            with patch.object(onboard,'HERE',root),onboard.admin_server(d) as url:
                o=url.rstrip('/');h={'Content-Type':'application/json','Origin':o,'Sec-Fetch-Site':'same-origin'};cfg={'name':'小禾','server':'wsl-local','capability':'intro'};payload=dict(revision=0,config=cfg)
                self.assertEqual(req(port,'POST','/api/save',dict(h,Origin='http://untrusted.invalid'),payload)[0],403)
                self.assertEqual(req(port,'POST','/api/save',h,payload)[0],200);s=json.loads(req(port,'GET','/api/state')[1]);self.assertEqual(s['config'],cfg);self.assertEqual(s['phase'],'saved')
                nav={'Sec-Fetch-Site':'same-origin','Sec-Fetch-Mode':'navigate','Sec-Fetch-Dest':'document'};self.assertEqual(req(port,'GET','/im/start',nav)[0],409)
                self.assertEqual(req(port,'POST','/api/onboard',h,dict(revision=0))[0],409)
                for _ in range(2):self.assertEqual(req(port,'POST','/api/onboard',h,dict(revision=1))[0],202)
                d.control.start.assert_called_once_with(cfg);self.assertEqual(req(port,'GET','/api/state',{'Host':'elsewhere'})[0],403)
    def test_native_navigation_ticket_does_not_open_admin_or_api(self):
        hop=Hop();port=freeport();seat=Mock()
        with patch.object(onboard.live_web,'_assets',return_value={'index.html':b'asset'}),member_web(seat,port,hop):
            h={'Sec-Fetch-Site':'same-site','Sec-Fetch-Mode':'navigate','Sec-Fetch-Dest':'document'}
            self.assertEqual(req(port,'GET','/start',h)[0],403);token=hop.issue();u='/entry/'+token
            self.assertEqual(req(port,'GET',u,dict(h,**{'Sec-Fetch-Site':'cross-site'}))[0],403);status,body,headers=req(port,'GET',u,h);self.assertEqual(status,200);self.assertIn('HttpOnly',headers['Set-Cookie']);self.assertIn(b'cumora.auth.company',body)
            self.assertEqual(req(port,'GET',u,h)[0],403);self.assertEqual(req(port,'GET','/api/participants',h)[0],403);seat.call.assert_not_called()
if __name__=='__main__':unittest.main()
