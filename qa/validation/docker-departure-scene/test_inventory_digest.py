"""Observer calibration, not an employee run; compare the wire digest against a fixed independent vector."""
from copy import deepcopy
from pathlib import Path
import sys,unittest
HERE=Path(__file__).resolve().parent;sys.path[:0]=[str(HERE),str(HERE.parent/'docker-departure-target-preflight')]
import test_preflight as f
from observe import resource_manifest_digest

class DigestOracle(unittest.TestCase):
    def test_fixed_manifest_and_volume_change(self):
        t=f.DockerTarget(f.B);d=f.DesktopRecords(t);raw=d.worker;j=d.response['receiver'];boot=d.response['boot_check']|dict(target=f.T,revision=1,digest=f.B['digest']);pre=dict(worker=dict(id=f.WORKER,name=raw['Name'],image=raw['Image'],started_at=f.AT,generation=f.GEN,mounts={m['Destination']:[m['Name'],m['RW']] for m in raw['Mounts']},declared_mounts=raw['HostConfig']['Mounts']),relay=dict(id=d.relay['Id'],started_at=f.AT),volumes=dict(roles={role:{'volume':d.volumes[v]} for role,v in t._vol.items()},content=dict(boot=boot,pair={'owner':f.B['pair_owner']},signed={'files':j['files']|{'release.json':j['release_sha256']}})))
        expect=f.Snapshot.expected_digest();self.assertEqual(resource_manifest_digest(pre,f.B,j),expect);self.assertNotEqual(expect,j['files']['resources.json']);changed=deepcopy(pre);changed['volumes']['roles']['pair']['volume']['CreatedAt']='2026-01-02T00:00:00Z';self.assertNotEqual(resource_manifest_digest(changed,f.B,j),expect)
if __name__=='__main__':unittest.main(verbosity=2)
