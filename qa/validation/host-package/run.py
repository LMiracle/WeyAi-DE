"""Verify a real dpkg install in a disposable Linux root. Never install on the WSL distribution."""
import hashlib,json,os,re,secrets,subprocess as sp,sys
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];D='Ubuntu-22.04';UNIT='weyai-de-worker.service'

def wsl(*args,timeout=30):
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','PATH','USERPROFILE','LOCALAPPDATA','WINDIR','COMSPEC'}}
    return sp.run(['wsl.exe','-d',D,'--exec',*args],cwd=R,env=env,capture_output=True,timeout=timeout)

def before():
    res=wsl('/usr/bin/python3','-IB','-c',"import os,json,subprocess as s;from pathlib import Path as P;print(json.dumps(dict(ns=[os.readlink('/proc/self/ns/'+n) for n in ('mnt','uts','net','pid')],hostname=os.uname().nodename,worker=s.run(['getent','passwd','weyai-de-worker'],stdout=-3).returncode,observer=s.run(['getent','group','weyai-de-observe'],stdout=-3).returncode,unit=P('/usr/lib/systemd/system/weyai-de-worker.service').exists(),package=s.run(['dpkg-query','-W','weyai-de-worker-host'],capture_output=True).returncode)))")
    res.check_returncode();return json.loads(res.stdout)

if __name__=='__main__':
    assert sys.platform=='win32' and __debug__ and len(sys.argv)==1
    out=R/'qa/evidence'/('verify13-hostpkg-'+secrets.token_hex(8));out.mkdir();print(out.relative_to(R),flush=True)
    env0=before();assert not env0['unit'] and env0['package']!=0 and env0['worker'] and env0['observer']
    sources=[*H.glob('*.py'),*(R/'de-client/service/packaging').glob('*'),R/'de-client/service/resident.py',R/'de-client/service'/UNIT]
    inventory={p.relative_to(R).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sources if p.is_file()}
    res=wsl('/usr/bin/timeout','-k','5','220','/usr/bin/unshare','--mount','--propagation','private','--uts','--net','--pid','--fork','--kill-child','--mount-proc','/usr/bin/python3','-IB','qa/validation/host-package/isolated.py',out.name,*env0['ns'],timeout=240)
    env1=before();unchanged=env0==env1
    (out/'test.log').write_bytes(res.stderr);(out/'events.jsonl').write_bytes(res.stdout)
    report=dict(status='FAIL',exit=res.returncode,host_unchanged=unchanged,source_sha256=inventory)
    if res.returncode==0 and unchanged:
        rows=list(map(json.loads,res.stdout.splitlines()));assert rows[-1]['stage']=='complete';report.update(rows[-1]['data']);assert report['status']=='PASS_ISOLATED_DPKG_INSTALL'
        archive=out/report['archive'];assert hashlib.sha256(archive.read_bytes()).hexdigest()==report['sha256']
    (out/'receipt.json').write_text(json.dumps(report,indent=2),encoding='utf8');print(report['status'],res.returncode,'unchanged',unchanged)
    if report['status']=='FAIL':print(res.stderr.decode(errors='replace')[-2400:]);sys.exit(2)
    print(report['archive'],report['sha256'])
