"""Bounded offline compatibility check. No input path, migration, restore or service start."""
from hashlib import sha256
from pathlib import Path
import json
import os
import stat
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import rollback_preflight as pre

LIMIT_ROWS=64
BASE={'format':'de-migration-readback/1','restore_allowed':False,'activation_allowed':False}

def denied(code):
    return dict(BASE,status='not_admitted',compatible=False,error=code)

def assess(pins,before,current,reader,probe):
    try:
        summary=pre.compare(pins,before,current,reader)
    except pre.Refused as exc:
        return denied(exc.code)
    if not summary['current_rows'] or summary['current_rows']>LIMIT_ROWS:
        return denied('READBACK_LIMIT')  # do not infer an exercised reader from zero calls
    expected=dict(format='de-lookup-pair/1',before_sha256=summary['before_sha256'],current_sha256=summary['current_sha256'],reader_sha256=summary['reader_sha256'],before_matched=summary['snapshot_rows'],current_matched=summary['current_rows'],before_absent=summary['current_only'])
    try:
        reply=probe(before,current,reader)
        if not isinstance(reply,dict) or reply.keys()!=expected.keys() or any(type(reply[k]) is not type(v) or reply[k]!=v for k,v in expected.items()):
            return denied('READER_UNCONFIRMED')
    except Exception:
        return denied('READER_UNCONFIRMED')
    return dict(BASE,status='v1_readable',compatible=True,**{k:v for k,v in expected.items() if k!='format'})

def read_inputs():
    path=Path('/copies');pre.need(path.resolve(strict=True)==path and os.statvfs(path).f_flag&os.ST_RDONLY,'READ_ONLY_REQUIRED');pre.need(set(os.listdir(path))==set(pre.NAMES),'INPUT_SET')
    result=[]
    for name in pre.NAMES:
        bound=65536 if name.endswith('.mjs') else pre.LIMIT
        with os.fdopen(os.open(path/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
            s=os.fstat(f.fileno());pre.need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<=bound,'COPY_FILE');b=f.read(bound+1);pre.need(len(b)==s.st_size,'COPY_FILE');result.append(b)
    return result

def lookup(before,current,reader):
    # /copies and /svc are separately frozen, read-only private mounts. Child returns
    # digests it measured on the exact inputs it used; never accept a row count alone.
    r=subprocess.run(['/node','/svc/legacy_lookup_probe.mjs'],input=b'',capture_output=True,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':'/tmp'},timeout=20,check=True)
    pre.need(len(r.stdout)<=2048,'READER_RESPONSE');return json.loads(r.stdout,object_pairs_hook=pre.unique)

def main():
    pre.need(sys.platform=='linux' and os.geteuid()==os.getuid()!=0 and len(sys.argv)==1,'PRIVATE_READER')
    for path in ('/svc','/node'):pre.need(os.statvfs(path).f_flag&os.ST_RDONLY,'READ_ONLY_REQUIRED')
    data=sys.stdin.buffer.read(4097);pre.need(0<len(data)<=4096,'MANIFEST');pins=json.loads(data.decode('utf-8'),object_pairs_hook=pre.unique);pre.pins(pins);return assess(pins,*read_inputs(),lookup)
if __name__=='__main__':
    try:result=main()
    except pre.Refused as exc:result=denied(exc.code)
    except (ValueError,TypeError,OSError,RecursionError):result=denied('INPUT_UNAVAILABLE')
    print(json.dumps(result,sort_keys=True));sys.exit(0 if result['compatible'] else 2)
