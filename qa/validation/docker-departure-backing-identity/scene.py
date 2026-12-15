"""Non-root WSL tmpfs, real dirfds and signatures. No Docker or native mutation."""
import hashlib,json,os,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(ROOT/'de-server/tenant'),str(HERE.parent/'docker-departure-cleanup')]
import docker_departure_backing as b
import docker_departure_cleanup as clean
import test_cleanup as fx

class Backing(unittest.TestCase):
    def setUp(self):
        self.assertEqual(sys.platform,'linux');self.assertNotEqual(os.geteuid(),0)
        self.tmp=tempfile.TemporaryDirectory(prefix='weyde-backing-',dir='/dev/shm');self.addCleanup(self.tmp.cleanup);self.top=Path(self.tmp.name);self.root=self.top/'daemon';self.root.mkdir();self.daemon=self.root/'volumes';self.daemon.mkdir();self.paths={}
        self.f=f=fx.Fixture(self.top/'ledger.sqlite');clk=patch.object(clean.time,'time',return_value=fx.NOW);clk.start();self.addCleanup(clk.stop)
        for role in fx.ROLES:
            v=f.resources['volumes'][role];p=self.daemon/v['name']/'_data';p.mkdir(parents=True);v['source']=str(p);f.live['volumes'][role]['source']=str(p);self.paths[role]=p
        self.safe=[self.top/'sibling',self.top/'journal-store'];[p.mkdir() for p in self.safe];f.snapshot['resources_sha256']=fx.pin(fx.raw(f.resources));f.grant['snapshot_sha256']=fx.pin(fx.raw(f.snapshot));f.bind();self.pins=dict(engine_id=fx.ENGINE,container_id=fx.CID,snapshot_sha256=f.grant['snapshot_sha256'],resources_sha256=f.snapshot['resources_sha256']);self.doc=fx.raw(f.resources)
    def open(self,**change):
        args=dict(root=self.root,protected=self.safe,resource_doc=self.doc,pins=self.pins,exclusions_sha256=fx.pin(b'fixture-only: no live fence'));args.update(change);obj=b.BackingSample(**args);self.addCleanup(obj.close);return obj
    def test_five_originals_and_protected_match_history_and_fence_chain(self):
        with self.open() as sample:
            original=sample.frozen_backing();fresh=sample.observe();self.assertEqual((fresh['backing'],fresh['protected_backing']),original);self.assertEqual(len(set(original[0].values())),5);self.assertEqual(len(original[1]),2)
            base=sample.resource_leaf();f=self.f;action=fx.signed('ticket',f.ticket,fx.ORIGIN);inspection=fx.signed('ticket',f.ticket|dict(format='de-docker-retire-inspect/1'),fx.ORIGIN);sql={k:f.dep[k] for k in ('workspace','room','employee')};sql.update(owner=f.grant['owner'],rows=f.history_rows)
            v2=clean.freeze_history_manifest(base,f.before_history,sql,action_frame=action,inspection_frame=inspection,trust=f.trust());self.assertEqual(json.loads(v2)['backing_sha256'],fx.pin(fx.raw(original)))
            env=json.loads(f.durable_fence)['evidence'];env['receipt_sha256']=fx.pin(v2);signed=fx.signed('evidence',env,f.fence_key);proof=f.proof|dict(native_fence_sha256=fx.pin(signed))
            with f.hold(action):trust=f.fence_trust()
            self.assertEqual(clean.fence_record((signed,v2),trust,proof,original,f.ticket,f.grant,fx.pin(action),fx.pin(f.trust()[2])),(f.lease_id,fx.pin(f.before_history)))
            wrong=(dict(original[0],state='b'*64),original[1]);
            with self.assertRaises(clean.Problem):clean.fence_record((signed,v2),trust,proof,wrong,f.ticket,f.grant,fx.pin(action),fx.pin(f.trust()[2]))
    def test_same_name_directory_replacement_is_not_the_pre_stop_object(self):
        s=self.open();p=self.paths['boot'];p.rename(self.top/'original-boot');p.mkdir()
        with self.assertRaises(b.Problem):s.observe()
    def test_rename_is_not_unlink_but_true_absence_can_be_read_back(self):
        s=self.open();p=self.paths['state'];m=self.top/'moved';p.rename(m)
        with self.assertRaises(b.Problem):s.observe(absent_roles={'state'})
        m.rename(p);s.close();s=self.open();self.assertEqual(s.observe()['backing'],s.frozen_backing()[0]);p.rmdir();p.parent.rmdir();r=s.observe(absent_roles={'state'});self.assertIsNone(r['backing']['state']);self.assertEqual(r['protected_backing'],s.frozen_backing()[1]);self.assertTrue(all(r['backing'][k] for k in fx.ROLES if k!='state'))
    def test_protected_replacement_and_nested_protected_sources_refused(self):
        for p in (self.paths['state'],self.daemon,self.paths['boot']/'child'):
            p.mkdir(exist_ok=True)
            with self.assertRaises(b.Problem):self.open(protected=[p])
        s=self.open();p=self.safe[0];p.rename(self.top/'old-sibling');p.mkdir()
        with self.assertRaises(b.Problem):s.observe()
    def test_symlink_at_intermediate_component_is_not_followed(self):
        p=self.paths['control'].parent;old=self.top/'elsewhere';p.rename(old);p.symlink_to(old,target_is_directory=True)
        with self.assertRaises(b.Problem):self.open()
    def test_manifest_and_enrolled_root_or_scope_must_match(self):
        for changes in (dict(root=self.top),dict(pins=self.pins|dict(resources_sha256='0'*64)),dict(pins=self.pins|dict(container_id='d'*64)),dict(protected=[])):
            with self.assertRaises(b.Problem):self.open(**changes)
    def test_closed_or_reopened_sample_cannot_continue_original_observation(self):
        s=self.open();base=s.resource_leaf();s.close()
        with self.assertRaises(b.Problem):s.observe()
        with self.assertRaises(b.Problem):s.resource_leaf()
        self.assertNotEqual(base,self.open().resource_leaf())
    def test_detected_replacement_permanently_invalidates_the_sample(self):
        s=self.open();p=self.paths['boot'];m=self.top/'held-original';p.rename(m);p.mkdir()
        with self.assertRaises(b.Problem):s.observe()
        p.rmdir();m.rename(p)
        with self.assertRaises(b.Problem):s.observe()
        with self.assertRaises(b.Problem):s.resource_leaf()
        with self.assertRaises(b.Problem):s.frozen_backing()
    def test_cleanup_claim_keeps_uncertain_volume_if_ack_only_moved_data(self):
        self.cleanup_join(move=True)
    def test_cleanup_receipt_requires_actual_absence_of_all_five_scratch_backings(self):
        self.cleanup_join(move=False)
    def cleanup_join(self,move):
        from contextlib import closing
        import sqlite3
        f=self.f; sample=self.open();clean.provision_journal(f.path);real_base=sample.frozen_backing();f.preflight_backing=real_base
        action=fx.signed('ticket',f.ticket,fx.ORIGIN);inspect=fx.signed('ticket',f.ticket|dict(format='de-docker-retire-inspect/1'),fx.ORIGIN)
        sql={k:f.dep[k] for k in ('workspace','room','employee')};sql.update(owner=f.grant['owner'],rows=f.history_rows)
        f.fence_evidence=clean.freeze_history_manifest(sample.resource_leaf(),f.before_history,sql,action_frame=action,inspection_frame=inspect,trust=f.trust());env=json.loads(f.durable_fence)['evidence'];env['receipt_sha256']=fx.pin(f.fence_evidence);f.durable_fence=fx.signed('evidence',env,f.fence_key);f.fence_id=fx.pin(f.durable_fence);f.proof['native_fence_sha256']=f.fence_id;f.stop_frame=f.stop_bytes=fx.signed('proof',f.proof,fx.EXECUTOR);leaf=json.loads(f.leaves['agent_stopped']);leaf['stop_frame_sha256']=fx.pin(f.stop_frame);f.leaves['agent_stopped']=fx.raw(leaf);original=f.observe
        def actual():
            v=original();absent={r for r,value in v['volumes'].items() if value is None};return v|sample.observe(absent_roles=absent)
        def change(when,kind,name):
            if when=='after' and kind=='volume':
                role,=[r for r,v in f.resources['volumes'].items() if v['name']==name];p=self.paths[role];self.assertTrue(p.is_relative_to(self.top));
                if move:p.rename(self.top/'not-deleted')
                else:p.rmdir();p.parent.rmdir()
        f.observe=actual;f.fault=change;v=f.execute();self.assertEqual(f.status(),v)
        if move:
            self.assertEqual((v['state'],v['verified'],v['uncertain']),('unknown',['container'],'state'));self.assertEqual(len(f.calls),2);self.assertFalse(v['report']['checks']['workspace_removed']);self.assertTrue((self.top/'not-deleted').is_dir());self.assertEqual(f.execute(),v);self.assertEqual(len(f.calls),2)
        else:
            self.assertEqual((v['state'],len(f.calls),v['verified']),('complete',6,list(fx.STEPS)));self.assertTrue(all(not p.exists() for p in self.paths.values()));self.assertTrue(all(p.is_dir() for p in self.safe));self.assertTrue(v['report']['checks']['workspace_removed']);self.assertEqual(sample.observe(absent_roles=set(fx.ROLES))['protected_backing'],real_base[1])
    def test_original_root_path_drift_cannot_prove_absence(self):
        s=self.open();self.root.rename(self.top/'lost-root');self.root.mkdir()
        with self.assertRaises(b.Problem):s.observe(absent_roles=set(fx.ROLES))
    def test_failed_capture_and_completed_capture_release_all_descriptors(self):
        fdcount=lambda:len(os.listdir('/proc/self/fd'));n=fdcount()
        for _ in range(8):
            with self.assertRaises(b.Problem):self.open(protected=[self.top/'not-provisioned'])
        self.assertEqual(fdcount(),n);s=self.open();self.assertGreaterEqual(fdcount(),n+7);s.close();self.assertEqual(fdcount(),n)

if __name__=='__main__':unittest.main(verbosity=2)
