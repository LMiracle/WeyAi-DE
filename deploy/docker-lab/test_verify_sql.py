"""Unit tests for the read-only SQL evidence join. These fixtures are not lab results."""
import copy
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_sql import compare_phases


class SqlJoin(unittest.TestCase):
    def setUp(self):
        self.owner, self.device, self.assignment = 'A-backup', 'comp-synthetic', 'assignment-unit'
        self.history = []
        self.pgrows = []
        for i, (author, quote) in enumerate(((self.owner,None),('A-sales','m0'),(self.owner,None),('A-sales','m2'))):
            r=dict(id='m'+str(i), room='r', author=author, quote=quote, body='仅单测'+str(i))
            self.history.append(r)
            self.pgrows.append({**{k:r[k] for k in ('id','room','author','quote')},'body_sha':hashlib.sha256(r['body'].encode()).hexdigest(),'sequence':i+3})
        def grab(observed, seen, n):
            return dict(observed=observed, seats=[dict(tenant='A',employee='A-sales',computer=self.device,assignment=self.assignment,active=True,version='weyai-de-resident/1',last_seen=seen)], rows=copy.deepcopy(self.pgrows[:n]),im_runs=0,im_llm=0)
        self.stages=[grab(20,17,2),grab(23,17,2),grab(40,36,2),grab(41,36,4)]
    def verify(self):return compare_phases(self.stages,self.history,self.device,self.assignment)
    def test_positive(self): self.assertEqual(self.verify()['confirmed_message_ids'],['m0','m1','m2','m3'])
    def test_old_online_not_reused(self):
        self.stages[2]['seats'][0]['last_seen']=22
        with self.assertRaisesRegex(ValueError,'FRESH_HEARTBEAT'):self.verify()
    def test_device_and_assignment_not_rebound(self):
        self.stages[3]['seats'][0]['assignment']='other'
        with self.assertRaisesRegex(ValueError,'ASSIGNMENT'):self.verify()
    def test_extra_reply_not_ignored(self):
        self.stages[3]['rows'].append({**self.pgrows[-1],'id':'extra','sequence':10})
        with self.assertRaisesRegex(ValueError,'DIALOG_ROWS'):self.verify()
    def test_body_and_quote_correspond(self):
        self.stages[3]['rows'][3]['quote']='m0'
        with self.assertRaisesRegex(ValueError,'DIALOG_ROWS'):self.verify()
    def test_db_write_by_second_engine_rejected(self):
        self.stages[3]['im_runs']=1
        with self.assertRaisesRegex(ValueError,'SECOND_ENGINE'):self.verify()
    def test_stored_sequence_preserved(self):
        self.stages[2]['rows'][0]['sequence']=2
        with self.assertRaisesRegex(ValueError,'RESTART_HISTORY'):self.verify()

if __name__=='__main__':unittest.main()
