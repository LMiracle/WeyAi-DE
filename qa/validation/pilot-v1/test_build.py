from pathlib import Path
import sys,json,zipfile,unittest,hashlib
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'de-client/pilot'),str(ROOT/'qa/verification')]
import ledger,build
class Artifact(unittest.TestCase):
    def test_pinned_employee_and_receiver(self):
        key='pilot.build.v1'
        fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[key]);dest=ledger.RUNS/key/fp
        self.assertTrue((dest/'start.json').is_file() and not (dest/'result.json').exists())
        file,digest,data=build.build()
        self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(),digest)
        with zipfile.ZipFile(file) as z:
            self.assertEqual(len(z.namelist()),len(data))
            for name,raw in data.items():
                self.assertEqual(z.read(name),raw)
                if name.endswith('.py'):compile(raw,name,'exec')
        for name in ('tenant_retire.py','tenant_activation.py','tenant_im_departure.py','tenant_profile_receiver.py'):
            src=ROOT/'de-client'/('distribution' if 'receiver' in name else 'service')/name
            original=data[name]
            if name=='tenant_activation.py':
                original=original.replace(b'    import pilot_broker\n    pilot_broker.managed(Broker)(directory,binding,',b'    Broker(directory,binding,')
            self.assertEqual(src.read_bytes(),original)
        self.assertEqual(data['tenant_worker.py'],(ROOT/'de-client/pilot/worker.py').read_bytes())
        self.assertIn(b'pilot_policy.py',data['tenant_launch.py'])
        # bwrap defaults to root:0755; the isolated, dropped-uid DSH home must be writable.
        self.assertIn(b"'--perms','1777','--tmpfs','/tmp'",data['tenant_launch.py'])
        self.assertTrue(hasattr(build,'versions'),'Two independently pinned service packages required')
        other,sha,new=build.build('1.0.1')
        self.assertNotEqual(digest,sha)
        self.assertEqual(set(data),set(new))
        self.assertEqual([k for k in data if data[k]!=new[k]],['tenant_worker.py'])
        self.assertEqual(hashlib.sha256(other.read_bytes()).hexdigest(),sha)
        for pkg,version in ((data,'1.0.0'),(new,'1.0.1')):
            self.assertIn(("SERVICE_VERSION='"+version+"'").encode(),pkg['tenant_worker.py'])
            self.assertIn(b'pilot_broker',pkg['tenant_activation.py'])
            self.assertIn(b'pilot-programs',pkg['tenant_launch.py'])
            for n,raw in pkg.items():
                if n.endswith('.py'):compile(raw,n,'exec')
        self.assertIn(b'ranked(call)',new['tenant_worker.py'])
        self.assertNotIn(b'ranked(call)',data['tenant_worker.py'])
        with self.assertRaises(ValueError):build.build('unknown')
        def artifact(p,h,files):return dict(path=p.relative_to(ROOT).as_posix(),sha256=h,worker=hashlib.sha256(files['tenant_worker.py']).hexdigest())
        ledger.dump(dest/'package.json',dict(base=artifact(file,digest,data),candidate=artifact(other,sha,new),files=sorted(data)))
if __name__=='__main__':unittest.main()
