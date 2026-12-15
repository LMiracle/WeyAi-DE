"""Contract for the pilot transport add-on, independent of the builder's inventory."""
import hashlib, io, os, subprocess, sys, tarfile, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PRODUCT = ROOT/'de-client/transport/im-link'
BUILDER = PRODUCT/'packaging/build_deb.py'
NAME = 'weyai-de-im-link'
VERSION = '0.1.0~pilot1-1'
DEB = f'{NAME}_{VERSION}_amd64.deb'
FILES = {'opt/weyai-de/service/im_link.py':PRODUCT/'im_link.py',
         **{'usr/lib/systemd/system/'+NAME+s:PRODUCT/(NAME+s) for s in ('.service','.socket')},
         'usr/share/doc/'+NAME+'/README.md':PRODUCT/'packaging/ADMIN.md'}

def inspect_deb(path):
    def members(flag):
        raw=subprocess.check_output(['dpkg-deb',flag,path]);rows={}
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as tf:
            for x in tf:
                n=x.name.removeprefix('./');assert not n.startswith('/') and '..' not in Path(n).parts and n not in rows and x.uid==x.gid==0
                if x.isdir():assert x.mode==0o755;continue
                assert x.isreg() and x.mode==0o644;rows[n]=tf.extractfile(x).read()
        return rows
    data,ctrl=members('--fsys-tarfile'),members('--ctrl-tarfile');assert set(data)==set(FILES) and set(ctrl)=={'control','md5sums'}
    for n,p in FILES.items():assert data[n]==p.read_bytes()
    fields=[subprocess.check_output(['dpkg-deb','-f',path,k],text=True).strip() for k in ['Package','Version','Architecture','Depends']]
    assert fields==[NAME,VERSION,'amd64','weyai-de-worker-host (= 0.1.0~pilot1-1), python3 (>= 3.11), systemd (>= 252)']
    return {n:hashlib.sha256(v).hexdigest() for n,v in sorted(data.items())}

class PilotDeb(unittest.TestCase):
    def test_build_inspect_repeat_and_no_overwrite(self):
        self.assertTrue(BUILDER.is_file(),'Missing independent IM link package builder')
        with tempfile.TemporaryDirectory() as t:
            def build(dest):return subprocess.run([sys.executable,'-IB',BUILDER,dest],capture_output=True)
            a,b=[Path(t)/x for x in ('a','b')]
            for dest in (a,b):
                p=build(dest);self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(len(inspect_deb(dest/DEB)),4)
            self.assertEqual((a/DEB).read_bytes(),(b/DEB).read_bytes());self.assertNotEqual(build(a).returncode,0);self.assertEqual((a/DEB).read_bytes(),(b/DEB).read_bytes())

if __name__=='__main__':unittest.main()
