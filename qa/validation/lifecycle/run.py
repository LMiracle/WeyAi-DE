"""Run only on local Docker Desktop; no pulls, env files, shared containers or service credentials."""
import datetime as dt
import hashlib
import json
import pathlib
import re
import secrets
import subprocess as s
import sys

ROOT=pathlib.Path(__file__).resolve().parents[3]
IMAGE='sha256:6c55ddbef96911f9f36d1330ffe3f7557c019d49434e738cafabd1a3dd6b4bac'
DC=['docker','--context','desktop-linux']
CASE=ROOT/'qa/validation/lifecycle/cases.py'
ROW=ROOT/'qa/evidence/t05-web-20261208-004831/attempt1/web.sqlite'
PRODUCT=ROOT/'de-server/lifecycle/lifecycle.py'

def hashed(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def cmd(args,timeout=60):return s.run(args,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout)
def require(args):
    r=cmd(args)
    if r.returncode:raise RuntimeError((args[0:4],r.stderr))
    return r.stdout.strip()

def main():
    endpoint=require(DC+['context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}'])
    if endpoint!='npipe:////./pipe/dockerDesktopLinuxEngine':raise SystemExit('local named pipe required')
    tag='verify13-life-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    out=ROOT/'qa/evidence'/tag; out.mkdir(parents=True,exist_ok=False)
    args=DC+['create','--name',tag,'--label','de.scope='+tag,'--pull=never','--network','none','--read-only','--user','65534:65534','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','48','--memory','192m','--cpus','1','--tmpfs','/work:rw,nosuid,nodev,noexec,mode=1777,size=16m','--tmpfs','/tmp:rw,nosuid,nodev,noexec,mode=1777,size=8m','--tmpfs','/var/lib/mysql:rw,nosuid,nodev,noexec,size=1m']
    for p,dest in [(CASE,'/qa.py'),(ROW,'/approved.sqlite')]+([(PRODUCT,'/product/lifecycle.py')] if PRODUCT.is_file() else []):
        args+=['--mount','type=bind,src='+p.as_posix()+',dst='+dest+',readonly']
    args+=['--entrypoint','/usr/bin/python3',IMAGE,'-I','-B','/qa.py']
    cid=require(args)
    if not re.fullmatch('[a-f0-9]{64}',cid):raise RuntimeError('unexpected container ID')
    manifest={'run':tag,'image':IMAGE,'local_endpoint':endpoint,'container':cid,'commands':[args],
              'input_sha256':{str(p.relative_to(ROOT)):hashed(p) for p in (CASE,ROW,PRODUCT,pathlib.Path(__file__).resolve()) if p.is_file()},
              'full_acceptance':{a:'NOT_RUN' for a in ('A-02','A-06','A-07','A-08')}}
    try:
        actual=json.loads(require(DC+['inspect','--format','{{json .HostConfig}}',cid]));cfg=json.loads(require(DC+['inspect','--format','{{json .Config.User}}',cid]));mounts=json.loads(require(DC+['inspect','--format','{{json .Mounts}}',cid]))
        assert cfg=='65534:65534' and actual['NetworkMode']=='none' and actual['ReadonlyRootfs'] and actual['CapDrop']==['ALL'] and 'no-new-privileges' in actual['SecurityOpt']
        assert all(m['Type']=='tmpfs' or (m['Type']=='bind' and not m['RW']) for m in mounts)
        manifest['isolation']={'network':actual['NetworkMode'],'user':cfg,'root_readonly':actual['ReadonlyRootfs'],'cap_drop':actual['CapDrop'],'security_opt':actual['SecurityOpt'],'mounts':[(m['Type'],m['Destination'],m['RW']) for m in mounts],'tmpfs':actual['Tmpfs']}
        start=DC+['start','-a',cid];manifest['commands'].append(start);r=cmd(start,100)
        stdout=r.stdout; stderr=r.stderr
        (out/'stdout.log').write_text(stdout,encoding='utf-8');(out/'stderr.log').write_text(stderr,encoding='utf-8')
        manifest['docker_cli_exit']=r.returncode;manifest['container_exit']=int(require(DC+['inspect','--format','{{.State.ExitCode}}',cid]))
        manifest['cases']=[json.loads(line) for line in stdout.splitlines() if line.startswith('{')]
    finally:
        label=require(DC+['inspect','--format','{{index .Config.Labels "de.scope"}}',cid]);assert label==tag
        require(DC+['rm','-f','-v',cid]);missing=cmd(DC+['container','inspect','--format','{{.Id}}',cid]);manifest['removed']=missing.returncode!=0 and 'No such' in missing.stderr
        (out/'manifest.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(tag, 'rc',manifest['container_exit'],'removed',manifest['removed']);print(stderr[-2400:]);
    return manifest['container_exit'] or r.returncode or int(not manifest['removed'])

if __name__=='__main__':sys.exit(main())
