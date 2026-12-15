"""Real non-root receiver in a disposable Linux filesystem. No IM, demo or model."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / 'de-client/distribution/tenant_profile_receiver.py'


@unittest.skipUnless(os.name == 'posix' and os.geteuid() == 0, 'private Linux fixture requires root launcher')
class ReceiverFence(unittest.TestCase):
    def test_retirement_marker_survives_profile_deletion_without_blocking_sibling(self):
        with tempfile.TemporaryDirectory(prefix='de-fence-test-') as tmp:
            root = Path(tmp)
            home, markers = root/'home', root/'markers'
            home.mkdir(mode=0o700); os.chown(home, 65534, 65534); markers.mkdir(mode=0o755); markers.chmod(0o755)
            t = dict(tenant='test-org', workspace='test-company', employee='one', host='qa', instance='seat-1')
            def key(emp):return hashlib.sha256(json.dumps(['test-org',emp],separators=(',',':')).encode()).hexdigest()
            (markers/(key('one')+'-retired')).touch(mode=0o644)
            argv = ['/usr/bin/bwrap','--die-with-parent','--unshare-pid','--unshare-net','--unshare-ipc','--ro-bind','/usr','/usr',
                    *[v for n in ('bin','sbin','lib','lib64') for v in ('--symlink','usr/'+n,'/'+n)],
                    '--proc','/proc','--dev','/dev','--tmpfs','/tmp','--bind',str(home),'/seat',
                    '--perms','0755','--dir','/run','--perms','0755','--dir','/run/weyai-de',
                    '--ro-bind',str(markers),'/run/weyai-de/activate','--ro-bind',str(SOURCE),'/receiver.py',
                    '--clearenv','--setenv','HOME','/seat','--chdir','/seat','--',
                    '/usr/bin/setpriv','--reuid=65534','--regid=65534','--clear-groups','--no-new-privs','--',
                    '/usr/bin/python3','-IB','/receiver.py']
            def call(op, target):
                req=dict(op=op,target=target,revision=1,digest='1'*64,public='a'*64)
                proc=subprocess.run(argv,input=json.dumps(req).encode(),capture_output=True,timeout=10)
                self.assertTrue(proc.stdout,proc.stderr.decode(errors='replace')[:500])
                return proc.returncode,json.loads(proc.stdout)
            # Other seats on the same target still work normally.
            self.assertEqual(call('authorize', t|{'employee':'two'})[0],0)
            for op in ('authorize','apply','activate','presence','inspect'):
                with self.subTest(op=op):
                    self.assertEqual(call(op,t),(2,{'error':'DEPARTURE_FENCED'}))
            self.assertEqual([p.name for p in (home/'.weyai-de-profiles').iterdir()],[key('two')])

if __name__=='__main__':unittest.main()
