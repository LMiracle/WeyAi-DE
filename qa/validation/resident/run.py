"""Fixed WSL-only runner; never reads provider or test credentials from the workspace."""
import hashlib,json,os,secrets,subprocess as sp,sys
from pathlib import Path
R=Path(__file__).resolve().parents[3];H=Path(__file__).resolve().parent
if __name__=='__main__':
    assert __debug__ and sys.platform=='win32' and len(sys.argv)==1
    out=R/'qa/evidence'/('verify13-resident-'+secrets.token_hex(8));out.mkdir();print(out.relative_to(R),flush=True)
    files=[p for d in (H,H.parent/'ssh-release',R/'de-client/service',R/'de-server/release') for p in d.iterdir() if p.suffix in ('.py','.sh','.service')];snap=lambda:{p.relative_to(R).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files};inv=snap();env={k:os.environ[k] for k in ('SystemRoot','WINDIR')};r={'status':'FAIL','sources':inv}
    cmd=[str(Path(env['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','/usr/bin/timeout','-k','4','320','unshare','--net','--uts','--pid','--fork','--kill-child','--mount','--mount-proc','/bin/sh','qa/validation/ssh-release/isolated.sh','resident']
    try:
        v=sp.run(cmd,cwd=R,env=env,capture_output=True,timeout=340);r['exit']=v.returncode
        if v.returncode:
            lines=v.stderr.decode('utf8',errors='replace').splitlines();r['stages']=[s for s in lines if s.startswith('stage:') or s.startswith('AssertionError:') or s.startswith('TimeoutError:')];print('\n'.join(lines[-9:]));raise SystemExit(2)
        r['result']=json.loads(v.stdout);assert snap()==inv and r['result']['resident']['status']=='PASS_RESIDENT_PRIVATE_SSH_IM';r['status']='PASS_LOCAL_INTEGRATION';print(r['status'],r['result']['resident']['outcomes'])
    finally:(out/'receipt.json').write_text(json.dumps(r,indent=2,ensure_ascii=False),encoding='utf8')
