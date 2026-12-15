"""Cleanup-history boundary only: temporary SQLite, inert host, retained real wire vector. No Docker/IM."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json, os, sys, tempfile, unittest
from unittest.mock import patch
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[2]
sys.path[:0]=[str(Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch/weyai-docker-cleanup-crypto'), str(HERE.parent/'docker-departure-cleanup')]
import test_cleanup as fx
import docker_departure_cleanup as c

class History(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=fx.SCRATCH); self.addCleanup(tmp.cleanup)
        mock=patch.object(c.time,'time',return_value=fx.NOW);mock.start();self.addCleanup(mock.stop)
        self.f=fx.Fixture(Path(tmp.name)/'cleanup.sqlite');c.provision_journal(self.f.path)
    def refused(self):
        f=self.f; before=f.path.read_bytes()
        with self.assertRaises(c.Problem):f.execute()
        self.assertEqual(before,f.path.read_bytes());self.assertEqual(f.calls,[]);self.assertEqual(f.status(),{'state':'not_started'})
    def test_positive_requires_fresh_member_and_sql_not_just_status(self):
        f=self.f;self.assertEqual(f.execute()['state'],'complete');self.assertEqual(getattr(f,'history_reads',[]),['member','sql']);self.assertEqual(len(f.calls),6)
        self.assertEqual(f.status()['state'],'complete');self.assertEqual(f.execute()['state'],'complete');self.assertEqual(f.history_reads,['member','sql'])
    def test_absent_readers_or_legacy_leaf_denied_before_first_remove(self):
        f=self.f;f.read_history=None;self.refused()
    def test_pre_stop_and_both_post_reads_cannot_be_jointly_replaced(self):
        f=self.f
        if hasattr(f,'before_history'):
            ob=json.loads(f.before_history); f.history_rows[0][4]='7'*64;f.history_rows[1][-1][4]='7'*64; ob['history_sha256']=fx.pin(fx.raw(f.history_rows)); f.before_history=fx.raw(ob)
        self.refused()
    def test_equal_counts_but_lost_or_changed_quote_refused(self):
        f=self.f
        if hasattr(f,'history_rows'):f.history_rows[1][-1][4]='9'*64
        self.refused()
    def test_sql_only_or_member_only_disagreement_refused(self):
        f=self.f
        if hasattr(f,'read_history'):
            old=f.read_history
            def altered(source,context):
                rows=old(source,context)
                if source=='sql':rows['rows'][1][4]='e'*64
                return rows
            f.read_history=altered
        self.refused()
    def test_different_room_owner_or_read_realm_refused(self):
        f=self.f
        if hasattr(f,'read_history'):
            old=f.read_history
            def other(source,context):return old(source,context)|{'room':'another-room'}
            f.read_history=other
        self.refused()
    def test_no_credit_for_receipt_from_earlier_real_inspection(self):
        f=self.f; scene=ROOT/'qa/validation/docker-departure-helper-native/receipts/approved-read-01/inspection-native-v2.json';buf=scene.read_bytes();self.assertEqual(sha256(buf).hexdigest(),'403a49940e20b7066b1123806e583cd52aba18a1e82084d76e87f636fd57100c');r=json.loads(buf);f.before_history=fx.raw(r['observation']);self.refused()
    def test_retained_real_rows_match_wire_without_any_new_live_call(self):
        from docker_departure_cleanup import checked_history_rows
        r=json.loads((ROOT/'qa/validation/docker-departure-helper-native/receipts/approved-read-01/inspection-native-v2.json').read_bytes());o=r['observation'];want={k:o[k] for k in ('messages','quoted_messages','history_sha256')};self.assertEqual(checked_history_rows(r['before']['rows']),want)
    def test_invalid_types_duplicate_ids_unordered_or_dangling_quotes_refused(self):
        from docker_departure_cleanup import checked_history_rows
        h='1'*64;q=['q',1,'owner','text',h];r=['r',2,'employee','text',h];valid=[q+[None],r+[list(q)]]
        self.assertEqual(checked_history_rows(valid)['quoted_messages'],1)
        for row,col,value in [(0,1,True),(1,0,'q'),(1,1,1),(1,5,['missing',1,'owner','text',h]),(1,5,['q',1,'other','text',h]),(0,4,'not-a-hash')]:
            rows=deepcopy(valid);rows[row][col]=value
            with self.assertRaises(c.Problem):checked_history_rows(rows)
    def test_long_quote_preview_need_not_equal_hash_of_full_original(self):
        from docker_departure_cleanup import checked_history_rows
        body='设备😀'*100;full=fx.pin(body.encode());preview=fx.pin(body[:240].encode());self.assertNotEqual(full,preview)
        rows=[['q',1,'owner','text',full,None],['r',2,'employee','text','8'*64,['q',1,'owner','text',preview]]];self.assertEqual(checked_history_rows(rows)['history_sha256'],fx.pin(fx.raw(rows)))

if __name__=='__main__':unittest.main()
