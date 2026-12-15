"""Observe actual activation in a private PID 1. Do not install on the development host."""
import hashlib, importlib.util, json, secrets, sys, time
from pathlib import Path
H=Path(__file__).resolve().parent; Q=H.parent; R=Q.parents[1]

def load(n,p):
    s=importlib.util.spec_from_file_location(n,p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

b=load('pkg_run',Q/'host-package/run.py');c=load('im_run',Q/'im-link/run.py');v=load('activation_verify',H/'verify.py')

def host():
    snapshot=b.before();transport=c.host();assert snapshot['ns']==transport['ns'];return snapshot,transport

def run():
    assert sys.platform=='win32' and __debug__ and sys.argv[1:] in ([],['--diagnose']); diag=bool(sys.argv[1:])
    nonce=secrets.token_hex(8);scope='weyai-qa-'+nonce;out=R/'qa/evidence'/('verify13-activation-'+nonce);out.mkdir();print(out.relative_to(R),flush=True)
    files=sorted(set(c.SOURCES+c.FROZEN+tuple((H/f).relative_to(R).as_posix() for f in ('scenario.py','run.py','verify.py','guest_activation.py','diagnose.py'))+('qa/validation/systemd-worker/guest.py','de-client/transport/im-link/weyai-de-im-link.socket','de-client/transport/im-link/weyai-de-im-link.service','de-client/service/weyai-de-worker.service','de-client/distribution/install.py','de-client/distribution/employee_release.py','qa/validation/host-package/run.py','qa/validation/im-link/run.py')))
    inputs=c.inventory(files);before=host();assert not before[0]['unit'] and before[0]['package'] and before[0]['worker'] and before[0]['observer'];snap_before=before[0]['ns'];rows=[];r=dict(status='FAIL',exit=None,inputs=inputs,scope=scope)
    command=['/usr/bin/systemd-run','--scope','--quiet','--collect','--unit='+scope,'--property=Delegate=yes','--property=TasksMax=384','--property=MemoryMax=3G',*c.CLEAN,'/usr/bin/timeout','-k','5','260','/usr/bin/unshare','--mount','--propagation','private','--uts','--net','--pid','--fork','--kill-child','--mount-proc','/usr/bin/python3','-IB','qa/validation/im-link-systemd/scenario.py',scope,*snap_before]
    if diag:
        command.insert(command.index('LANG=C.UTF-8')+1,'ACTIVATION_DIAG_ONLY=1');r['mode']='diagnostic_only'
    try:
        p=b.wsl(*command,timeout=290);r['exit']=p.returncode;r['command']=command
        for line in p.stdout.splitlines():
            if line.startswith(b'{'):
                o=json.loads(line);assert set(o)=={'stage','data'};rows.append(o)
        r['bootstrap']=[l[:220] for l in p.stderr.decode(errors='replace').splitlines() if l.startswith(('unshare:','Failed to start transient','timeout:','nsenter:','chroot:','systemd-run:'))];print('stages:',[x['stage'] for x in rows]);print('diagnostics:',[x['data'] for x in rows if x['stage'] in ('diagnostic','failure')],r['bootstrap'])
    finally:
        until=time.monotonic()+10
        while True:
            p=b.wsl('/usr/bin/systemctl','show','--property=LoadState','--value',scope+'.scope');r['scope_collected']=p.stdout.strip()==b'not-found'
            if r['scope_collected'] or time.monotonic()>until:break
            time.sleep(.25)
        r['host_unchanged']=before==host();r['inputs_unchanged']=inputs==c.inventory(files);raw=b''.join((json.dumps(x,sort_keys=True)+'\n').encode() for x in rows);(out/'events.jsonl').write_bytes(raw);r['events_sha256']=hashlib.sha256(raw).hexdigest()
        if not diag and r['exit']==0 and r['inputs_unchanged'] and r['scope_collected'] and r['host_unchanged']:
            try:v.observations(rows);r['status']=v.PASS
            except (ValueError,KeyError) as e:r['observation_error']=str(e)
        (out/'receipt.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf8');print(r['status'],'exit',r['exit'],'scope_collected',r['scope_collected'],'host_unchanged',r['host_unchanged'],r.get('observation_error',''))
    if r['status']!=v.PASS:return 2
    print(v.verify(out));return 0

if __name__=='__main__':sys.exit(run())
