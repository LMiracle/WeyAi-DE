import json,os,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from preflight20 import probe

class Preflight(unittest.TestCase):
    def test_scope(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,DE_NODE_TARGETS=tmp),patch('preflight20.subprocess.run') as launch:
            folder=Path(tmp)/'a';folder.mkdir()
            (folder/'demo.json').write_text(json.dumps(dict(address='192.168.0.22:22',user='qa',fingerprint='SHA256:'+'a'*43)))
            for tenant,name in [('b','demo'),('a','../demo'),('a','demo.json'),('a','10.1.1.1')]:
                with self.assertRaises(ValueError):probe(tenant,name)
            launch.assert_not_called()
            launch.return_value.returncode=1;launch.return_value.stderr=b'SSH_HOST_KEY_MISMATCH\n'
            with self.assertRaisesRegex(ValueError,'SSH_HOST_KEY_MISMATCH'):probe('a','demo')
            launch.return_value.stderr=b'test-secret'
            with self.assertRaisesRegex(ValueError,'SSH_PROBE_FAILED'):probe('a','demo')
