from pathlib import Path
import unittest,sys,sqlite3
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'de-client/pilot'),str(ROOT/'de-client/sales')]
import pilot_policy as policy

class Resume(unittest.TestCase):
    def test_reopen_preserves_confirmed_turns_only(self):
        with sqlite3.connect(':memory:') as db:
            self.assertTrue(hasattr(policy,'open_progress'),'No restartable workspace')
            self.assertEqual(policy.open_progress(db,'scopeA'),[])
            policy.remember(db,'m1','甲','r1','乙')
            db.execute("INSERT INTO origin_hash VALUES('unconfirmed','ignored')")
            self.assertEqual(policy.open_progress(db,'scopeA'),[dict(user='甲',assistant='乙')])
            with self.assertRaises(ValueError):policy.open_progress(db,'scopeB')
            self.assertEqual(db.execute('SELECT mid,rid FROM confirmed').fetchall(),[('m1','r1')])
    def test_transition_requires_fresh_generation_and_no_pending(self):
        self.assertTrue(hasattr(policy,'accept_control'),'No scoped maintenance')
        for action,state in (('pause','running'),('resume','paused'),('upgrade','running'),('rollback','running')):
            current=dict(state=state,version='1.0.1' if action=='rollback' else '1.0.0',generation=4)
            self.assertTrue(policy.accept_control(action,current,4))
            self.assertFalse(policy.accept_control(action,current,3))
            self.assertFalse(policy.accept_control(action,current|dict(state='unknown'),4))
        self.assertFalse(policy.accept_control('resume',current,4))
        self.assertFalse(policy.accept_control('upgrade',current,4))
        self.assertFalse(policy.accept_control('pause',current,True))
        self.assertFalse(policy.accept_control('shell',current,4))
if __name__=='__main__':unittest.main()
