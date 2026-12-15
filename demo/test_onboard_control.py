"""Server boundary: no WSL boot, browser or external model in this suite."""
import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parent))
from onboard_control import Control,Error,ScopedWeb,ScopedProvider,Hop
import live_provider as model

class Tests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        self.start=Mock();self.c=Control(self.root,'real',True,self.start);self.config=dict(name='销售顾问小禾',server='wsl-local',capability='weekly')
    def test_validate_then_install_explicitly_and_once(self):
        self.assertEqual(self.c.state()['phase'],'draft');self.assertRaises(Error,self.c.onboard,0)
        s=self.c.save(0,self.config);self.assertEqual(s['config'],self.config);self.start.assert_not_called()
        self.assertRaises(Error,self.c.save,0,self.config);self.assertRaises(Error,self.c.onboard,0)
        self.c.onboard(s['revision']);self.c.onboard(s['revision']);self.start.assert_called_once();self.assertRaises(Error,self.c.save,s['revision'],self.config)
        self.assertIsNone(self.c.state()['chat_url']);self.c.fail('NO_HEARTBEAT');self.assertEqual(self.c.state()['phase'],'error');self.assertIsNone(self.c.state()['chat_url'])
    def test_no_arbitrary_target_or_identity(self):
        for delta in ({'server':'192.0.2.1'},{'capability':'shell'},{'name':'<script>'},{'name':'  A'},{'command':'sh'}):self.assertRaises(Error,self.c.save,0,self.config|delta)
        self.assertEqual(self.c.state()['revision'],0);self.start.assert_not_called()
    def test_scoped_message_gates_before_native_write(self):
        seat=Mock();p=ScopedProvider(self.root,self.root/'test.sqlite','intro');w=ScopedWeb(seat,p)
        req=dict(op='native_web',action='rest',method='POST',target='/api/conversations/room/messages',body={'body':model.REGION_TEXT});self.assertEqual(w.call(req)['data']['status'],422);seat.call.assert_not_called();self.assertRaises(model.ProviderError,p.accept,'m-any',model.TOTAL_TEXT)
    def test_one_time_member_navigation(self):
        h=Hop();a=h.issue();b=h.issue();self.assertFalse(h.take('other'));self.assertTrue(h.take(b));self.assertFalse(h.take(b));self.assertTrue(h.take(a))

if __name__=='__main__':unittest.main()
