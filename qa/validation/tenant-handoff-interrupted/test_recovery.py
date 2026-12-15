from pathlib import Path
import hashlib,json,sqlite3,sys,unittest
from unittest.mock import patch
from contextlib import closing
HERE=Path(__file__).resolve().parent;QA=HERE.parent;sys.path.insert(0,str(QA/'tenant-handoff-console'));import test_control as fx
H=fx.C.H; Problem=fx.Problem
class Interrupted(Exception):pass
class Cases(unittest.TestCase):
    setUp=fx.Console.setUp
    preview=fx.Console.preview
    denied=fx.Console.denied
    def stop(self,where):
        p=self.preview();self.id=p['id'];self.body={'id':self.id}
        with patch.object(H,where,side_effect=Interrupted),self.assertRaises(Interrupted):self.c.confirm(*self.args,self.body)
        self.peer.reset_mock();return p
    def check(self):return self.c.check(*self.args,self.body)
    def stage(self,phase):
        first=self.check();self.assertEqual(first['observation'],phase);self.assertIn(first['state'],('claiming','prepared'));self.assertEqual(first['id'],self.id);self.assertIsNone(first['new_assignment']);self.assertNotIn('signature',str(first));self.peer.submit.assert_not_called();self.peer.observe.assert_not_called();self.peer.placement.assert_not_called();return first
    def test_registered_claim_without_issue(self):
        self.stop('prepare');before=(self.registry/'anchor.sqlite').read_bytes();self.stage('before_issue');self.assertEqual((self.registry/'anchor.sqlite').read_bytes(),before);self.assertEqual(self.c.confirm(*self.args,self.body)['state'],'claiming');self.denied(self.preview,'HANDOFF_PENDING');self.peer.submit.assert_not_called()
    def test_signed_before_dispatch_is_not_current_placement(self):
        self.stop('dispatch');before=(self.registry/'anchor.sqlite').read_bytes();self.stage('before_dispatch');self.assertEqual((self.registry/'anchor.sqlite').read_bytes(),before);self.assertEqual(self.c.confirm(*self.args,self.body)['state'],'prepared');self.peer.submit.assert_not_called()
    def test_missing_claim_anchor_does_not_prove_absence(self):
        self.stop('prepare');
        with closing(sqlite3.connect(self.registry/'anchor.sqlite')) as db:db.execute('DELETE FROM handoff_claim_anchor WHERE id=?',(self.id,));db.commit()
        self.stage('observation_unavailable')
    def test_changed_original_authority_is_not_unsigned_proof(self):
        self.stop('prepare');
        with closing(sqlite3.connect(self.registry/'anchor.sqlite')) as db:db.execute('UPDATE authority SET gen=gen+1');db.commit()
        self.stage('observation_unavailable')
    def test_wrong_approval_or_envelope_refused(self):
        self.stop('dispatch');
        with closing(sqlite3.connect(self.registry/'anchor.sqlite')) as db:db.execute("UPDATE handoff_intents SET approval=x'7b7d'");db.commit()
        self.stage('observation_unavailable')
    def test_missing_database_not_recreated(self):
        self.stop('prepare');a=self.registry/'anchor.sqlite';a.rename(self.registry/'isolated-original.sqlite');self.stage('observation_unavailable');self.assertFalse(a.exists())
    def test_downgraded_actor_cannot_check(self):
        self.stop('prepare');self.s.grant('org','admin','viewer');self.denied(self.check,'FORBIDDEN');self.peer.observe.assert_not_called();self.peer.submit.assert_not_called()
if __name__=='__main__':unittest.main()
