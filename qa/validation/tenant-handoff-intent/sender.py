"""Disposable separate DE-Server process. Kill only after its real IM adapter returned a committed reply."""
from pathlib import Path
import json,os,re,signal,sys
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/lifecycle'));import handoff as h
from handoff_im import HandoffIM
if __name__=='__main__':
    f=json.loads(sys.stdin.buffer.read(8192));root=Path(f['registry']);assert root.parent.parent==Path('/tmp') and root.parent.name.startswith('handoff-intent-') and re.fullmatch(r'0::/system.slice/weyai-tenant-runtime-[a-f0-9]{16}\.scope',Path('/proc/self/cgroup').read_text().strip());peer=HandoffIM(f['port'],f['workspace'],f['owner'])
    def submit(env):
        r=peer.submit(env);assert r and r['receipt']['id']==f['id'] and r['receipt']['new_assignment']==r['current']['assignment'];os.kill(os.getpid(),signal.SIGKILL)
    h.dispatch(root,f['org'],f['workspace'],f['id'],submit);sys.exit(2)
