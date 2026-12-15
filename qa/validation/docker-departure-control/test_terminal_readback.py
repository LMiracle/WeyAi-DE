"""Real admin HTTP/SQLite + tenant signer + separate host SQLite reader. No Docker or IM.
Host rows are seeded test data, never evidence of real stops, revocations or removals.
"""
from contextlib import closing
from pathlib import Path
import json, os, sqlite3, sys, unittest
from unittest.mock import Mock, patch
HERE = Path(__file__).resolve().parent
SITE = Path(os.environ['LOCALAPPDATA']) / 'hermes/cache/scratch/weyai-docker-cleanup-crypto'
sys.path[:0] = [str(HERE), str(SITE)]
import test_admission_http as fx
import docker_departure_cleanup as clean
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


class Publication(unittest.TestCase):
    def setUp(self):
        f = self.f = fx.AdmissionHttp('test_pairing_grant_alone_does_not_allow_retirement')
        f.resolve_reader=lambda _:self.reader
        f.setUp(); self.addCleanup(f.doCleanups)
        self.db = (f.case.f.db.parent / 'host-cleanup.sqlite').resolve()
        clean.provision_journal(self.db)
        self.file_id = clean.identity(self.db)
        self.pub = f.case.pub
        self.other_pub = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
        self.grant = dict(format='de-docker-im-grant/1', snapshot_sha256=fx.digest(fx.canon(f.snap).encode()),
            grant_id='e'*32, public=self.pub, executor_public=self.other_pub, manager='manager',owner='member',
            engine_id='engine-synthetic',relay_id='b'*64,relay_started_at='2026-12-12T01:02:03Z', sessions_sha256='b'*64)
        self.trust = (self.pub, self.other_pub, clean.packed(self.grant))
        self.action, self.lookups, self.verified, self.dispatched = None, [], None, None
        self.before_read = lambda: None
        f.peer.explicit_checks = dict.fromkeys(clean.CHECKS, True)
        original_send = f.peer.departure_execute
        def send(ticket,sig):
            self.action = ticket
            ans = original_send(ticket,sig)
            if self.verified is not None:self.seed(self.verified,self.dispatched)
            self.before_read()
            return ans  # Always reports every step complete, even if host recorded nothing.
        f.peer.departure_execute = send
        parent = self
        class OnlyReader:
            docker_departure_protocol = 'de-docker-retire/1'
            def departure_status(_,ticket,sig):
                parent.lookups.append(ticket)
                reader = clean.CleanupJournalReader(parent.db, identity_pin=parent.file_id, trust=parent.trust)
                return reader.departure_status(ticket,sig)
        self.reader = OnlyReader()

    def seed(self, verified, dispatched):
        f=self.f; t=self.action
        fields=clean.keys(t,self.grant,fx.digest(self.trust[2])) | dict(stop_sha256='a'*64,native_sha256='b'*64,
            initial_sha256='c'*64,window_sha256='d'*64,verified=verified,dispatched=dispatched)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('INSERT INTO cleanup_claims('+','.join(fields)+') VALUES('+','.join(':'+k for k in fields)+')',fields);db.commit()
    def state(self):
        with self.f.case.f.s.tx() as db:
            row = db.execute('SELECT state,checks FROM departures').fetchone();return row['state'], json.loads(row['checks'])
    def submit(self):return self.f.post(self.f.route,self.f.body)
    def query(self):return self.f.post(self.f.route+'-check',{'request_id':self.action['request_id']})
    def test_empty_host_journal_cannot_publish_execution_success(self):
        status,r=self.submit();self.assertEqual((status,r['state']),(202,'pending_reconcile'));self.assertFalse(any(r['checks'].values()));self.assertEqual(self.state(),(r['state'],r['checks']))
        self.assertEqual(len(self.lookups),1);self.assertEqual(len(self.f.peer.writes),1)
        self.assertEqual(self.submit(),(status,r));self.assertEqual(len(self.lookups),1);self.assertEqual(len(self.f.peer.writes),1)
    def test_partial_host_row_can_publish_only_its_own_prefix(self):
        self.verified,self.dispatched=4,5;status,r=self.submit();self.assertEqual((status,r['state']),(202,'pending_reconcile'))
        self.assertEqual(r['checks'],{k:k in clean.NATIVE for k in clean.CHECKS});self.assertEqual(self.state(),(r['state'],r['checks']))
        self.assertEqual(len(self.lookups),1);self.assertEqual(len(self.f.peer.writes),1)
    def test_full_row_is_read_with_status_ticket_and_never_executes_twice(self):
        self.verified=self.dispatched=6;status,r=self.submit();self.assertEqual((status,r['state']),(200,'departed'));self.assertTrue(all(r['checks'].values()))
        self.assertEqual(len(self.lookups),1);q=self.lookups[0];self.assertEqual(q['format'],'de-docker-retire-status/1')
        for k in ('request_id','grant_id','snapshot'):self.assertEqual(q[k],self.action[k])
        self.assertEqual(self.query()[1]['state'],'departed');self.assertEqual(len(self.lookups),1);self.assertEqual(len(self.f.peer.writes),1)
    def test_missing_record_then_reopen_reads_original_without_mutation(self):
        self.assertEqual(self.submit()[0],202);self.assertEqual(len(self.lookups),1)
        self.seed(6,6);before=self.db.read_bytes();status,r=self.query();self.assertEqual((status,r['state']),(200,'departed'))
        self.assertEqual(self.db.read_bytes(),before);self.assertEqual(len(self.f.peer.writes),1);self.assertEqual(len(self.lookups),2)
        self.assertEqual(len({t['request_id'] for t in self.lookups}),1)
    def test_changed_anchor_blocks_publication_even_with_completed_row(self):
        self.verified=self.dispatched=6;self.file_id=(self.file_id[0],self.file_id[1]+1);s,r=self.submit()
        self.assertEqual((s,r['state']),(202,'pending_reconcile'));self.assertFalse(any(r['checks'].values()));self.assertEqual(len(self.lookups),1);self.assertEqual(len(self.f.peer.writes),1)
    def test_execution_peer_cannot_serve_as_independent_reader(self):
        f=self.f; self.verified=self.dispatched=6
        self.reader=f.peer
        s,r=self.submit()
        self.assertEqual((s,r['state']),(202,'pending_reconcile'));self.assertFalse(any(r['checks'].values()))
        self.assertFalse(f.peer.reads);self.assertEqual(len(f.peer.writes),1)
        self.assertEqual(self.query()[1]['state'],'pending_reconcile');self.assertEqual(len(self.lookups),0);self.assertEqual(len(f.peer.writes),1)
    def test_revoked_admin_is_not_allowed_to_query_host_or_publish(self):
        self.verified=self.dispatched=6;self.before_read=lambda:self.f.case.f.s.grant('alpha',self.f.case.actor,'viewer')
        self.assertEqual(self.submit(),(403,{'error':'FORBIDDEN'}));self.assertFalse(self.lookups);self.assertEqual(self.state(),('pending_reconcile',dict.fromkeys(clean.CHECKS,False)))
    def test_action_domain_or_modified_signature_cannot_read_private_row(self):
        self.verified=self.dispatched=6;self.submit();self.assertEqual(len(self.lookups),1)
        reader=clean.CleanupJournalReader(self.db, identity_pin=self.file_id, trust=self.trust)
        t,sig=self.f.peer.writes[0]; before=self.db.read_bytes()
        for ticket,signature in [(t,sig),(self.lookups[0], '0'*128)]:
            with self.assertRaises(clean.Problem):reader.departure_status(ticket,signature)
        self.assertEqual(self.db.read_bytes(),before);self.assertFalse(hasattr(reader,'departure_execute'))

if __name__=='__main__': unittest.main()
