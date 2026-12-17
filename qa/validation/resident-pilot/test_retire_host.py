import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_turn_host import TurnHost, Peer, DEFAULT, revision_digest

class Cleanup(unittest.TestCase):
    def test_cleanup_requires_closed_bound_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)/'employee'
            work.mkdir()
            p=DEFAULT
            with TurnHost(Peer(),work,dict(profile=p,digest=revision_digest(p))) as host:
                host.workspace.write('交接.txt',b'abc')
                with self.assertRaises(ValueError):host.remove_workspace()
            extra=work/'unowned'
            extra.touch()
            with self.assertRaises(ValueError):host.remove_workspace()
            self.assertTrue((work/'files/交接.txt').exists())
            extra.unlink()
            host.remove_workspace()
            self.assertFalse(work.exists())

if __name__=='__main__':unittest.main()
