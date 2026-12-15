"""Negative ingress/readiness only: immutable local image, no seeded IM, no token registration, no DB."""
import hashlib,json,os,re,shutil,subprocess as sp,sys,tempfile
from datetime import datetime,timezone
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];ENTRY=ROOT/'de-im/retirement-fence/member-entry';IMAGE='sha256:e06b554e40ed2bc91abea636478ab760911b5d1d8ad10d9335019a4bedd3510e';ENGINE='9ea36c63-1883-4e6c-88d3-7a3f2bc62daa';KEY='qa.weyai.de.member-entry';parts=[ENTRY/'listener.mjs',ENTRY/'mount-native.mts',HERE/'entry-smoke.mts'];FILES=[Path(__file__),*parts,ROOT/'de-im/upstream.lock.json'];cli=['docker','--context','desktop-linux'];clock=lambda:datetime.now(timezone.utc).isoformat();sha=lambda b:hashlib.sha256(b).hexdigest()
def pins():return {p.relative_to(ROOT).as_posix():sha(p.read_bytes()) for p in FILES}
def seal(path,data):
    with path.open('x',encoding='utf8') as f:json.dump(data,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def need(ok,e):
    if not ok:raise ValueError(e)
def dock(*args):
    r=sp.run([*cli,*args],capture_output=True,timeout=60);need(r.returncode==0,'ENGINE_'+args[0].upper());return r.stdout.decode().strip()
def run():
    inputs=pins();scope='native router load + socket/negative GET only, no live member data, DB, helper, or writes';fp=sha(json.dumps([inputs,scope,IMAGE,ENGINE],sort_keys=True).encode());d=HERE/'runs'/fp
    try:d.mkdir(parents=True,exist_ok=False)
    except FileExistsError:print('NO_REPLAY',fp);return 3
    name='weyde-member-entry-'+fp[:20];seal(d/'start.json',dict(at=clock(),scope=scope,claim=fp,engine=ENGINE,image=IMAGE,inputs=inputs,command='python3 -IB -X utf8 qa/validation/docker-departure-native-member-entry/run.py'))
    cid=None;tmp=None;owned=False;absent=False;oom=None;engine_exit=client_exit=None;error=None;checks=[];stage='preflight';native=None
    listed=lambda:dock('container','ls','-aq','--no-trunc','--filter','label='+KEY+'='+fp).splitlines()
    try:
        need(dock('context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}')=='npipe:////./pipe/dockerDesktopLinuxEngine','CONTEXT');need(dock('info','--format','{{.ID}}')==ENGINE,'ENGINE_ID');need(json.loads(dock('image','inspect','--format','[{{json .Id}},{{json .Os}},{{json .Architecture}},{{json (index .Config "Volumes")}}]',IMAGE))==[IMAGE,'linux','amd64',None],'IMAGE');need(not listed(),'PRIOR_RESOURCE')
        tmp=tempfile.TemporaryDirectory(prefix=name+'-',dir=Path.home()/'AppData/Local/hermes/cache/scratch');td=Path(tmp.name)
        for p in parts:shutil.copyfile(p,td/p.name)
        need(all(sha((td/p.name).read_bytes())==inputs[p.relative_to(ROOT).as_posix()] for p in parts),'STAGE_DRIFT');stage='create'
        # This minimal image has Node but no cp(1). Only copy into the private tmpfs.
        copy_js="const f=require('node:fs');const p=require('node:path');f.cpSync('/app','/work/app',{recursive:true});for(const n of ['listener.mjs','mount-native.mts','entry-smoke.mts'])f.copyFileSync('/input/'+n,'/work/app/'+n);for(const x of f.readdirSync('/work/app/node_modules',{recursive:true}))if(p.basename(x)==='esbuild'&&f.statSync('/work/app/node_modules/'+x).isFile())f.chmodSync('/work/app/node_modules/'+x,0o700)"
        import shlex
        shell='set -eu; cd /work; /usr/bin/node -e '+shlex.quote(copy_js)+'; cd /work/app; exec /usr/bin/env -i PATH=/usr/bin:/bin HOME=/work TMPDIR=/tmp LANG=C.UTF-8 NODE_ENV=test TSX_DISABLE_CACHE=1 DOTENV_CONFIG_PATH=/dev/null OPENAI_API_KEY=OFFLINE_NO_MODEL OPENAI_BASE_URL=http://127.0.0.1:9/v1 CUMORA_RUNTIME_CLIENT=http DATABASE_URL=postgresql://unused@127.0.0.1:1/no_database REDIS_URL=redis://127.0.0.1:1 node --import tsx /work/app/entry-smoke.mts'
        cid=dock('container','create','--label',KEY+'='+fp,'--name',name,'--pull=never','--network=none','--read-only','--restart=no','--pids-limit=64','--no-healthcheck','--log-driver=none','--cap-drop=ALL','--security-opt=no-new-privileges:true','--ulimit=core=0:0','--user=11003:11003','--tmpfs','/work:exec,size=768m,mode=0700,uid=11003,gid=11003','--tmpfs','/tmp:mode=1777,size=32m','--mount','type=bind,source='+td.as_posix()+',target=/input,readonly,bind-recursive=disabled','--entrypoint=/bin/bash',IMAGE,'-c',shell);need(re.fullmatch('[a-f0-9]{64}',cid)and listed()==[cid],'CID')
        fmt='[{{json .Id}},{{json .Name}},{{json .Image}},{{json (index .Config.Labels "'+KEY+'")}},{{json .Config.User}},{{json .HostConfig.NetworkMode}},{{json .HostConfig.ReadonlyRootfs}},{{json .HostConfig.Privileged}},{{json .HostConfig.CapDrop}},{{json .HostConfig.CapAdd}},{{json .HostConfig.PortBindings}},{{json .HostConfig.SecurityOpt}}]';x=json.loads(dock('container','inspect','--format',fmt,cid));need(x[:9]==[cid,'/'+name,IMAGE,fp,'11003:11003','none',True,False,['ALL']] and not x[9] and not x[10] and x[11]==['no-new-privileges:true'],'SANDBOX');owned=True;stage='start_negative_scene';r=sp.run(cli+['container','start','-a',cid],capture_output=True,timeout=75);client_exit=r.returncode
        for line in r.stdout.splitlines():
            if not line.startswith(b'{'):continue
            v=json.loads(line)
            if 'failed' in v:native={k:v[k] for k in ('failed','reason') if type(v.get(k)) is str and re.fullmatch('[A-Za-z0-9_]{1,64}',v[k])}
            if 'checks'in v:checks=v['checks']
        # Fixed categories only; do not retain raw native outputs/paths or session tokens.
        if r.stderr and not checks:
            s=r.stderr.decode(errors='replace');native=native or {'diagnostic':'permission_denied' if 'ermission denied' in s else 'module_not_found' if 'ERR_MODULE_NOT_FOUND' in s else 'native_stderr'}
        status,engine_exit,oom=json.loads(dock('container','inspect','--format','[{{json .State.Status}},{{json .State.ExitCode}},{{json .State.OOMKilled}}]',cid));need((status,client_exit,engine_exit,oom)==('exited',0,0,False) and checks==['reviewed_router_auth_and_pool_hashes_matched_native_router_loaded','dedicated_unix_socket_owner_and_private_mode','four_excluded_GETs_rejected_before_native_handler','socket_removed_on_close'],'SCENE')
    except Exception as exc:error=str(exc) if type(exc) is ValueError and re.fullmatch('[A-Z0-9_]+',str(exc)) else type(exc).__name__
    finally:
        if cid and re.fullmatch('[a-f0-9]{64}',cid):
            try:
                x=json.loads(dock('container','inspect','--format','[{{json .Id}},{{json .Name}},{{json .Image}},{{json (index .Config.Labels "'+KEY+'")}},{{json .State.Running}}]',cid));need(x[:4]==[cid,'/'+name,IMAGE,fp] and listed()==[cid],'OWNERSHIP');need(dock('container','rm',*(['--force'] if x[4] else []),'--',cid)==cid,'TEARDOWN');absent=not listed()
            except Exception:error=error or 'TEARDOWN'
        if tmp:tmp.cleanup()
        scratch_absent=tmp is None or not Path(tmp.name).exists();stable=inputs==pins();ok=error is None and owned and absent and scratch_absent and stable;report=dict(claim=fp,checks=checks,client_exit=client_exit,engine_exit=engine_exit,oom=oom,first_blocker=None if ok else stage,failure=error,native_diagnostic=native,container_absent=absent,scratch_absent=scratch_absent,inputs_unchanged=stable,exit=0 if ok else 1,positive_member_history_verified=False,at=clock());seal(d/'result.json',report);print(json.dumps(report))
    return report['exit']
if __name__=='__main__':raise SystemExit(run())
