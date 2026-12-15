"""Private manifest capture must see path aliases, not just Docker named-volume filters."""
import json, sys, unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'docker-departure-target-preflight'),str(HERE.parent/'docker-departure-lineage')]
import test_inventory as inv
import test_preflight as fx

class MountScan(unittest.TestCase):
    def setUp(self):
        self.f=inv.Inventory('test_private_capture_is_original_canonical_document_and_public_remains_digest_only');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.x='7'*64;self.path=self.f.d.volumes[fx.B['pair_volume']]['Mountpoint'];self.rows={fx.WORKER:[[m['Type'],m['Name'],m['Source'],m['Destination']] for m in self.f.d.worker['Mounts']],self.x:[]};self.calls=[];self.list_count=0
        old=self.f.d.exec
        def transport(*args,**kw):
            if args==('container','ls','-aq','--no-trunc'):
                self.list_count+=1;ids=sorted(self.rows)
                if getattr(self,'drift',False) and self.list_count==2:ids=ids[:-1]
                return ''.join(i+'\n' for i in ids).encode()
            if args[:3]==('container','inspect','--format'):
                fmt=args[3];self.assertNotIn('.Config',fmt);self.assertNotIn('.HostConfig',fmt);self.assertNotIn('json .Mounts',fmt);self.assertIn('.Mounts',fmt);self.calls.extend(args[4:]);return b''.join(json.dumps([i,self.rows[i]]).encode()+b'\n' for i in args[4:])
            return old(*args,**kw)
        self.f.d.exec=transport
    def deny(self):
        with self.assertRaisesRegex(fx.Problem,'DOCKER_VOLUME_(OVERLAP|CENSUS)'):self.f.get()
    def test_unrelated_prefix_is_not_a_directory_overlap(self):
        self.rows[self.x]=[['bind','',self.path+'-old','/data']];self.assertEqual(inv.sha(self.f.get()),self.f.snap['resources_sha256']);self.assertIn(self.x,self.calls);self.assertGreaterEqual(self.list_count,2)
    def test_foreign_bind_to_exact_backing_is_rejected(self):
        self.rows[self.x]=[['bind','',self.path,'/data']];self.deny()
    def test_parent_and_child_binds_are_both_refused(self):
        for other in (str(self.path.rsplit('/',1)[0]),self.path+'/subdir','/'):
            with self.subTest(source=other):self.rows[self.x]=[['bind','',other,'/data']];self.deny()
    def test_same_worker_extra_alias_not_whitelisted(self):
        self.rows[fx.WORKER].append(['bind','',self.path,'/extra']);self.deny()
    def test_foreign_named_mount_and_wrong_binding_of_authorized_role(self):
        self.rows[self.x]=[self.rows[fx.WORKER][0]];self.deny();self.rows[self.x]=[];self.rows[fx.WORKER][0][3]='/different';self.deny()
    def test_known_conflict_is_reported_even_with_an_opaque_other_source(self):
        self.rows[self.x]=[['bind','',r'Z:\opaque','/opaque'],['bind','',self.path,'/collision']]
        with self.assertRaisesRegex(fx.Problem,'DOCKER_VOLUME_OVERLAP'):self.f.get()
    def test_incomplete_or_ambiguous_inventory_refuses(self):
        self.rows[self.x]=[['other-driver','','','/path']];self.deny();self.rows[self.x]=[['bind','','/path/../other','/path']];self.deny();self.rows[self.x]=[];self.drift=True;self.list_count=0;self.deny()

if __name__=='__main__':unittest.main()
