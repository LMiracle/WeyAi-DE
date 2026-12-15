"""No Docker access: live reader protocol via inert peer and independent retained employee observation."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE.parent/'docker-departure-target-preflight'),str(HERE.parent/'docker-departure-scene')]
import test_preflight as f
import docker_departure_cleanup as cleanup
from observe import canon,sha
class Inventory(unittest.TestCase):
    def setUp(self):self.t=f.DockerTarget(f.B);self.d=f.DesktopRecords(self.t);self.snap=dict(deployment=dict(f.T,revision=1,digest=f.B['digest'],computer=f.COMPUTER,room=f.ROOM),image_id=f.B['image_id'],generation=f.GEN,container_id=f.WORKER,resources_sha256=f.Snapshot.expected_digest())
    def get(self):
        with patch('docker_target.gate',self.d.gate),patch('docker_target.Desktop',side_effect=self.d.desktop),patch('subprocess.run',side_effect=AssertionError('offline')):
            return self.t.freeze_departure_resources(self.snap,expected_public='1'*64)
    def test_private_capture_is_original_canonical_document_and_public_remains_digest_only(self):
        raw=self.get();self.assertIs(type(raw),bytes);self.assertEqual(sha(raw),self.snap['resources_sha256']);doc=json.loads(raw);self.assertEqual(canon(doc).encode(),raw);self.assertEqual(set(doc['volumes']),{'pair','boot','control','signed','state'});self.assertEqual(len(self.d.probes),8);g=dict(engine_id=f.B['engine_id'],relay_id=f.B['relay_id'],relay_started_at=f.AT,owner=f.B['pair_owner'],public='1'*64);self.assertEqual(cleanup.resources(raw,self.snap,{'started_at':f.AT},g),doc)
        with patch('docker_target.gate',self.d.gate),patch('docker_target.Desktop',side_effect=self.d.desktop):actual=self.t.departure_snapshot(f.T,1,f.B['digest'],computer=f.COMPUTER,room=f.ROOM,expected_public='1'*64)
        self.assertEqual(set(actual),{'container_id','image_id','generation','resources_sha256'})
    def test_wrong_snapshot_or_storage_drift_returns_no_private_document(self):
        for field,bad in [('resources_sha256','7'*64),('container_id','8'*64),('generation','6'*32)]:
            with patch.dict(self.snap,{field:bad}),self.assertRaises(f.Problem):self.get()
        self.d.volumes[f.B['boot_volume']]['CreatedAt']='2026-01-01T01:02:00Z'
        with self.assertRaises(f.Problem):self.get()
    def test_archived_docker_seat_reconstructs_the_exact_document_accepted_by_cleanup(self):
        from observe import resource_manifest_bytes
        folder=HERE.parent/'docker-departure-stopped-reader/runs/c7956674b3a7d78cd409b417226103f092282b47cdc92621e69b0934128abcd3'; report=json.loads((folder/'result.json').read_bytes());before=json.loads((folder/'before.json').read_bytes());b=before['before'];snap=before['expected'];setup=report['setup'];self.assertEqual(report['status'],'PASS_STOPPED_OBSERVATION');raw=resource_manifest_bytes(b,setup['binding'],setup['install_receipt']);self.assertEqual(sha(raw),snap['resources_sha256']);boot=b['volumes']['content']['boot'];g=dict(engine_id=report['engine'],relay_id=b['relay']['id'],relay_started_at=b['relay']['started_at'],owner=b['volumes']['content']['pair']['owner'],public=boot['public']);doc=cleanup.resources(raw,snap,report['stop'],g);self.assertEqual(doc['worker']['id'],report['stopped_observation']['container_id']);self.assertEqual(doc['seat']['boot']['room'],snap['deployment']['room'])
if __name__=='__main__':unittest.main()
