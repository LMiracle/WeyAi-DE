"""Run the two-employee review in a new local network namespace. No remote services."""
import hashlib,json,os,secrets,subprocess,sys,time
from pathlib import Path
H=Path(__file__).resolve().parent; R=H.parents[2]

def main(mode):
    if mode!='candidate': raise ValueError('mode')
    tag=secrets.token_hex(8); dest=R/'qa/evidence'/('verify13-group-review-'+tag); mount=H/('ns-'+tag)
    dest.mkdir(); mount.mkdir()
    files=[H/'run.py',H/'isolated.sh',H/'host.ts',R/'de-im/upstream.lock.json',R/'qa/spikes/t03-im-bridge/materialize.py',R/'qa/spikes/t03-im-bridge/http.mjs']
    if mode=='candidate': files.extend([R/'de-im/patches/employee-conditional-send.patch',R/'de-im/migrations/group-clock.sql',R/'de-client/group/conditional-reply.mjs'])
    files.extend([H/'materialize.py',R/'de-client/group/contribution.mjs',*(R/'de-client/tools/weekly-sales'/n for n in ('core.mjs','aggregate.mjs')),*(R/'qa/fixtures/sales-week'/n for n in ('sales.csv','refunds.csv'))])
    def inputs(): return {f.relative_to(R).as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    try:
        original=inputs(); env={k:os.environ[k] for k in ('SystemRoot','WINDIR')}; cmd=[str(Path(env['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','3','200','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/bin/bash','--noprofile','--norc','qa/validation/group-review/isolated.sh',tag,mode]; p=subprocess.run(cmd,cwd=R,env=env,capture_output=True,timeout=225)
        lines=p.stdout.decode('utf8','strict').splitlines(); events=[json.loads(l) for l in lines if l.startswith('{')]; stages=[l for l in lines if not l.startswith('{')]; clean='TEARDOWN_OK' in stages
        success=(mode=='candidate' and p.returncode==0 and clean and len(events)==1 and events[0].get('event')=='verified' and original==inputs())
        report=dict(mode=mode,outcome='PASS_INTEGRATION' if success else 'NOT_PASSED',exit=p.returncode,command='python -I -B -X utf8 qa/validation/group-review/run.py '+mode,inputs=original,events=events,stages=stages,end=time.time());(dest/'receipt.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(dest.name,report['outcome'],p.returncode,stages,[(x.get('event'),x.get('stage'),x.get('line')) for x in events]);return 0 if success else 1
    finally: mount.rmdir()
if __name__=='__main__':sys.exit(main(sys.argv[1] if len(sys.argv)==2 else 'candidate'))
