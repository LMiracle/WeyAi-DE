from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import importlib.util,json,sqlite3,sys,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/release'));import local_trial_host as h,target_scope_guard as g
from ledger import Refused,Principal,canon
s=importlib.util.spec_from_file_location('fixture',ROOT/'qa/validation/release-offline-trial/test_contract.py');f=importlib.util.module_from_spec(s);s.loader.exec_module(f)
class Recover(unittest.TestCase):
    def setUp(self):
        a=self.a=f.Operator();a.setUp();self.addCleanup(a.doCleanups);a.approved_scope=f.H('before');a.registration_pin=f.H('reg');a.read_scope_pin=lambda:a.approved_scope;a.mount();self.q=dict(format='de-local-scoped-launch/1',decision=a.man['decision'],action='candidate',scope_sha256=a.approved_scope,registration=a.registration_pin);self.proof=g.compare(self.q,dict(format='de-retained-scope/1',registration_sha256=a.registration_pin,scope_sha256=f.H('changed'),count=2,activation_allowed=False));self.look=[]
        def read(role,seal):self.look.append((role,seal));return self.proof
        a.lookup_refusal=read
    def lost(self):
        a=self.a;a.act(f.pub,'approve',a.d);a.mode='lost';self.assertEqual(a.act(f.dep,'deploy',a.d)['phase'],'unknown');a.read_scope_pin=lambda:self.fail('reconciliation read current business data')
    def reconcile(self):return self.a.act(f.dep,'reconcile',self.a.d)
    def test_unknown_exact_proof_preserves_deploy_and_is_idempotent(self):
        self.lost();a=self.a;v=self.reconcile();self.assertEqual((v['phase'],v['last_receipt'],v['activation_allowed']),('target_scope_changed',self.proof,False));self.assertEqual(self.reconcile(),v);self.assertEqual((a.calls,self.look),(['candidate'],[('candidate',a.approved_scope)]));
        with a.l.tx(False) as c:self.assertEqual(c.execute("SELECT count(*) FROM journal WHERE event='offline_refusal_reconciled'").fetchone()[0],1)
    def test_missing_foreign_and_ambiguous_proof_leave_unknown(self):
        self.lost();a=self.a
        for proof in [None,self.proof|dict(registration=f.H('other')),self.proof|dict(role='previous'),self.proof|dict(started=0)]:
            a.lookup_refusal=lambda role,seal:proof
            with self.assertRaisesRegex(Refused,'REFUSAL_UNCONFIRMED'):self.reconcile()
            self.assertEqual(a.act(f.viewer,'review')['phase'],'unknown')
        self.assertEqual(a.calls,['candidate'])
    def test_unreserved_and_unauthorized_never_query_target(self):
        a=self.a;self.assertRaisesRegex(Refused,'NOT_DISPATCHED',self.reconcile);self.lost()
        for who,tag,code in [(f.viewer,a.d,'FORBIDDEN'),(Principal('B','ops','deployer'),a.d,'NOT_FOUND'),(f.dep,f.H('other'),'STALE'),(Principal('A','other','deployer'),a.d,'FORBIDDEN')]:self.assertRaisesRegex(Refused,code,a.act,who,'reconcile',tag)
        self.assertFalse(self.look)
    def test_recovery_only_mount_never_creates_or_dispatches(self):
        from offline_upgrade import OfflineTrial
        a=self.a;params=(a.ctrl,a.lane,a.basepin,a.man,a.items[0],a);a.act(f.pub,'approve',a.d)
        with self.assertRaisesRegex(Refused,'NOT_DISPATCHED'):OfflineTrial(*params,recovery_only=True)
        self.lost();t=OfflineTrial(*params,recovery_only=True)
        for op,who in [('deploy',f.dep),('approve',f.pub)]:self.assertRaisesRegex(Refused,'RECOVERY_ONLY',t.action,who,'sales',op,a.d)
        self.assertEqual(t.action(f.dep,'sales','reconcile',a.d)['last_receipt'],self.proof)
    def test_previous_requires_original_candidate_failure(self):
        self.lost();a=self.a;self.proof=self.proof|dict(role='previous');q=a.ctrl.offline_trial.slots.path
        with closing(sqlite3.connect(q)) as db,db:db.execute("UPDATE trial SET selected='previous'")
        self.assertRaisesRegex(Refused,'REFUSAL_UNCONFIRMED',self.reconcile);self.assertFalse(self.look)
        with closing(sqlite3.connect(q)) as db,db:db.execute('UPDATE trial SET observations=?',(canon([a.pins['candidate']|dict(slot='candidate',started=True,ready=False,exit_code=1)]),))
        self.assertEqual(self.reconcile()['last_receipt'],self.proof)
    def test_lookup_is_read_only_conflicts_and_splices_refused(self):
        a=self.a;o=object.__new__(h.Host);o.history=a.root/'history.sqlite';q=self.q
        with patch.object(h,'protected'):
            self.assertRaises((ValueError,OSError,sqlite3.Error),o.lookup_refusal,q);self.assertFalse(o.history.exists())
            with closing(sqlite3.connect(o.history)) as db,db:
                db.execute('CREATE TABLE claims(role TEXT,decision TEXT,pin TEXT,proof TEXT)');db.execute('CREATE TABLE scope_refusals(role TEXT,decision TEXT,pin TEXT,proof TEXT)');db.execute('INSERT INTO scope_refusals VALUES(?,?,?,?)',(q['action'],q['decision'],q['registration'],canon(self.proof)))
            before=o.history.read_bytes();self.assertEqual(o.lookup_refusal(q),self.proof);self.assertEqual(before,o.history.read_bytes());self.assertRaises(ValueError,o.lookup_refusal,q|dict(scope_sha256=f.H('other')))
            with closing(sqlite3.connect(o.history)) as db,db:db.execute("INSERT INTO claims VALUES('candidate','other','other',NULL)")
            self.assertRaises(ValueError,o.lookup_refusal,q)
    def test_lookup_is_distinct_from_launch_frame(self):
        q=self.q;wire=dict(format='de-local-refusal-query/1',action='lookup-refusal',role=q['action'],decision=q['decision'],registration=q['registration'],scope_sha256=q['scope_sha256']);self.assertEqual(h.action(wire,q['registration'],q['decision']),'lookup-refusal');self.assertRaises(Refused,h.action,wire|dict(action='candidate'),q['registration'],q['decision']);self.assertRaises(Refused,h.action,wire|dict(path='x'),q['registration'],q['decision'])
if __name__=='__main__':unittest.main()
