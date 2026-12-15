import hashlib,io,json,subprocess as sp,sys,tarfile,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'qa/verification'));import ledger
PK=ROOT/'deploy/group-console-pilot';NAME='weyai-de-group-console';DEB=NAME+'_0.1.0~pilot1-2_amd64.deb';KEY='tenant.group-package-build.v1';DOC='usr/share/doc/'+NAME+'/';sha=lambda s:hashlib.sha256(s).hexdigest()
def wsl(*args):return sp.run(['wsl.exe','-d','Ubuntu-22.04','-u','miracle','--cd',str(ROOT),'--exec',*map(str,args)],capture_output=True,timeout=35)
class Package(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[KEY]);cls.dest=ledger.RUNS/KEY/fp;assert (cls.dest/'start.json').exists() and not (cls.dest/'result.json').exists();cls.deb=cls.dest/DEB;cls.manifest=json.loads((PK/'payload.json').read_text('utf8'));cls.path=cls.deb.relative_to(ROOT).as_posix()
        # The workspace mount is read-only to the WSL builder. Transfer only a complete
        # checked archive through stdout; the Windows ledger owner creates it exclusively.
        import base64
        script="""import base64,importlib.util,json,sys,tempfile
from pathlib import Path
p=Path('deploy/group-console-pilot/build.py');s=importlib.util.spec_from_file_location('builder',p);b=importlib.util.module_from_spec(s);s.loader.exec_module(b)
with tempfile.TemporaryDirectory(prefix='weyde-output-') as tmp:
 archive,pin=b.build(Path(tmp));raw=archive.read_bytes()
 try:b.build(Path(tmp))
 except FileExistsError:pass
 else:raise RuntimeError('OVERWRITE')
 assert raw==archive.read_bytes() and len(raw)<2**20
 print(json.dumps({'pin':pin,'archive':base64.b64encode(raw).decode()}))"""
        cls.result=wsl('/usr/bin/python3','-IB','-c',script)
        if cls.result.returncode==0:
            v=json.loads(cls.result.stdout);raw=base64.b64decode(v['archive'],validate=True);assert sha(raw)==v['pin'];
            with cls.deb.open('xb') as dest:dest.write(raw)

    def archive(self,opt):
        self.assertEqual(self.result.returncode,0);self.assertTrue(self.deb.is_file());cmd=wsl('dpkg-deb',opt,self.path);self.assertEqual(cmd.returncode,0);return tarfile.open(fileobj=io.BytesIO(cmd.stdout),mode='r:')
    def test_declared_identity_dependencies_and_no_install_actions(self):
        with self.archive('--ctrl-tarfile') as a:
            self.assertEqual({m.name.removeprefix('./') for m in a if not m.isdir()},{'control','md5sums'});c=a.extractfile('./control').read().decode();self.assertIn('Package: '+NAME+'\n',c);self.assertIn('Architecture: amd64\n',c);self.assertIn('Version: 0.1.0~pilot1-2\n',c)
            for dep in ['python3 (>= 3.11)','python3-cryptography','bubblewrap (>= 0.9.0)','util-linux']: self.assertIn(dep,c)
    def test_payload_exactly_matches_sources_and_published_checksums(self):
        with self.archive('--fsys-tarfile') as a:
            files={};seen=set()
            for m in a:
                n=m.name.removeprefix('./');self.assertNotIn(n,seen);seen.add(n);self.assertEqual((m.uid,m.gid),(0,0));self.assertTrue(m.isdir() or m.isreg());self.assertFalse(m.mode&0o022)
                if m.isreg():files[n]=a.extractfile(m).read();self.assertEqual(m.mode&0o7777,0o644)
                elif n!='.':self.assertTrue(n in ('usr','usr/lib','usr/share','usr/share/doc') or n.startswith(('usr/lib/weyai-de','usr/share/doc/'+NAME)))
            self.assertEqual(set(files),set(self.manifest)|{DOC+'payload.sha256'});lines=files.pop(DOC+'payload.sha256').decode().splitlines();self.assertEqual(lines,[sha(v)+'  '+n for n,v in sorted(files.items())]);
            for n,data in files.items():self.assertEqual(sha(data),sha((ROOT/self.manifest[n]).read_bytes()))
            for n in ['tenant-service/tenant_group_launch.py','tenant-service/membership_channel.py','tenant-console/manage.py','tenant-console/group_control.py','tenant-console/index.html','tenant-console/app.js','tenant-console/app.css']:self.assertIn('usr/lib/weyai-de/'+n,files)
            ledger.dump(self.dest/'artifact.json',dict(filename=DEB,sha256=sha(self.deb.read_bytes()),size=self.deb.stat().st_size,source_files=len(files),payload={n:sha(v) for n,v in sorted(files.items())},control_files=['control','md5sums']))
    def test_republish_refused_preserving_first_archive(self):
        self.assertEqual(self.result.returncode,0);self.assertTrue(self.deb.is_file());self.assertEqual(sha(self.deb.read_bytes()),json.loads(self.result.stdout)['pin'])

if __name__=='__main__':unittest.main()
