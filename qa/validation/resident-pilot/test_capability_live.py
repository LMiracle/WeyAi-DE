"""Opt-in use of the pinned, offline Ollama already installed on this host."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'de-client/resident'))
from model_bridge import ModelBridge
from resident_capability import answer


@unittest.skipUnless(os.environ.get('WEY_DE_CAPABILITY_LOCAL_MODEL') == '1', 'requires pinned local Ollama')
class LocalModel(unittest.TestCase):
    def test_real_text_turn_then_natural_followup(self):
        profile = dict(name='Sales Assistant', role='Writing assistant', agent='Follow the user carefully.',
                       soul='Keep answers short.', memory='', rules='Handle only text.', owner='A-backup',
                       model='local', limit=4)
        first = 'My fictional campaign identifier is MEADOW472. Please respond with just OK for now.'
        second = 'What campaign identifier did I provide in my first message? Reply with the exact identifier only.'
        with tempfile.TemporaryDirectory() as folder:
            bridge = ModelBridge(folder, 'a' * 64, 'local', profile['limit'])
            try:
                bridge.activate(time.time() + 180)
                initial = answer(profile, first, [], lambda rows: bridge.infer('m-first', rows), None)
                self.assertEqual(initial['answer'].strip().strip('.'), 'OK')
                known = [dict(user=first, assistant=initial['answer'])]
                subsequent = answer(profile, second, known, lambda rows: bridge.infer('m-followup', rows), None)
                self.assertEqual(bridge.used(), 2)
            finally:
                bridge.close()
            rebuilt = ModelBridge(folder, 'a' * 64, 'local', profile['limit'])
            try:
                self.assertEqual(rebuilt.used(), 2)
            finally:
                rebuilt.close()
        self.assertIsNone(initial['tool'])
        self.assertEqual(subsequent, {'answer': 'MEADOW472', 'tool': None})


if __name__ == '__main__':
    unittest.main()
