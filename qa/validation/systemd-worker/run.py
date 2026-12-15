"""Own one ephemeral WSL scope; no package, service, keys or enablement in the host OS."""
import hashlib,importlib.util,json,re,secrets,subprocess as sp,sys,time
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];spec=importlib.util.spec_from_file_location('base',H.parent/'host-package/run.py');base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
def main():
    assert sys.platform=='win32' and __debug__ and len(sys.argv)==1
    id=secrets.token_hex(8);name='weyai-qa-'+id;out=R/'qa/evidence'/('verify13-systemd-'+id);out.mkdir();print(out.relative_to(R),flush=True);host=base.before();assert not host['unit'] and host['package']!=0 and host['worker'] and host['observer'];sources=[*H.glob('*.py'),H.parent/'host-package/isolated.py',H.parent/'resident/scenario.py',H.parent/'resident/im-start.sh'];h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();inv={p.relative_to(R).as_posix():h(p) for p in sources}
    command=['/usr/bin/systemd-run','--scope','--quiet','--collect','--unit='+name,'--property=Delegate=yes','--property=TasksMax=384','--property=MemoryMax=3G','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','/usr/bin/timeout','-k','5','240','unshare','--net','--uts','--mount','--propagation','private','--pid','--fork','--kill-child','--mount-proc','python3','-IB','qa/validation/systemd-worker/isolated_manager.py',name,*host['ns']];events=[];r={'status':'FAIL','source_sha256':inv}
    try:
        result=base.wsl(*command,timeout=260);r['exit']=result.returncode
        for line in result.stdout.splitlines():
            if line.startswith(b'{'):events.append(json.loads(line))
        # Diagnostic allowlist; do not persist environments, requests, credentials or raw service journals.
        tail=[l[:400] for l in result.stderr.decode(errors='replace').splitlines() if l.startswith(('RuntimeError:','AssertionError:','FileNotFoundError:','AttributeError:','PermissionError:','ValueError:','OSError:','Failed to','Unknown option','  File '))];r['diagnostics']=tail[-12:];print('stages',[x['stage'] for x in events]);print('\n'.join(r['diagnostics']))
    finally:
        deadline=time.monotonic()+8;state='';
        while time.monotonic()<deadline:
            state=base.wsl('/usr/bin/systemctl','show','--value','-p','LoadState',name+'.scope').stdout.decode().strip()
            if state=='not-found':break
            time.sleep(.25)
        r['scope_collected']=state=='not-found';r['host_unchanged']=host==base.before();(out/'events.json').write_text(json.dumps(events,indent=2),encoding='utf8');stages=[x['stage'] for x in events]
        if r.get('exit')==0 and r['scope_collected'] and r['host_unchanged'] and all(h(R/n)==v for n,v in inv.items()) and stages==['installed','private_manager','missing_boot_refused','first_ready','signal_seen','automatically_restarted','finished']:r['status']=events[-1]['data']['status']
        (out/'receipt.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],'collected',r['scope_collected'],'host unchanged',r['host_unchanged']);
    return 0 if r['status']=='PASS_PRIVATE_SYSTEMD_RECOVERY' else 2
if __name__=='__main__':sys.exit(main())
