"""Local host stop boundary: no production seats or Docker operations in these contracts."""
import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'de-server/tenant'))
from store import Problem

class Stop(unittest.TestCase):
    def setUp(self):
        import docker_departure_stop as stop
        self.stop=stop;tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.db=Path(tmp.name)/'host-journal.sqlite';stop.provision_journal(self.db)
        self.snapshot=dict(deployment=dict(tenant='alpha',workspace='aa',employee='sales',host='node',instance='inst',revision=2,digest='a'*64,computer='device',room='dm'),container_id='b'*64,generation='c'*32,resources_sha256='d'*64,image_id='sha256:'+'e'*64);self.req='1'*32;self.grant='2'*32
        self.live=dict(container_id=self.snapshot['container_id'],started_at='2026-12-12T14:00:00.111Z',finished_at='0001-01-01T00:00:00Z',running=True,status='running',restarts=0);self.dead=dict(self.live,finished_at='2026-12-12T15:00:00.211Z',running=False,status='exited');self.peer=Mock();self.peer.observe.return_value=self.snapshot.copy();self.peer.process.side_effect=lambda s:self.live.copy();self.permission=Mock(return_value=True)
        self.peer.stop.side_effect=lambda cid:self.peer.process.configure_mock(side_effect=lambda s:self.dead.copy())
    def run_once(self):return self.stop.stop_once(self.db,self.snapshot,self.req,self.grant,self.permission,self.peer)
    def test_first_claim_persisted_before_single_stop_and_receipt_reused(self):
        def observed(cid):
            self.assertEqual(cid,self.snapshot['container_id']);self.assertEqual(self.stop.status(self.db,self.snapshot,self.req,self.grant)['state'],'unknown');self.peer.process.side_effect=lambda s:self.dead.copy()
        self.peer.stop.side_effect=observed;v=self.run_once();self.assertEqual(v['state'],'stopped');self.assertEqual(v['container_id'],self.snapshot['container_id']);self.assertEqual(self.run_once(),v);self.assertEqual(self.stop.status(self.db,self.snapshot,self.req,self.grant),v);self.peer.stop.assert_called_once();self.assertFalse(self.peer.remove.called)
    def test_drift_or_denied_private_authority_makes_no_claim_or_stop(self):
        self.permission.return_value=False
        with self.assertRaises(Problem):self.run_once()
        self.permission.return_value=True;self.peer.observe.return_value=self.snapshot|{'resources_sha256':'9'*64}
        with self.assertRaises(Problem):self.run_once()
        self.assertEqual(self.stop.status(self.db,self.snapshot,self.req,self.grant)['state'],'not_started');self.peer.stop.assert_not_called()
    def test_lost_ack_never_resends_or_implies_stopped(self):
        self.peer.stop.side_effect=TimeoutError();self.assertEqual(self.run_once()['state'],'unknown');self.peer.process.side_effect=lambda s:self.dead.copy();self.assertEqual(self.run_once()['state'],'unknown');self.assertEqual(self.stop.status(self.db,self.snapshot,self.req,self.grant)['state'],'unknown');self.peer.stop.assert_called_once()
    def test_changed_start_or_restart_after_stop_is_not_success(self):
        def changed(cid):self.peer.process.side_effect=lambda s:self.dead|{'started_at':'2026-12-12T14:01:01Z','restarts':1}
        self.peer.stop.side_effect=changed;self.assertEqual(self.run_once()['state'],'unknown');self.peer.stop.assert_called_once()
    def test_second_request_or_changed_snapshot_cannot_spend_same_seat(self):
        self.run_once();self.req='3'*32
        with self.assertRaises(Problem):self.run_once()
        self.req='1'*32;self.snapshot=self.snapshot|{'container_id':'8'*64}
        with self.assertRaises(Problem):self.run_once()
        self.peer.stop.assert_called_once()
    def test_expired_permission_between_claim_and_stop_never_stops(self):
        self.permission.side_effect=[True,False];self.assertEqual(self.run_once()['state'],'unknown');self.peer.stop.assert_not_called();self.assertEqual(self.stop.status(self.db,self.snapshot,self.req,self.grant)['state'],'unknown')
    def test_missing_host_journal_is_not_recreated_by_status_or_run(self):
        self.db=self.db.parent/'missing'
        for cb in (self.run_once,lambda:self.stop.status(self.db,self.snapshot,self.req,self.grant)):
            with self.assertRaises(Problem):cb()
        self.assertFalse(self.db.exists());self.peer.stop.assert_not_called()
if __name__=='__main__':unittest.main()
