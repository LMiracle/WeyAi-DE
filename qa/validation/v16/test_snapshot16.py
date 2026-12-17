import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'deploy/enterprise16'))
import snapshot16 as snap
class Restore(unittest.TestCase):
 def test_set(self):
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);src=root/'source';dest=root/'target';backup=root/'backup';backup.mkdir()
        for role in ('server','im','worker1','worker2'):
            for base in (src,dest):(base/role).mkdir(parents=True)
            (src/role/'state').write_text(role)
        snap.pack_set(src,backup)
        bad=backup/'worker2.tar';original=bad.read_bytes();bad.write_bytes(b'X')
        with self.assertRaises(ValueError):snap.restore_set(backup,dest)
        self.assertFalse(any((dest/'server').iterdir()))
        bad.write_bytes(original);snap.restore_set(backup,dest)
        for role in snap.ROLES:self.assertEqual((dest/role/'state').read_text(),role)
        with self.assertRaises(ValueError):snap.restore_set(backup,dest)
 def test_offline(self):
    with tempfile.TemporaryDirectory() as d:
        root=Path(d); src=root/'src';src.mkdir();(src/'state').write_bytes(b'0')
        out=root/'snapshot.tar';snap.pack(src,out,'server','v1.6')
        with self.assertRaises(ValueError):snap.restore(out,root/'bad','im','v1.6')
        with self.assertRaises(ValueError):snap.restore(out,root/'bad','server','v1.5')
        snap.restore(out,root/'new','server','v1.6');self.assertEqual((root/'new/state').read_bytes(),b'0')
        with self.assertRaises(ValueError):snap.restore(out,src,'server','v1.6')
        out.write_bytes(b'broken')
        with self.assertRaises(ValueError):snap.restore(out,root/'bad','server','v1.6')
        self.assertFalse((root/'bad').exists())
if __name__=='__main__':unittest.main()
