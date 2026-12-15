import hashlib,json,os,subprocess as sp,sys,tarfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'qa/verification'));import ledger
K='tenant.attachment-web-build.v1'
class Build(unittest.TestCase):
    def test_pinned_offline_vite_build_produces_candidate_assets(self):
        fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[K]);d=ledger.RUNS/K/fp;self.assertTrue((d/'start.json').exists() and not (d/'result.json').exists());script=(ROOT/'qa/validation/a02-web/namespace.sh').read_text();a='qa/validation/a02-web/scenario.py "$1"';self.assertEqual(script.count(a),1);script=script.replace(a,'qa/validation/tenant-attachment-web/build.py');env=['/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/sbin:/bin','LANG=C.UTF-8','HOME=/tmp'];cmd=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec',*env,'systemd-run','--quiet','--scope','--unit=weyai-web-build-'+fp[:16]+'.scope','--property=MemorySwapMax=0','--property=RuntimeMaxSec=310s','unshare','--mount','--uts','--pid','--fork','--kill-child','--ipc','--net','--mount-proc','--','/bin/bash','-s','--','accept'];arc=d/'candidate.tar.gz'
        with arc.open('xb') as out:r=sp.run(cmd,input=script.encode(),stdout=out,stderr=sp.PIPE,timeout=335)
        if r.returncode:ledger.dump(d/'failure.json',{'exit':r.returncode,'type':r.stderr.decode(errors='replace').splitlines()[-1][:180] if r.stderr else 'NO_STDERR'});self.fail('BUILD_NOT_ACCEPTED')
        with tarfile.open(arc) as t:
            files={m.name:hashlib.sha256(t.extractfile(m).read()).hexdigest() for m in t if m.isfile()};self.assertIn('dist/index.html',files);self.assertTrue(any(k.startswith('dist/assets/') and k.endswith('.js') for k in files))
        ledger.dump(d/'artifact.json',{'archive':arc.name,'sha256':ledger.digest(arc),'files':files,'source_patch':ledger.digest(ROOT/'de-im/patches/member-local-attachment-web.patch'),'build_exit':0})
if __name__=='__main__':unittest.main()
