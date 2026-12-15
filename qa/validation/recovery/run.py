"""Run the A-05 fixture in a loopback-only, unique Linux namespace; no external credentials."""
import datetime as dt,hashlib,json,os,re,secrets,subprocess as sp,sys
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2]
nonce=secrets.token_hex(8); mount=H/('ns-'+nonce); out=R/'qa/evidence'/('verify13-recovery-'+nonce);mount.mkdir();out.mkdir()
files=[*H.glob('*.mjs'),*H.glob('*.py'),H/'isolated.sh',*(R/'de-client/transport').glob('*.mjs'),*(R/'de-client/tools/weekly-sales').glob('*.mjs'),R/'de-im/upstream.lock.json',R/'qa/spikes/t03-im-bridge/host.ts',R/'qa/spikes/t03-im-bridge/http.mjs',R/'qa/spikes/t03-im-bridge/materialize.py',*(R/'qa/fixtures/sales-week').glob('*.csv')]
def hashes():return {f.relative_to(R).as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
before=hashes();env={k:os.environ[k] for k in ['SystemRoot','WINDIR'] if k in os.environ};cmd=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','3','280','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/bin/bash','--noprofile','--norc','qa/validation/recovery/isolated.sh',nonce]
try:
 p=sp.run(cmd,cwd=R,env=env,capture_output=True,timeout=305);events=[];markers=[]
 for line in p.stdout.decode('utf8','replace').splitlines():
  if line.startswith('{'):events.append(json.loads(line))
  elif re.fullmatch(r'@[a-z_]+|cache_blobs=\d+ npm=\d+ deb=\d+',line):markers.append(line)
 ok=not p.returncode and before==hashes() and len(events)==2 and [v['event'] for v in events]==['views','independent-readback'] and events[0]['rows']==events[1]['sqlRows']
 record={'result':'PASS' if ok else 'FAIL','level':'Cumora + PG + restarted employee transport + actual sales core; no DSH/model or release bundle','exit':p.returncode,'end':dt.datetime.now().astimezone().isoformat(),'command':'python -I -B -X utf8 qa/validation/recovery/run.py','inputs':before,'markers':markers,'events':events};(out/'receipt.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(out.relative_to(R),record['result'],p.returncode,markers,[(x.get('event'),x.get('stage'),x.get('line')) for x in events],flush=True);sys.exit(0 if ok else 1)
finally:mount.rmdir()
