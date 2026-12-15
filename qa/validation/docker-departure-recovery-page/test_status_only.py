"""An accepted Docker departure remains queryable after the target disables further execution."""
import sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent/'docker-departure-control'))
import test_admission_http as fx
from store import Problem

class PostShutdown(unittest.TestCase):
    def setUp(self):
        self.f=f=fx.AdmissionHttp('test_pairing_grant_alone_does_not_allow_retirement');f.resolve_reader=lambda _:self.only;f.setUp();self.addCleanup(f.doCleanups);self.reads=[]
        class Reader:
            docker_departure_protocol='de-docker-retire/1'
            def departure_status(_,ticket,signature):
                self.reads.append(ticket['request_id']);return f.peer.departure_status(ticket,signature)
        self.only=Reader()
    def test_status_only_handler_can_finish_existing_original_but_never_start(self):
        f=self.f
        with patch('docker_control.make_target',return_value=self.only):
            self.assertEqual(f.post(f.route,f.body),(409,{'error':'DOCKER_DEPARTURE_UNSUPPORTED'}));self.assertEqual(f.case.counts(),(0,0))
        f.peer.problem=True;self.assertEqual(f.post(f.route,f.body)[0],202);rid=f.peer.writes[0][0]['request_id'];f.peer.explicit_checks=dict.fromkeys(fx.fx.CHECKS,True)
        with patch('docker_control.make_target',return_value=self.only):
            s,v=f.post(f.route+'-check',{'request_id':rid});self.assertEqual((s,v.get('state')),(200,'departed'));self.assertNotIn('request_id',v);self.assertEqual(self.reads,[rid]);self.assertEqual(len(f.peer.writes),1);self.assertEqual(f.case.counts(),(1,1))
            # A second HTTP read at terminal returns the stored outcome; it does not contact the reader.
            self.assertEqual(f.post(f.route+'-check',{'request_id':rid})[0],200);self.assertEqual(self.reads,[rid])
if __name__=='__main__':unittest.main()
