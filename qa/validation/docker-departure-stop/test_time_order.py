"""Chronology at the host stop journal: synthetic process facts + original retained engine facts."""
from contextlib import closing
from hashlib import sha256
import json
import sys
import unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import test_stop as fixture
from store import Problem


class StopClock(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.Stop()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.start = '2026-12-12T14:00:00.123456789Z'
        self.fx.live['started_at'] = self.fx.dead['started_at'] = self.start

    def assert_unknown_after_single_dispatch(self, end):
        f = self.fx
        f.dead['finished_at'] = end
        self.assertEqual(f.run_once(), {'state': 'unknown'})
        self.assertEqual(f.stop.status(f.db, f.snapshot, f.req, f.grant), {'state': 'unknown'})
        self.assertEqual(f.run_once(), {'state': 'unknown'})
        f.peer.stop.assert_called_once_with(f.snapshot['container_id'])
        with closing(f.stop.open_journal(f.db, 'ro')) as db:
            self.assertEqual(tuple(db.execute('SELECT started_at,finished_at FROM stop_claims').fetchone()), (self.start,None))

    def test_finish_one_nanosecond_earlier_never_commits(self):
        self.assert_unknown_after_single_dispatch('2026-12-12T14:00:00.123456788Z')

    def test_equal_instants_with_different_precision_never_commit(self):
        self.start = '2026-12-12T14:00:00.120Z'
        self.fx.live['started_at'] = self.fx.dead['started_at'] = self.start
        self.assert_unknown_after_single_dispatch('2026-12-12T14:00:00.120000000Z')

    def test_one_nanosecond_later_preserves_original_spelling(self):
        f = self.fx
        end = '2026-12-12T14:00:00.123456790Z'; f.dead['finished_at'] = end
        expected = f.run_once()
        self.assertEqual((expected['state'], expected['started_at'], expected['finished_at']), ('stopped',self.start,end))
        self.assertEqual(f.stop.status(f.db,f.snapshot,f.req,f.grant),expected)
        f.peer.stop.assert_called_once()

    def test_noncanonical_start_refused_before_dispatch(self):
        f = self.fx
        for value in ('2026-12-12T14:00:00.123456789+00:00','2026-12-12T14:00:00.1234567890Z', '2026-02-30T00:00:00Z'):
            with self.subTest(value=value):
                f.live['started_at'] = value
                with self.assertRaisesRegex(Problem,'DOCKER_STOP_IDENTITY_CHANGED'):f.run_once()
                self.assertEqual(f.stop.status(f.db,f.snapshot,f.req,f.grant),{'state':'not_started'})
                f.peer.stop.assert_not_called()

    def test_inconsistent_historical_row_is_spent_and_never_repaired(self):
        f = self.fx; seat,pin = f.stop.scope(f.snapshot,f.req,f.grant)
        tup = (seat,f.req,f.grant,pin,f.snapshot['container_id'],self.start,'2026-12-12T14:00:00.123456788Z')
        with closing(f.stop.open_journal(f.db,'rw')) as db: db.execute('INSERT INTO stop_claims VALUES(?,?,?,?,?,?,?)',tup)
        before = f.db.read_bytes()
        self.assertEqual(f.stop.status(f.db,f.snapshot,f.req,f.grant), {'state':'unknown'})
        self.assertEqual(f.run_once(),{'state':'unknown'}); f.peer.observe.assert_not_called(); f.peer.stop.assert_not_called()
        self.assertEqual(f.db.read_bytes(),before)

    def test_retained_real_employee_pair_agrees_without_engine(self):
        f=self.fx; adoption=json.loads((ROOT/'qa/verification/adoptions/docker-stopped-reader-c7956674b3a7d78c.json').read_text('utf8')); raw=(ROOT/adoption['receipt']).read_bytes()
        self.assertEqual(sha256(raw).hexdigest(),adoption['receipt_sha256']); old=json.loads(raw)
        self.assertEqual((old['exit'],old['stop_dispatches']), (0,1)); live=old['stopped_observation']; row=old['stop']
        self.assertEqual((live['started_at'],live['finished_at'],live['container_id']), (row['started_at'],row['finished_at'],row['container_id']))
        facts={k:live[k] for k in ('started_at','finished_at','container_id','running','status')}; facts['restarts']=live['restart_count']
        self.assertEqual(f.stop.process_fact(facts,row['container_id'],'exited'),facts);f.peer.stop.assert_not_called()

if __name__ == '__main__': unittest.main()
