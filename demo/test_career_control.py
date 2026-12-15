"""Control/API boundaries without WSL or model spending. Integration runs separately."""
from contextlib import closing
import http.client,json,socket,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parent))
from career_admin import CareerControl,admin,MemberGate,proof_matches,Error
from onboard_control import Hop

PROFILE='9'*64
PROOF=dict(display_name='小禾',employee='A-sales',device='comp-one',profile=PROFILE,ssh_verified=True,heartbeat=True)

def payload():return dict(revision=1,confirm=True,profile=PROFILE,device='comp-one')

class Tests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name);self.cancel=Mock();self.c=CareerControl(self.root,'real',True,Mock(),self.cancel)
    def online(self):
        self.c.save(0,dict(name='小禾',capability='weekly',server='wsl-local'));self.c.onboard(1);self.c.change(phase='online',proof=PROOF,chat_url='/im/start')
    def test_exact_deployment_and_explicit_confirmation(self):
        self.online()
        for edit in [dict(confirm=False),dict(confirm=1),dict(device='other'),dict(profile='0'*64),dict(revision=0),dict(path='/')]:
            with self.assertRaises(Error):self.c.retire(payload()|edit)
        self.assertEqual(self.c.state()['phase'],'online');self.cancel.assert_not_called()
        self.assertEqual(self.c.retire(payload())['phase'],'offboarding');self.assertIsNone(self.c.state()['chat_url']);self.c.retire(payload());self.cancel.assert_called_once();self.assertRaises(Error,self.c.onboard,1)
    def test_missing_cleanup_evidence_cannot_complete(self):
        r={k:True for k in ['agent_stopped','workspace_removed','install_removed','device_revoked','history_preserved']};r.update(org='A',employee='A-sales',device='comp-one',profile=PROFILE)
        self.assertTrue(proof_matches(PROOF,r));self.assertFalse(proof_matches(PROOF,r|{'workspace_removed':False}));self.assertFalse(proof_matches(PROOF,r|{'device':'comp-other'}));self.assertFalse(proof_matches(PROOF,r|{'agent_stopped':1}))
    def test_closed_session_forbids_old_tab_send_not_history(self):
        allow=Mock(return_value=True);inner=Mock();g=MemberGate(inner,allow);p=dict(op='native_web',action='rest',method='POST',target='/api/conversations/abc/messages',body={'body':'ask'});g.call(p);inner.call.assert_called_once();inner.reset_mock();allow.return_value=False
        self.assertEqual(g.call(p)['data']['status'],410);inner.call.assert_not_called();g.call(p|{'method':'GET','body':None});inner.call.assert_called_once()
    def test_real_api_forbids_cross_origin_offboard(self):
        self.online();fake=Mock(control=self.c,hop=Hop());sock=socket.socket();sock.bind(('127.0.0.1',0));fake.port=sock.getsockname()[1];sock.close();fake.page=b'<title>fixture</title>'
        with admin(fake):
            def post(origin,obj):
                with closing(http.client.HTTPConnection('127.0.0.1',fake.port,timeout=3)) as h:
                    h.request('POST','/api/offboard',json.dumps(obj),{'Origin':origin,'Sec-Fetch-Site':'same-origin','Content-Type':'application/json'});r=h.getresponse();return r.status,json.loads(r.read())
            local='http://127.0.0.1:'+str(fake.port);self.assertEqual(post('http://another.invalid',payload())[0],403);self.assertNotEqual(post(local,payload()|{'device':'not-mine'})[0],202);self.cancel.assert_not_called();status,state=post(local,payload());self.assertEqual(status,202);self.assertEqual(state['phase'],'offboarding');self.cancel.assert_called_once()
if __name__=='__main__':unittest.main()
