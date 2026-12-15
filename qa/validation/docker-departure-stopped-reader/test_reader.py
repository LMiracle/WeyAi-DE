"""Stopped Docker evidence must bind live materials, not echo a prior running snapshot."""
import sys,time,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;sys.path[:0]=[str(HERE.parent/'docker-departure-target-preflight')];import test_preflight as fx
from store import canon,digest
from docker_departure_attestation import _observation,_stamp

class StoppedReader(unittest.TestCase):
    def setUp(self):
        self.t=fx.DockerTarget(fx.B);self.d=fx.DesktopRecords(self.t);self.s=dict(deployment=dict(fx.T,digest=fx.B['digest'],revision=1,computer=fx.COMPUTER,room=fx.ROOM),generation=fx.GEN,container_id=fx.WORKER,image_id=fx.B['image_id'],resources_sha256=fx.Snapshot.expected_digest());self.d.worker['State'].update(Running=False,Status='exited',Pid=0,FinishedAt='2026-01-01T01:02:00.999999999Z')
    def read(self,asked=None):
        with patch('docker_target.Desktop',side_effect=self.d.desktop),patch('docker_target.gate',self.d.gate),patch('subprocess.run',side_effect=AssertionError('no real Docker')):
            return self.t.stopped_reader(self.s,expected_public='1'*64)(fx.WORKER if asked is None else asked)
    def test_result_consumed_by_actual_attestor_observation_gate(self):
        start=time.time_ns();v=self.read();end=time.time_ns();row=dict(started_at=fx.AT,finished_at=self.d.worker['State']['FinishedAt']);grant=dict(engine_id=fx.B['engine_id'],relay_id=fx.B['relay_id'],relay_started_at=fx.AT);self.assertGreater(_observation(v,self.s,grant,row,start,end,_stamp(row['finished_at'],'TEST')),0);self.assertIn(('container','inspect',fx.WORKER),self.d.calls);self.assertNotIn(('container','inspect',self.t._name),self.d.calls)
    def test_reject_unstopped_or_restarted_worker(self):
        for change in ({'Running':True},{'Status':'removing'},{'Pid':7},{'Paused':True},{'Restarting':True},{'Dead':True}):
            with self.subTest(field=list(change)),self.assertRaises(fx.Problem):
                with patch.dict(self.d.worker['State'],change):self.read()
    def test_reject_time_reversal_at_nanoseconds_even_within_microsecond(self):
        self.d.worker['State']['FinishedAt']='2026-01-01T01:01:01.123456788Z'
        with self.assertRaises(fx.Problem):self.read()
    def test_frozen_id_and_recomputed_volume_not_caller_echo(self):
        with self.assertRaises(fx.Problem):self.read('8'*64)
        self.assertFalse(self.d.calls);self.d.volumes[fx.B['pair_volume']]['CreatedAt']='2026-01-01T01:03:00Z'
        with self.assertRaises(fx.Problem):self.read()
    def test_reject_late_drift_after_signed_seat_reads(self):
        self.d.mutations[(('container','inspect',fx.WORKER),3)]=lambda obj:dict(obj,State=obj['State']|{'FinishedAt':'2026-01-01T01:02:01Z'})
        with self.assertRaises(fx.Problem):self.read()
    def test_reject_untrusted_boot_signer(self):
        self.d.response['boot_check']['public']='3'*64
        with self.assertRaises(fx.Problem):self.read()
if __name__=='__main__':unittest.main()
