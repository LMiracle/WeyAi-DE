from pathlib import Path
import importlib.util,sys,unittest
ROOT=Path(__file__).resolve().parents[3];f=importlib.util.spec_from_file_location('old_fixture',ROOT/'qa/validation/tenant-retained-turn/test_contract.py');m=importlib.util.module_from_spec(f);f.loader.exec_module(m);kept=m.rt
class Resume(unittest.TestCase):
    def setUp(self):
        f=self.f=m.Turn();f.setUp();self.addCleanup(f.doCleanups);f.save()
    def check(self):return kept.check_existing(self.f.db,self.f.bind,self.f.pin)
    def deny(self):self.assertRaisesRegex(kept.Refused,'WORKSPACE_UNCONFIRMED',self.check)
    def test_completed_workspace_joins_original_claim_and_reply(self):
        d=self.f.db.total_changes;self.assertEqual(self.check()['origin'],'orig');self.assertEqual(self.f.db.total_changes,d)
    def test_missing_claim_cannot_be_adopted(self):self.f.db.execute('DELETE FROM claims');self.deny()
    def test_wrong_scope_or_profile_cannot_be_adopted(self):
        self.f.pin='e'*64;self.deny();self.f.pin='c'*64;self.f.bind+=' ';self.deny()
    def test_missing_status_is_not_a_new_workspace(self):self.f.db.execute('DELETE FROM retention_status');self.deny()
    def test_changed_anchor_refuses_before_work(self):self.f.db.execute("UPDATE anchor SET id='other'");self.deny()
    def test_damaged_last_body_or_missing_table_not_success(self):
        self.f.db.execute("UPDATE kept_turns SET body=X'ff'");self.deny();self.f.db.execute('DROP TABLE kept_turns');self.deny()
    def test_empty_registered_state_has_no_confirmed_turn(self):
        for n in ('claims','kept_turns','retention_status','anchor'):self.f.db.execute('DELETE FROM '+n)
        self.assertIsNone(self.check())
    def test_unconfirmed_start_without_archive_never_replays(self):
        for n in ('kept_turns','retention_status','anchor'):self.f.db.execute('DELETE FROM '+n)
        self.assertIsNone(self.check());self.assertEqual(self.f.db.execute('SELECT id FROM claims').fetchall(),[('orig',)])
    def test_intentional_nonretention_keeps_status_without_claiming_readable(self):
        self.f.db.execute('DELETE FROM kept_turns');self.f.db.execute("UPDATE retention_status SET state='RETENTION_LIMIT'");self.assertIsNone(self.check());self.f.db.execute("UPDATE retention_status SET state='junk'");self.deny()
if __name__=='__main__':unittest.main()
