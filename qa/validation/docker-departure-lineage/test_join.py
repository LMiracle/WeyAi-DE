"""Join the actual stop-proof producer to bounded cleanup. Real signatures and SQLite; no actuator."""
import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[2]
SITE=Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch/weyai-docker-cleanup-crypto'
sys.path[:0]=[str(SITE),str(HERE.parent/'docker-departure-cleanup'),str(HERE.parent/'docker-departure-attestation')]
import test_cleanup as old
import test_attestation as wire
import docker_departure_attestation as att
import docker_departure_cleanup as clean
import docker_departure_stop as stop
import docker_departure_baseline as baseline
from unittest.mock import Mock

class Joined(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=SITE.parent);self.addCleanup(self.tmp.cleanup);base=Path(self.tmp.name)
        self.f=f=old.Fixture(base/'cleanup.sqlite');clean.provision_journal(f.path)
        clock=patch.object(clean.time,'time',return_value=old.NOW);clock.start();self.addCleanup(clock.stop)
        self.scope=old.pin(b'isolated synthetic datastore and native workspace')
        self.fence_key=wire.FENCE;self.fence_pub=wire.public(self.fence_key);self.evidence=None;self.live_count=0
        f.ticket['expires']=f.status_ticket['expires']=old.NOW+80
        self.action=old.signed('ticket',f.ticket,old.ORIGIN);self.query=old.signed('ticket',f.status_ticket,old.ORIGIN)
        base_leaf=json.loads(f.fence_evidence);base_leaf.pop('pre_stop_history_sha256');base_leaf['format']='de-docker-cleanup-fence/1'
        inspect_frame=old.signed('ticket',dict(f.ticket,format='de-docker-retire-inspect/1'),old.ORIGIN)
        scope_sql={k:f.dep[k] for k in ('workspace','employee','room')}
        self.sj=base/'stop.sqlite';stop.provision_journal(self.sj,history_required=True)
        ident=baseline.identity(self.sj); pin=f.grant['snapshot_sha256']
        def collect():return old.raw(base_leaf),f.before_history,dict(scope_sql,owner=f.grant['owner'],rows=f.history_rows)
        handle=clean.retain_history_once(self.sj,identity_pin=ident,action_frame=self.action,inspection_frame=inspect_frame,
            trust=f.trust(),collect=collect,window_valid=lambda:True)  # synthetic enforcement only
        def retained():return baseline.read_pinned(self.sj,ident,handle['scope'],handle['seal'])
        _,self.payload=retained();f.frozen_history=lambda:retained()[0]
        peer=Mock();peer.observe.return_value=f.snapshot
        running=dict(container_id=old.CID,status='running',running=True,started_at=old.START,finished_at='0001-01-01T00:00:00Z',restarts=0)
        peer.process.return_value=running;peer.stop.side_effect=lambda _:setattr(peer.process,'return_value',dict(running,running=False,status='exited',finished_at=old.FINISH))
        row=stop.stop_once(self.sj,f.snapshot,f.ticket['request_id'],f.grant['grant_id'],lambda *_:True,peer,baseline_pin=handle['seal'])
        peer.stop.assert_called_once_with(old.CID);self.assertEqual(row['state'],'stopped')
        self.tick=old.NOW*10**9+10
        def tick():self.tick+=500;return self.tick
        def live(cid):
            assert cid==old.CID
            return dict(container_id=cid,image_id=old.IMG,generation=old.GEN,resources_sha256=f.snapshot['resources_sha256'],engine_id=old.ENGINE,relay_id=old.DONOR,relay_started_at=old.RELAY,started_at=old.START,finished_at=old.FINISH,observed_at=wire.stamp(tick()),status='exited',running=False,restarting=False,paused=False,dead=False,restart_count=0,restart_policy='no',worker_ids=[cid],relay_ids=[old.DONOR])
        def fence(binding,challenge):
            e=dict(format='de-docker-native-fence/1',policy='exclusive-native-writers/1',binding=json.loads(binding),lease_id=f.lease_id,epoch='ab'*16,acquired_at=old.RELAY,committed_at=old.START,expires=old.NOW+75,receipt_sha256=old.pin(self.payload))
            self.evidence=wire.signed('evidence',e,self.fence_key);self.live_count+=1
            return self.evidence,wire.signed('live',dict(format='de-docker-native-fence-live/1',evidence_sha256=old.pin(self.evidence),challenge=challenge,state='held',observed_at=wire.stamp(tick())),self.fence_key)
        st=self.sj.stat();a=att.Anchors(self.sj,st.st_dev,st.st_ino,old.raw(f.snapshot),old.raw(f.grant),f.origin,f.executor,self.fence_pub,self.scope,old.START,old.START)
        producer=att.ValidationAttestor(a,observe_stopped=live,read_fence=fence,now_ns=tick);unsigned=producer.prepare(self.action);frame=old.signed('proof',json.loads(unsigned.proof_bytes),old.EXECUTOR);self.verified=producer.verify(self.action,frame);self.assertEqual(wire.helper_wire(frame,self.action,f.grant,old.NOW),json.loads(unsigned.proof_bytes))
        f.stop_frame=f.stop_bytes=frame;f.fence_id=old.pin(self.evidence);f.fence_record=lambda:(self.verified.fence_evidence_bytes,self.payload);f.fence_trust=lambda:(self.fence_pub,self.scope);f.leaves['agent_stopped']=old.raw(dict(snapshot_sha256=pin,request_id=f.ticket['request_id'],grant_id=f.grant['grant_id'],stage='agent_stopped',stop_frame_sha256=old.pin(frame)))
    def test_producer_frame_consumed_without_resigning_or_replacing_digest(self):
        self.assertEqual(self.live_count,2);self.assertNotEqual(old.pin(self.evidence),old.pin(self.payload)); self.assertEqual(self.f.fence_id,json.loads(self.f.stop_frame)['proof']['native_fence_sha256']);self.assertEqual(json.loads(self.evidence)['evidence']['receipt_sha256'],old.pin(self.payload));r=self.f.execute();self.assertEqual(r['state'],'complete');self.assertEqual(self.f.status(),r);self.assertEqual(len(self.f.calls),6);self.assertEqual(self.f.readbacks,1)
    def denied(self):
        before=self.f.path.read_bytes()
        with self.assertRaises(clean.Problem):self.f.execute()
        self.assertEqual(self.f.calls,[]);self.assertEqual(self.f.readbacks,0);self.assertEqual(self.f.path.read_bytes(),before)
    def test_substituted_backing_leaf_cannot_spend_signed_outer_evidence(self):
        q=json.loads(self.payload);q['exclusions_sha256']='7'*64;self.payload=old.raw(q);self.denied()
    def test_unsigned_legacy_shortcut_is_not_a_valid_envelope(self):
        self.f.fence_record=lambda:self.payload;self.denied()
    def test_different_fence_authority_or_trust_realm_is_not_enforcement(self):
        for trust in [(self.f.origin,self.scope),(wire.public(wire.OTHER),self.scope),(self.fence_pub,'0'*64)]:
            with self.subTest(trust=trust):self.f.fence_trust=lambda:trust;self.denied()
    def test_a_new_lease_is_not_the_proved_cleanup_window(self):
        self.f.lease_id='7'*32;self.denied()
if __name__=='__main__':unittest.main(verbosity=2)
