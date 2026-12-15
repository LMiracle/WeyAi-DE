"""Frozen assertion matrix; fixture only uses real PG for setup, locks and reads."""
from dataclasses import replace
import json
from pathlib import Path
import sys
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / 'de-im/retirement-fence/evidence'))

from native_evidence import EvidenceReader, Refused, verify_sample, sha256
from pg_fixture import Fixture, SqlError

sys.path.insert(0, str(HERE.parents[2] / 'de-server/tenant'))
from docker_departure_attestation import FENCE, _fence
from store import Problem


class NativeEvidenceTest(unittest.TestCase):
    def test_independent_origin_and_fresh_capture_fail_closed(self):
        db = Fixture()
        db.setup()
        pins, inputs = db.inputs()
        bootstrap_reader = EvidenceReader(pins, inputs, query=db.observe)

        # Origin is not obtainable before the actual coordinator commits.
        with self.assertRaisesRegex(Refused, '^origin$'):
            bootstrap_reader.origin()
        with db.busy_writer():
            with self.assertRaises(SqlError) as raised:
                db.arm(inputs, pins)
            self.assertEqual(raised.exception.state, '55P03')
        self.assertEqual(db.sql('fixture_owner', 'SELECT count(*) FROM de_evidence.origin;'), '0')
        print('CHECK active protected writer prevented arm and no record committed', flush=True)

        lease, epoch = db.arm(inputs, pins)
        pins = pins.with_identity(lease, epoch)
        reader = EvidenceReader(pins, inputs, query=db.observe)
        independent = db.admin_observed()
        self.assertEqual(independent['lease_id'], lease)
        self.assertEqual(independent['epoch'], epoch)
        self.assertEqual(independent['workspace'], pins.workspace)
        self.assertEqual(independent['realm_sha256'], pins.realm_sha256)
        origin = reader.origin()
        v = json.loads(origin)['observation']
        self.assertEqual((v['lease_id'], v['epoch'], v['committed_at']),
                         (lease, epoch, independent['committed_at']))
        self.assertEqual(v['origin_role'], 'de_evidence_origin')
        self.assertEqual(v['role_layout_sha256'], pins.role_layout_sha256)
        for key, raw in zip(('snapshot_sha256', 'grant_sha256', 'action_sha256'), inputs[:3], strict=True):
            self.assertEqual(v[key], sha256(raw))
        with self.assertRaises(SqlError) as raised:
            db.sql('de_evidence_origin', 'UPDATE de_evidence.origin SET epoch=epoch;')
        self.assertEqual(raised.exception.state, '25006')
        with self.assertRaises(SqlError) as raised:
            db.sql('de_evidence_origin', 'BEGIN READ WRITE; SELECT count(*) FROM public.sessions;')
        self.assertEqual(raised.exception.state, '42501')
        with self.assertRaises(SqlError) as raised:
            db.sql('de_evidence_capture', 'UPDATE public.messages SET body=body;')
        self.assertEqual(raised.exception.state, '42501')
        print('CHECK origin/capture distinct non-mutating roles and durable exact origin', flush=True)

        challenge, other = '12' * 32, '34' * 32
        with db.busy_writer(lock_only=True):
            with self.assertRaisesRegex(Refused, '^capture$'):
                reader.capture(origin, challenge)
        with db.busy_writer(sibling=True):
            with self.assertRaisesRegex(Refused, '^capture$'):
                reader.capture(origin, challenge)
        # Same workspace and exact protected message, attempted by an allowed
        # application login; no native route, no delete, no outside state.
        with self.assertRaises(SqlError) as raised:
            db.sql('de_native_app', "UPDATE public.messages SET body='blocked' WHERE id='original';")
        self.assertEqual(raised.exception.state, '55000')
        print('CHECK protected app update denied; protected row lock and sibling writer obstructed capture', flush=True)

        before = time.time_ns()
        sample = reader.capture(origin, challenge)
        after = time.time_ns()
        verified = verify_sample(origin, sample, reader.public_key, challenge, before, after)
        self.assertEqual(verified['origin_envelope_sha256'], sha256(origin))
        self.assertEqual(verified['capture_role'], 'de_evidence_capture')
        self.assertEqual(verified['state'], 'bounded_observation_only')
        self.assertFalse(verified['production_eligible'])
        # Even registering this sample key cannot make the unchanged product
        # contract accept these bytes, with or without envelope relabelling.
        relabelled = json.dumps({'evidence': v, 'signature': json.loads(origin)['signature']},
                                sort_keys=True, separators=(',', ':')).encode()
        for outer in (origin, relabelled):
            with self.assertRaises(Problem) as denied:
                _fence((outer, sample), reader.public_key.hex(), v, challenge, before, before, before, after)
            self.assertEqual(denied.exception.code, FENCE)
        for wire in (origin, sample):
            self.assertNotIn(b'credential_hash', wire)
            self.assertNotIn(b'receipt_sha256', wire)
            self.assertNotIn(b'exclusive-native-writers/1', wire)
            self.assertNotIn(b'isolated secret DM text', wire)
        self.assertGreaterEqual(len(verified['blockers']), 3)
        for swap in (sample + b' ', origin.replace(b'native-db-origin', b'native-db-forged')):
            with self.assertRaises(Refused):
                verify_sample(origin, swap, reader.public_key, challenge, before, after)
            with self.assertRaises(Refused):
                reader.capture(swap, other)
        with self.assertRaises(Refused):
            verify_sample(origin, sample, reader.public_key, other, before, after)
        later_before = time.time_ns()
        newer = reader.capture(origin, other)
        newer_verified = verify_sample(origin, newer, reader.public_key, other, later_before, time.time_ns())
        self.assertGreater(newer_verified['observed_at'], verified['observed_at'])
        print('CHECK challenge signature/outer-envelope hash/freshness; observation never eligible', flush=True)

        for changed_inputs in (db.changed_ticket(inputs, request_id='cd' * 16),
                               db.changed_ticket(inputs, expires=json.loads(inputs.action)['ticket']['expires'] - 1)):
            with self.assertRaisesRegex(Refused, '^origin$'):
                EvidenceReader(pins, changed_inputs, query=db.observe).origin()
        with self.assertRaisesRegex(Refused, '^origin$'):
            EvidenceReader(replace(pins, realm_sha256='f0' * 32), inputs, query=db.observe).origin()
        for change in ({'lease_id': 'a7' * 16}, {'epoch': 'a8' * 16}):
            with self.assertRaisesRegex(Refused, '^origin$'):
                EvidenceReader(replace(pins, **change), inputs, query=db.observe).origin()
        other_grant = db.changed_grant(inputs, 'f1' * 16)
        with self.assertRaisesRegex(Refused, '^origin$'):
            EvidenceReader(pins, other_grant, query=db.observe).origin()
        with self.assertRaisesRegex(Refused, '^origin$'):
            EvidenceReader(pins, db.changed_host(inputs), query=db.observe).origin()
        self.assertEqual(db.sql('fixture_owner', "SELECT count(*) FROM de_evidence.origin WHERE workspace='scope';"), '1')
        print('CHECK changed original action/request/grant/snapshot/realm/lease/epoch refused', flush=True)

        for alter, restore in (
            ('ALTER TABLE public.messages DISABLE TRIGGER de_retire_guard;',
             'ALTER TABLE public.messages ENABLE TRIGGER de_retire_guard;'),
            ('GRANT UPDATE ON public.messages TO de_evidence_capture;',
             'REVOKE UPDATE ON public.messages FROM de_evidence_capture;'),
        ):
            db.sql('fixture_owner', alter)
            with self.assertRaisesRegex(Refused, '^capture$'):
                reader.capture(origin, '65' * 32)
            db.sql('fixture_owner', restore)
        # Pin liveness changes over time even when row identities/prepared
        # evidence do not. This changes an observed session in the fixture only.
        observed_pin = db.read_native_pins()
        self.assertTrue(observed_pin, 'guard and admission controls restored before live-pin denial')
        db.drift_pin()
        self.assertFalse(db.read_native_pins())
        with self.assertRaisesRegex(Refused, '^capture$'):
            reader.capture(origin, '76' * 32)
        db.remove_origin()
        with self.assertRaisesRegex(Refused, '^origin$'):
            reader.origin()
        self.assertEqual(db.sql('fixture_owner', 'SELECT count(*) FROM de_native.operation;'), '0')
        self.assertEqual(db.sql('fixture_owner', "SELECT count(*) FROM public.messages WHERE id='original' AND body='isolated secret DM text';"), '1')
        print('CHECK DDL/ACL/pin drift and missing origin refused; original message and zero native operations', flush=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
