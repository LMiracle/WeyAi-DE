"""Stop journal + pre-stop evidence persistence; isolated SQLite, no Docker/IM/SQL peer."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock
import json,os,sqlite3,subprocess,sys,threading,unittest
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];TEN=ROOT/'de-server/tenant'
sys.path[:0]=[str(HERE.parent/'docker-departure-history-binding')];import test_freeze as setup
import docker_departure_stop as stop
fx,c=setup.fx,setup.c

def child():
    import docker_departure_baseline as b
    p,identity,scope,pin=json.load(sys.stdin);obs,leaf=b.read_pinned(Path(p),tuple(identity),scope,pin)
    print(json.dumps([os.getpid(),sha256(obs).hexdigest(),sha256(leaf).hexdigest()]))

class Retain(unittest.TestCase):
    def setUp(self):
        self.case=x=setup.Freeze('test_verified_pre_stop_manifest_has_expected_signed_leaf_bytes');x.setUp();self.addCleanup(x.doCleanups)
        self.f=f=x.f;self.db=f.path.parent/'stop.sqlite';stop.provision_journal(self.db,history_required=True);self.identity=c.identity(self.db)
        self.take=Mock(return_value=(fx.raw(x.leaf),f.before_history,x.sql));self.check=Mock(return_value=True)
        self.peer=Mock();self.peer.observe.return_value=f.snapshot
        live=dict(container_id=fx.CID,status='running',running=True,started_at=fx.START,finished_at='0001-01-01T00:00:00Z',restarts=0)
        self.peer.process.return_value=live;self.peer.stop.side_effect=lambda cid:setattr(self.peer.process,'return_value',dict(live,status='exited',running=False,finished_at=fx.FINISH))
    def retain(self):
        x=self.case;return c.retain_history_once(self.db,identity_pin=self.identity,action_frame=x.action,inspection_frame=x.inspection,trust=self.f.trust(),collect=self.take,window_valid=self.check)
    def stop(self,pin=None):
        f=self.f;return stop.stop_once(self.db,f.snapshot,f.ticket['request_id'],f.grant['grant_id'],lambda *args:True,self.peer,baseline_pin=pin)
    def row(self):
        with closing(sqlite3.connect(self.db.as_uri()+'?mode=ro',uri=True)) as db:return db.execute('SELECT count(*) FROM stop_claims').fetchone()[0]
    def test_fresh_process_recovers_exact_bytes_and_stop_rechecks_same_pin(self):
        v=self.retain();self.assertEqual(self.retain(),v);self.take.assert_called_once();self.assertEqual(self.row(),0)
        data=self.db.read_bytes();self.assertNotIn(b'question',data);self.assertNotIn(b'sessions_sha256',data);self.assertNotIn(b'signature',data)
        args=[str(self.db),self.identity,v['scope'],v['seal']];res=subprocess.run([sys.executable,'-IB',str(Path(__file__).resolve()),'child'],input=json.dumps(args).encode(),capture_output=True,timeout=15);self.assertEqual(res.returncode,0,res.stderr.decode());pid,h1,h2=json.loads(res.stdout);self.assertNotEqual(pid,os.getpid());self.assertEqual([h1,h2],[fx.pin(self.f.before_history),fx.pin(self.f.fence_evidence)]);self.assertEqual(self.db.read_bytes(),data)
        with self.assertRaises(c.Problem):self.stop('0'*64)
        self.assertEqual(self.row(),0);self.assertEqual(self.stop(v['seal'])['state'],'stopped');self.assertEqual(self.stop(v['seal'])['state'],'stopped');self.peer.stop.assert_called_once()
    def test_unprepared_anchor_never_reaches_stop_or_captures_implicitly(self):
        for pin in (None,'0'*64):
            with self.assertRaises(c.Problem):self.stop(pin)
        self.assertEqual(self.row(),0);self.take.assert_not_called();self.peer.stop.assert_not_called()
    def test_pending_capture_blocks_concurrent_stop_and_duplicate_collection(self):
        entered=threading.Event();release=threading.Event();value=self.take.return_value;result=[]
        def block():entered.set();self.assertTrue(release.wait(5));return value
        self.take.side_effect=block
        th=threading.Thread(target=lambda:result.append(self.retain()));th.start()
        try:
            self.assertTrue(entered.wait(5))
            with self.assertRaises(c.Problem):self.retain()
            with self.assertRaises(c.Problem):self.stop('1'*64)
            self.assertEqual(self.row(),0)
        finally:release.set();th.join(8)
        self.assertEqual(len(result),1);self.take.assert_called_once();self.peer.stop.assert_not_called()
    def test_process_death_leaves_spent_capture_and_no_stop(self):
        x=self.case;script=Path(__file__).resolve();keys=[str(self.db),self.identity,x.action.hex(),x.inspection.hex(),self.f.origin,self.f.executor,self.f.trust()[2].hex()]
        res=subprocess.run([sys.executable,'-IB',str(script),'crash'],input=json.dumps(keys).encode(),capture_output=True,timeout=15);self.assertEqual(res.returncode,27,res.stderr.decode());
        with self.assertRaises(c.Problem):self.retain()
        with self.assertRaises(c.Problem):self.stop('0'*64)
        self.take.assert_not_called();self.peer.stop.assert_not_called();self.assertEqual(self.row(),0)
    def test_cannot_backfill_history_after_stop_intent(self):
        f=self.f;t=f.ticket;seat,pin=stop.scope(f.snapshot,t['request_id'],t['grant_id'])
        with closing(sqlite3.connect(self.db)) as db:db.execute('INSERT INTO stop_claims VALUES(?,?,?,?,?,?,NULL)',(seat,t['request_id'],t['grant_id'],pin,fx.CID,fx.START));db.commit()
        with self.assertRaises(c.Problem):self.retain()
        self.take.assert_not_called();self.peer.stop.assert_not_called()
    def test_changed_frame_or_changed_journal_is_not_a_fresh_attempt(self):
        v=self.retain();x=self.case;x.action=fx.signed('ticket',dict(self.f.ticket,expires=self.f.ticket['expires']-1),fx.ORIGIN)
        with self.assertRaises(c.Problem):self.retain()
        x.action=fx.signed('ticket',self.f.ticket,fx.ORIGIN);other=self.db.with_name('replacement.sqlite');stop.provision_journal(other,history_required=True);os.replace(other,self.db)
        with self.assertRaises(c.Problem):self.retain()
        with self.assertRaises(c.Problem):self.stop(v['seal'])
        self.take.assert_called_once();self.peer.stop.assert_not_called()
    def test_read_after_tamper_denies_without_reacquisition(self):
        import docker_departure_baseline as b
        v=self.retain()
        with closing(sqlite3.connect(self.db)) as db:db.execute('UPDATE history_baselines SET observation=?',(b'{}',));db.commit()
        with self.assertRaises(c.Problem):b.read_pinned(self.db,self.identity,v['scope'],v['seal'])
        with self.assertRaises(c.Problem):self.stop(v['seal'])
        with self.assertRaises(c.Problem):self.retain()
        self.take.assert_called_once();self.assertEqual(self.row(),0)
    def test_changed_baseline_after_stop_reservation_must_not_dispatch(self):
        f=self.f; handle=self.retain();calls=[]
        def grant(*_):
            calls.append(True)
            if len(calls)==2:
                with closing(sqlite3.connect(self.db)) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM stop_claims').fetchone()[0],1)
                    db.execute('UPDATE history_baselines SET leaf=?',(b'{}',));db.commit()
            return True
        r=stop.stop_once(self.db,f.snapshot,f.ticket['request_id'],f.grant['grant_id'],grant,self.peer,baseline_pin=handle['seal'])
        self.assertEqual(r,{'state':'unknown'});self.peer.stop.assert_not_called();self.take.assert_called_once()
    def test_extra_schema_objects_disqualify_original_anchor(self):
        with closing(sqlite3.connect(self.db)) as db:db.execute('CREATE TABLE unexpected(x TEXT)');db.commit()
        with self.assertRaises(c.Problem):self.retain()
        self.take.assert_not_called();self.peer.stop.assert_not_called();self.assertEqual(self.row(),0)
    def test_window_loss_after_collection_never_promotes_or_retries(self):
        self.check.side_effect=[True,False]
        with self.assertRaises(c.Problem):self.retain()
        self.check.side_effect=None;self.check.return_value=True
        with self.assertRaises(c.Problem):self.retain()
        with self.assertRaises(c.Problem):self.stop('d'*64)
        self.take.assert_called_once();self.peer.stop.assert_not_called()

if __name__=='__main__':
    if sys.argv[1:]==['child']:child()
    elif sys.argv[1:]==['crash']:
        from unittest.mock import patch
        p,identity,action,inspection,origin,executor,grant=json.load(sys.stdin)
        with patch.object(c.time,'time',return_value=fx.NOW):c.retain_history_once(Path(p),identity_pin=tuple(identity),action_frame=bytes.fromhex(action),inspection_frame=bytes.fromhex(inspection),trust=(origin,executor,bytes.fromhex(grant)),collect=lambda:os._exit(27),window_valid=lambda:True)
    else:unittest.main()
