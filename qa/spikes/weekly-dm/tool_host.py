"""Map only the two preset data handles and the reader file; no caller-supplied path."""
import json,subprocess
from pathlib import Path
H=Path(__file__).resolve().parent;F=H.parents[1]/'fixtures/sales-week';IMAGE='sha256:6c55ddbef96911f9f36d1330ffe3f7557c019d49434e738cafabd1a3dd6b4bac';PINS={'sales.csv':'727d90f0739e42f8c1702bd48d419ed06720bb276c56a85762fa73f519b3a36d','refunds.csv':'95d4eac6eb4b949e9c8e2739c6d47d7e6f1a9344854f7e2f1c9b9dc5862f7533'}
def read(stage):
 if stage not in ('total','region'):raise ValueError('DENIED_TOOL_ARGUMENT')
 opts=['docker','run','--rm','--pull=never','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','65534:65534','--pids-limit','20','--memory','96m']
 for src,dst in [(H/'reader.py','/worker.py')]+[(F/k,'/tables/'+k) for k in PINS]:
  if src.is_symlink() or not src.is_file() or src.resolve()!=src:raise ValueError('UNSAFE_MOUNT_SOURCE')
  opts+=['--mount','type=bind,src='+src.as_posix()+',dst='+dst+',readonly']
 p=subprocess.run(opts+['--entrypoint','/usr/bin/python3',IMAGE,'-I','-B','/worker.py',stage],capture_output=True,timeout=40); 
 if p.returncode!=0:raise ValueError('TABLE_WORKER_FAILED_'+str(p.returncode))
 r=json.loads(p.stdout);a=r['audit'];
 if a['sha256']!=PINS or not a['readOnly'] or a['uid']!=65534:raise ValueError('INVALID_TOOL_RECEIPT')
 a.update(image=IMAGE,network='none');return r['payload'],a
