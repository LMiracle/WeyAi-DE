"""One private Docker runtime fixture; never opens a production or host endpoint."""
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
IM=ROOT/'de-im'
NATIVE=IM/'retirement-fence/native'
CACHE=IM/'.t02-cache/runtime'
IMAGE='sha256:e06b554e40ed2bc91abea636478ab760911b5d1d8ad10d9335019a4bedd3510e'
LABEL='qa.weyai.de.retirement-native'
D=['docker','--context','desktop-linux']
PIN='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'


def hashes(files):
    return {p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def run(report,*,loss_only=False):
    nonce=secrets.token_hex(10)
    name='weyde-native-'+nonce
    runtime=Path(tempfile.mkdtemp(prefix=name+'-',dir=Path.home()/'AppData/Local/hermes/cache/scratch'))
    source=[IM/'upstream.lock.json',IM/'retirement-fence/guard.sql',IM/'migrations/employee-targeted-pair.sql',IM/'patches/employee-targeted-pair.patch',
            CACHE/'server/src/api/router.ts',CACHE/'server/src/agents/computer/registry.ts',CACHE/'server/src/realtime-outbox.ts']
    specs=source+[NATIVE/x for x in ('compose.py','native-retirement.ts','isolation.sql')]+[HERE/x for x in ('run.py','container.sh','host.ts','scenario.ts')]
    # Claim by source and immutable image, not by a new output filename or random tenant.
    input_hashes=hashes(specs+[CACHE/'server/src/db/migrations/0008-agent-provider-profile.ts',CACHE/'server/src/agents/runtime/authorization.ts'])
    signature=hashlib.sha256(json.dumps(['loss-only' if loss_only else 'native-rotation',IMAGE,PIN,input_hashes],sort_keys=True).encode()).hexdigest()
    claims=HERE/'rotation-review'/'claims';claims.mkdir(parents=True,exist_ok=True)
    try:
        with (claims/(signature+'.json')).open('x',encoding='utf8') as h:
            json.dump(dict(at=datetime.now(timezone.utc).isoformat(),purpose='fresh native assignment rotation and persisted quoted DM',report=report.name,inputs=input_hashes,container_label=nonce),h,indent=2);h.flush();os.fsync(h.fileno())
    except FileExistsError:
        shutil.rmtree(runtime);print('NO_REPLAY '+signature);return 3
    log=dict(purpose='Cumora two native DELETE routes with PostgreSQL fence and private attempt channel; no deployment or stop proof',pin=PIN,
        image=IMAGE,inputs_before=input_hashes,mode='loss-only-no-native-retire' if loss_only else 'native-rotation',claim=signature,commands=[],observations=[],cleanup={})
    active=None
    trusted=False
    def cmd(args,**kw):
        timeout=kw.pop('timeout',20)
        try:
            p=subprocess.run(args,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,**kw)
            log['commands'].append(dict(argv=list(map(str,args)),exit=p.returncode))
            return p
        except subprocess.TimeoutExpired:
            log['commands'].append(dict(argv=list(map(str,args)),exit='timeout',timeout_seconds=timeout));raise
    def require(test, why):
        if not test: raise RuntimeError(why)
    def docker(*args,**kw):
        p=cmd(D+list(args),**kw);require(p.returncode==0,'docker_'+args[0]);return p.stdout.strip()
    def owned(i):
        return json.loads(docker('container','inspect','--format','[{{json .Id}},{{json .Name}},{{json .Image}},{{json .HostConfig.NetworkMode}},{{json (index .Config.Labels "'+LABEL+'")}}]',i))==[i,'/'+name,IMAGE,'none',nonce]
    def resources():
        return docker('container','ls','-aq','--no-trunc','--filter='+'label='+LABEL+'='+nonce).split()
    error=None
    try:
        dev=cmd(['git','--git-dir='+str(IM/'.t02-cache/upstream/.git'),'rev-parse','v0.18.10^{commit}'])
        require(dev.returncode==0 and dev.stdout.strip()==PIN,'source_pin')
        dst=runtime/'generated'; dst.mkdir()
        p=cmd([sys.executable,'-IB',str(NATIVE/'compose.py'),str(CACHE/'server/src'),str(dst/'server/src')]);require(p.returncode==0,'retirement_overlay')
        log['overlay']=p.stdout.splitlines()
        pair=IM/'patches/employee-targeted-pair.patch'
        p=cmd(['git','apply','--check','--whitespace=error',str(pair)],cwd=dst);require(p.returncode==0,'pair_overlay_check')
        p=cmd(['git','apply','--whitespace=error',str(pair)],cwd=dst);require(p.returncode==0,'pair_overlay_apply')
        payload=runtime/'input';payload.mkdir()
        files=[(dst/'server/src/api/router.ts','router.ts'),(dst/'server/src/api/employee-targeted-pair.ts','employee-targeted-pair.ts'),
            (dst/'server/src/agents/computer/registry.ts','registry.ts'),(IM/'migrations/employee-targeted-pair.sql','pair.sql'),
            (IM/'retirement-fence/guard.sql','guard.sql'),(NATIVE/'isolation.sql','isolation.sql'),(NATIVE/'native-retirement.ts','native-retirement.ts')]+[(HERE/n,n) for n in ('container.sh','host.ts','scenario.ts')]
        for p,n in files: shutil.copyfile(p,payload/n)
        log['payload_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(payload.iterdir())}
        require(docker('context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}')=='npipe:////./pipe/dockerDesktopLinuxEngine','not_local')
        require(docker('image','inspect','--format','{{.Id}} {{.Os}} {{.Architecture}}',IMAGE)==IMAGE+' linux amd64','image_pin')
        require(not resources(),'collision');trusted=True
        active=docker('container','create','--name',name,'--label',LABEL+'='+nonce,'--pull=never','--network=none','--read-only','--restart=no','--no-healthcheck',
            *(['--env','DE_QA_FENCE_LOSS_ONLY=1'] if loss_only else []),'--cap-drop=ALL','--cap-add=CHOWN','--cap-add=DAC_OVERRIDE','--cap-add=SETUID','--cap-add=SETGID',
            '--security-opt=no-new-privileges:true','--ulimit=core=0:0','--pids-limit=128','--log-driver=none',
            '--tmpfs','/work:exec,mode=0755,size=768m','--tmpfs','/tmp:mode=1777,size=32m',
            '--mount','type=bind,bind-recursive=disabled,src='+payload.as_posix()+',dst=/input,readonly',
            '--entrypoint=/bin/bash',IMAGE,'/input/container.sh')
        require(re.fullmatch('[a-f0-9]{64}',active) and owned(active),'container_identity')
        p=cmd(D+['container','start','-a',active],timeout=125)
        log['container_stderr_class'] = next((word for word in ('No such file or directory', 'command not found', 'Permission denied', 'Operation not permitted', 'ERR_MODULE_NOT_FOUND', 'SyntaxError', 'TransformError') if word in p.stderr), None)
        log['compilation_diagnostic'] = [line for line in p.stderr.splitlines() if re.fullmatch(r'/work/app/[a-zA-Z0-9_./-]+:\d+:\d+: ERROR: [a-zA-Z0-9_ ."-]+', line)]
        log['compile_terms'] = [t for t in ('Expected','Unexpected','Top-level await','service was stopped','EACCES','ENOENT','ETXTBSY','str:','Cannot assign','Could not resolve','esbuild','scenario.mts','router.ts','syntax') if t in p.stderr]
        for line in p.stdout.splitlines():
            if re.fullmatch(r'@(?:stage|pass|fail|hash) [a-zA-Z0-9_-]{1,85} (?:[a-zA-Z0-9_,.-]{1,85})',line):
                log['observations'].append(line)
        p2=cmd(D+['container','inspect','--format','{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}',active])
        log['container_exit_readback']=p2.stdout.strip() if p2.returncode==0 else None
        require(p.returncode==0 and log['container_exit_readback']=='exited 0 false' and '@stage complete 0' in log['observations'],'native_scene')
    except (Exception,KeyboardInterrupt) as exc:
        error=str(exc) if type(exc) is RuntimeError else type(exc).__name__
    finally:
        if trusted:
            try:
                pending=resources()
                for i in pending:
                    require(owned(i),'cleanup_not_owned');docker('container','rm','--force',i)
                log['cleanup']['container_absent']=not resources()
            except Exception:log['cleanup']['container_absent']=False
        shutil.rmtree(runtime)
        log['cleanup']['scratch_absent']=not runtime.exists()
        log['inputs_after']=hashes(specs+[CACHE/'server/src/db/migrations/0008-agent-provider-profile.ts',CACHE/'server/src/agents/runtime/authorization.ts'])
        log['input_bytes_unchanged']=log['inputs_before']==log['inputs_after']
        if not log['input_bytes_unchanged']:error=error or 'input_drift'
        log['error']=error
        log['exit']=0 if error is None and all(log['cleanup'].values()) else 1
        with report.open('x',encoding='utf-8') as f:
            json.dump(log,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
    print(json.dumps(dict(exit=log['exit'], error=error, checks=sum(x.startswith('@pass ') for x in log['observations']), report=report.name)))
    return log['exit']

if __name__=='__main__':
    loss_only=sys.argv[2:]==['--loss-only']
    if os.name!='nt' or not (len(sys.argv)==2 or loss_only) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,40}\.json',sys.argv[1]):
        sys.exit('Windows Git Bash: python -IB qa/validation/docker-departure-native-route/run.py <new-receipt-name.json>')
    result=HERE/sys.argv[1]
    if result.exists():sys.exit('A receipt with that name already exists; not replaying')
    sys.exit(run(result,loss_only=loss_only))
