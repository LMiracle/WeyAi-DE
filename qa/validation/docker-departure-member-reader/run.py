"""Reserve/record on Windows, guest runs one private non-root PostgreSQL case with read-only project access."""
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
import json,os,subprocess as sp,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];GUEST=HERE/'scene.py';WSL=['wsl.exe','-d','Ubuntu-22.04','-u','miracle','--exec']; SQL=ROOT/'de-im/retirement-fence/evidence/history_rows.sql'
FILES=[Path(__file__),GUEST,SQL,ROOT/'de-im/retirement-fence/evidence/history_reader.sql.in',ROOT/'qa/validation/docker-departure-cleanup/test_cleanup.py',*[ROOT/'de-server/tenant'/(s+'.py') for s in ('docker_history_member','docker_history_pg','docker_departure_history_projection','docker_departure_baseline','docker_departure_cleanup','docker_departure_stop','docker_departure_inspection','docker_runtime_docker','store')]]
def pins():return {p.relative_to(ROOT).as_posix():sha256(p.read_bytes()).hexdigest() for p in FILES}
def seal(path,ob):
    with path.open('x',encoding='utf8') as f:json.dump(ob,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def run():
    assert os.name=='nt';scope='Independent member HTTP Unix socket + PG16 in one synthetic host request. Pinned credentials and endpoint. No real Cumora, Docker or employee operation.'
    info=sp.check_output(WSL+['/bin/sh','-c','id -u; "$(pg_config --bindir)/postgres" --version; /usr/bin/python3 --version'],text=True,timeout=15).splitlines();assert info[0]=='1000' and ' 16.' in info[1];inputs=pins();fp=sha256(json.dumps([inputs,info,scope],sort_keys=True).encode()).hexdigest();dest=HERE/'runs'/fp
    try:dest.mkdir(parents=True,exist_ok=False)
    except FileExistsError:print('NO_REPLAY',fp);return 3
    rel=lambda p:p.relative_to(ROOT).as_posix();start=dest/'start.json';command=WSL+['/usr/bin/python3','-IB','-X','utf8',rel(GUEST),rel(start)];seal(start,dict(claim=fp,version=info[1],inputs=inputs,scope=scope,command=command,at=datetime.now(timezone.utc).isoformat()));code=None;result=None;checks=[];fault=None
    try:
        proc=sp.run(command,cwd=ROOT,capture_output=True,timeout=160);code=proc.returncode
        for line in proc.stdout.decode('utf8').splitlines():
            rec=json.loads(line)
            if 'check' in rec:checks.append(rec['check']);seal(dest/('step-%02d.json'%len(checks)),rec)
            else:result=rec
        assert result and result['checks']==checks and result['exit']==code and result['claim']==fp
    except Exception as exc:
        fault=type(exc).__name__
        if code is not None and not result:
            lines=proc.stderr.decode('utf8','replace').splitlines()
            # The metadata below is diagnostic only: never persist arbitrary SQL or content.
            frames=[line for line in lines if 'scene.py' in line and ', line ' in line]
            if frames:fault+=':guest_line_'+frames[-1].split(', line ')[-1].split(',')[0][:6]
    stable=inputs==pins();ok=code==0 and not fault and result and result['owned_pg_stopped'] and result['owned_tmpfs_absent'] and stable and len(checks)==len(set(checks))==4
    report=dict(at=datetime.now(timezone.utc).isoformat(),guest_exit=code,exit=0 if ok else 1,fault=fault,inputs_unchanged=stable,guest=result,claim=fp,checks=checks);seal(dest/'result.json',report);print(json.dumps(report));return report['exit']
if __name__=='__main__':raise SystemExit(run())