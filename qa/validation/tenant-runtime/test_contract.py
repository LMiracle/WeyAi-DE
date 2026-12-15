"""Offline harness checks: no WSL scope, Cumora, worker, or model listener."""
import json
from pathlib import Path
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import run
from scenario import Profile, QUESTION, check_packet, g_im, native_company


class Contracts(unittest.TestCase):
    def test_reuse_namespace_entry_only(self):
        source = (Path(__file__).resolve().parents[1]/'a02-web/namespace.sh').read_text(encoding='utf-8')
        self.assertEqual(run.namespace_script(source, '0123456789abcdef').decode(),
                         source.replace('qa/validation/a02-web/scenario.py "$1"',
                                        'qa/validation/tenant-runtime/scenario.py "$1" 0123456789abcdef'))
        with self.assertRaises(ValueError):
            run.namespace_script(source, 'x; exit')

    def test_native_bootstrap_seeds_only_one_agent_and_observes_heartbeat(self):
        source = (Path(__file__).resolve().parents[1]/'a02-web/im_host.ts').read_text(encoding='utf-8')
        original_agents = g_im.AGENTS
        original_overlay = g_im._host_overlay

        @contextmanager
        def inspect_overlay():
            yield g_im._host_overlay(source)

        with patch.object(g_im, 'company', inspect_overlay), native_company() as host:
            self.assertEqual(g_im.AGENTS, ('A-sales',))
            self.assertIn('of ["A-sales"]', host)
            self.assertIn("req.path==='/api/computers/heartbeat'", host)
            self.assertIn("res.once('finish'", host)
            self.assertIn("'ok\\n'", host)
            self.assertIn("app.use('/api',api)", host)
        self.assertIs(g_im._host_overlay, original_overlay)
        self.assertEqual(g_im.AGENTS, original_agents)

    def test_model_packet_must_carry_installed_persona_and_only_exact_dm(self):
        profile = Profile('0123456789abcdef')
        system = '\n'.join(profile.fields[k] for k in ('soul', 'agent', 'rules'))
        packet = dict(model='deployment-chat', stream=True, messages=[
            dict(role='system', content=[dict(type='text', text=system)]),
            dict(role='user', content=QUESTION)])
        validate = lambda: check_packet(json.dumps(packet).encode(), profile, ('synthetic-device-token',))
        self.assertTrue(all(validate().values()))
        for field, value in [('tools', [{'type': 'function'}]), ('tool_choice', 'auto'),
                             ('unexpected', profile.fields['memory']), ('unexpected', 'synthetic-device-token')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                packet[field] = value
                try:
                    validate()
                finally:
                    del packet[field]
        for field in ('soul', 'agent', 'rules'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                packet['messages'][0]['content'] = system.replace(profile.fields[field], '')
                validate()
        packet['messages'][0]['content'] = system
        packet['messages'][1]['content'] += '!'
        with self.assertRaises(ValueError):
            validate()


if __name__ == '__main__':
    unittest.main()
