"""QA-only launcher; interrupt only the isolated worker process at the declared lifecycle boundary."""
from pathlib import Path
import json,os,re,runpy,signal,sys
here=Path(__file__).resolve().parent;root=here.parents[2];assert os.getuid()==61122 and re.fullmatch(r'0::/system.slice/weyai-tenant-runtime-[a-f0-9]{16}\.scope',Path('/proc/self/cgroup').read_text().strip());where=sys.argv.pop(1);fd=int(sys.argv.pop(1));assert where in ('prepare','dispatch');sys.path.insert(0,str(root/'de-server/lifecycle'));import handoff

def stop(*args):
    # No changes to product DB or HTTP transport by the hook. Identify original operation only.
    id=args[2]['id'] if where=='prepare' else args[3];os.write(fd,(json.dumps(dict(at=where,id=id))+'\n').encode());os.kill(os.getpid(),signal.SIGKILL);raise AssertionError('kill failed')
setattr(handoff,where,stop);sys.argv[0]=str(root/'de-server/tenant/manage.py');runpy.run_path(sys.argv[0],run_name='__main__')
