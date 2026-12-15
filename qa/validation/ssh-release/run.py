"""Launch only the fixed local WSL fixture. Save observations, never private credentials."""
import hashlib,json,os,secrets,subprocess,sys
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2]
if __name__=='__main__':
    assert __debug__ and sys.platform=='win32' and len(sys.argv)==1
    out=R/'qa/evidence'/('verify13-ssh-release-'+secrets.token_hex(8));out.mkdir();print(out.relative_to(R),flush=True)
    sources=[*H.glob('*.py'),*H.glob('*.sh'),*(R/'de-server/release').glob('*.py')];inventory={str(p.relative_to(R)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','PATH','USERPROFILE','LOCALAPPDATA','TEMP','TMP','WINDIR','COMSPEC'}}
    res=subprocess.run(['wsl.exe','-d','Ubuntu-22.04','--exec','/usr/bin/timeout','-k','5','240','/usr/bin/unshare','--net','--uts','--pid','--fork','--kill-child','--mount','--mount-proc','/bin/sh','qa/validation/ssh-release/isolated.sh'],cwd=R,env=env,capture_output=True,timeout=260)
    result=dict(status='FAIL',exit=res.returncode,source_sha256=inventory)
    if res.returncode==0:result.update(json.loads(res.stdout));assert result['status']=='PASS_LOOPBACK_SSH_INSTALL'
    (out/'receipt.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8')
    if res.returncode:
        print(res.stderr.decode('utf8',errors='replace')[-2300:]);sys.exit(2)
    print(result['status'],result['version'],result['remote_verbs'])
