"""Package-only diagnostic. No company, employee, messages, model or upgrade actions."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,sys,traceback
HERE=Path(__file__).resolve().parent;sys.path[:0]=[str(HERE),str(HERE.parent/'tenant-runtime')];import scenario as rt,runtime as w
try:
    nonce=sys.argv[2];assert os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope';print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('package_only');pk=json.loads((HERE/'packages.json').read_bytes())['old']
    with TemporaryDirectory(dir='/tmp',prefix='takeover-') as tmp:
        base=Path(tmp)/'packages';base.mkdir();_,facts=w.install(base,pk);rt.emit('observation',dict(package=facts))
    rt.emit('result',dict(status='PASS',employee_starts=0))
except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e)));sys.exit(2)
