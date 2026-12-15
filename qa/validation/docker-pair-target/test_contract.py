"""Only the targeted Docker host delta, no business replay."""
from contextlib import nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'de-server/tenant'))
from docker_target import DockerTarget
from store import Problem

T = dict(tenant='pair-qa', workspace='pair-company', employee='pair-worker', host='pair-host', instance='pair-inst')
OLD = dict(T, context='desktop-linux', engine_id='12345678-abcd-1234-abcd-0123456789ab',
           image_id='sha256:' + 'a' * 64, relay_id='b' * 64, boot_volume='pair-qa-boot', revision=7, digest='c' * 64)
NEW = dict(OLD, pair_owner='pair-owner', pair_volume='pair-qa-grant')
A = T, 7, 'c' * 64


class Contract(unittest.TestCase):
    def test_exact_variant_and_scoped_private_volume(self):
        t = DockerTarget(NEW)
        self.assertEqual(t._vol['pair'], NEW['pair_volume'])
        self.assertEqual(t._labels('pair'), {'com.weyai.de.' + k: v for k, v in
                         dict(tenant=T['tenant'], employee=T['employee'], instance=T['instance'], role='pair').items()})
        self.assertNotIn('pair', [spec[0] for spec in t._worker_specs()])
        for delta in [dict(pair_owner=T['employee']), dict(pair_volume=OLD['boot_volume']),
                      dict(pair_volume=t._vol['signed']), dict(pair_owner=None), dict(extra='no')]:
            with self.subTest(delta=delta), self.assertRaises(Problem):
                DockerTarget(NEW | delta)
        for field in ('pair_volume', 'pair_owner'):
            with self.assertRaises(Problem):
                DockerTarget({k: v for k, v in NEW.items() if k != field})

    def test_scope_forbids_worker_as_grant_consumer(self):
        t = DockerTarget(NEW)
        c = {'Id': 'e' * 64}
        def listed(_, *args):
            return {c['Id']} if args[-1].endswith(('role=worker', NEW['pair_volume'])) else set()
        with patch.object(t, '_listed', side_effect=listed), self.assertRaisesRegex(Problem, '^DOCKER_VOLUME_IN_USE$'):
            t._scope_users(None, c)

    def test_mounts_and_network_are_fixed(self):
        t = DockerTarget(NEW)
        d = SimpleNamespace(obj=Mock(return_value={}))
        with patch.object(t, '_volume'):
            t._helper(d, 'pair', {})
            t._helper(d, 'pair_status', {})
            t._helper(d, 'pair_approve', {})
            t._helper(d, 'receiver', {})
        calls = [c.args for c in d.obj.call_args_list]
        self.assertIn('--network=container:' + OLD['relay_id'], calls[0])
        self.assertIn('type=volume,source=pair-qa-grant,target=/pair-grant,volume-nocopy', calls[0])
        self.assertIn('type=volume,source=pair-qa-boot,target=/boot-data,volume-nocopy', calls[0])
        for cmd in calls[1:3]:
            self.assertIn('--network=none', cmd)
            self.assertIn('type=volume,source=pair-qa-grant,target=/pair-grant,volume-nocopy,readonly', cmd)
            self.assertIn('type=volume,source=pair-qa-boot,target=/boot-data,volume-nocopy,readonly', cmd)
        self.assertIn('--network=none', calls[3])
        self.assertFalse(any('/pair-grant' in arg for arg in calls[3]))

    def test_stored_receipt_shape_is_checked(self):
        t = DockerTarget(NEW)
        d = SimpleNamespace(check=lambda: None)
        ticket = {'request_id': 'f' * 32}
        receipt = dict(format='de-paired/1', target=T, revision=7, digest=A[-1], owner='pair-owner',
                       request_id=ticket['request_id'], computer='pair-computer', room='pair-room')
        with patch('docker_target.gate', return_value=nullcontext()), patch('docker_target.Desktop', return_value=d), \
             patch.object(t, '_safety', return_value='relay-t0'), patch.object(t, '_worker', return_value=None), \
             patch.object(t, '_scope_users'), patch.object(t, '_volumes', return_value=True), \
             patch.object(t, '_helper', side_effect=[receipt, receipt | {'unexpected': 'synthetic'}]) as helper:
            self.assertEqual(t.call('pair_status', *A, ticket=ticket, signature='d' * 128), receipt)
            self.assertEqual(helper.call_args.args[1], 'pair_status')
            with self.assertRaisesRegex(Problem, '^PAIR_RECONCILE_REQUIRED$'):
                t.call('pair_status', *A, ticket=ticket, signature='d' * 128)


if __name__ == '__main__':
    unittest.main()
