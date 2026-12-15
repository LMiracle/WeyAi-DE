import sys
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from contextlib import nullcontext

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'de-server' / 'tenant'))
from store import Problem
from docker_target import DockerTarget

TARGET = dict(tenant='unit-tenant', workspace='unit-company', employee='unit-employee',
              host='unit-host', instance='inst-unit')
BINDING = dict(TARGET, context='desktop-linux', engine_id='12345678-abcd-1234-abcd-0123456789ab',
               image_id='sha256:' + 'a' * 64, relay_id='b' * 64, boot_volume='unit-boot',
               revision=7, digest='c' * 64)


class HostContract(unittest.TestCase):
    def test_wrong_targets_never_reach_docker(self):
        t = DockerTarget(BINDING)
        self.assertEqual(t.user, 'docker:inst-unit')
        for values in [(dict(TARGET, tenant='another'), 7, 'c' * 64),
                       (TARGET, True, 'c' * 64), (TARGET, 7, 'd' * 64)]:
            with self.assertRaises(Problem) as err:
                t.describe(*values)
            self.assertEqual(err.exception.code, 'TARGET_MISMATCH')

    def test_reject_untrusted_binding(self):
        for delta in [dict(context='ssh://example'), dict(image_id='test:latest'),
                      dict(relay_id='b'*12), dict(boot_volume='C:/app'), dict(extra='secret')]:
            with self.subTest(delta=delta), self.assertRaises(Problem):
                DockerTarget(dict(BINDING, **delta))

    def test_deferred_is_explicit(self):
        for op, code in [('pair','DOCKER_PAIR_UNSUPPORTED'), ('pair_status','DOCKER_PAIR_UNSUPPORTED'),
                         ('retire','DOCKER_RETIRE_UNSUPPORTED'), ('retire_status','DOCKER_RETIRE_UNSUPPORTED')]:
            with self.assertRaises(Problem) as err:
                DockerTarget(BINDING).call(op, TARGET, 7, 'c'*64)
            self.assertEqual(err.exception.code, code)

    def test_replacement_requires_exact_id(self):
        with self.assertRaises(Problem) as err:
            DockerTarget(BINDING).replace(TARGET, 7, 'c'*64, 'b'*12)
        self.assertEqual(err.exception.code, 'DOCKER_EXPECTED_ID')


    def test_replacement_does_not_retry_an_unknown_stop(self):
        t = DockerTarget(BINDING)
        a = (TARGET, 7, 'c' * 64)
        old = 'e' * 64
        c = {'Id': old, 'Config': {'Cmd': ['launch', 'f' * 32]},
             'State': {'Running': True, 'StartedAt': 'worker-t0'}}
        j = dict(phase='requested', container_id=old, generation='f' * 32,
                 started_at='worker-t0', relay_at='relay-t0')
        trace = []
        def transport(*args, **kwargs):
            trace.append(args[0])
            raise Problem(503, 'DOCKER_REPLACE_RECONCILE')
        def journal(d, req, op, **fields):
            trace.append(op)
            return j
        d = SimpleNamespace(check=lambda: None, exec=transport)
        with patch('docker_target.gate', return_value=nullcontext()), patch('docker_target.Desktop', return_value=d), \
             patch.object(t, '_safety', return_value='relay-t0'), patch.object(t, '_volumes', return_value=True), \
             patch.object(t, '_worker', return_value=c), patch.object(t, '_scope_users'), \
             patch.object(t, '_journal', side_effect=journal), patch.object(t, '_new') as new:
            with self.assertRaises(Problem):
                t.replace(*a, old)
        new.assert_not_called()
        self.assertEqual(trace, ['status', 'claim_replace', 'stop'])


if __name__ == '__main__':
    unittest.main()
