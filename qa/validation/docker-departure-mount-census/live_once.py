"""Isolated engine observation: no worker boot, IM, data read, host tree mount or product remove.
Five new empty labelled volumes, inert unstarted containers. Only the exact test pair volume's
validated backing path may be bound read-only. Cleanup is fixture-only, never forced.
"""
from datetime import datetime,timezone
from pathlib import Path
import json,re,secrets,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(ROOT/'de-server/tenant'),str(ROOT/'qa/verification')]
from docker_runtime_docker import Desktop,HEX
from docker_target import DockerTarget
from docker_departure_inspection import check_mount_census,listed,ROLES,DOCKER_ROOT
from store import Problem,canon,digest
from ledger import dump
CAND=ROOT/'deploy/docker-employee/pair-candidate.json'; LABEL='qa.weyai.de.mount-census'; MODE='new empty isolated named volumes; inert created containers; product observer only'
def must(x,why):
    if not x:raise ValueError(why)
def utc():return datetime.now(timezone.utc).isoformat()
def run():
    files=[Path(__file__),CAND]+[ROOT/'de-server/tenant'/s for s in ('docker_departure_inspection.py','docker_target.py','docker_runtime_docker.py','store.py')]+[ROOT/'qa/verification/ledger.py']; inputs={p.relative_to(ROOT).as_posix():digest(p.read_bytes()) for p in files};c=json.loads(CAND.read_bytes());image=c['image_id'];engine=c['engine_id'];fp=digest(canon(dict(scope=MODE,inputs=inputs,image=image,engine=engine)).encode()); folder=HERE/'runs'/fp;folder.parent.mkdir(exist_ok=True)
    try:folder.mkdir()
    except FileExistsError:print(json.dumps(dict(action='NO_REPLAY',fingerprint=fp)));return 3
    nonce=secrets.token_hex(12);prefix='weyde-qa-mount-'+nonce;names={r:prefix+'-'+r for r in sorted(ROLES)};dest={r:{'destination':p} for r,p,_ in DockerTarget._worker_specs()};stage='prerequisite';events=[];vols={};containers={};d=None;admitted=False;failure=None;errs=[]
    dump(folder/'start.json',dict(time=utc(),command='python3 -IB -X utf8 qa/validation/docker-departure-mount-census/live_once.py',reason='Real engine disposition of a created container using a direct RO bind into a new empty data volume; named-filter contrast.',scope=MODE,inputs=inputs,engine=engine,image=image,fingerprint=fp,nonce=nonce));
    def note(k,**v):
        e=dict(check=k,time=utc(),**v);dump(folder/('step-%02d.json'%len(events)),e);events.append(e)
    def ownedv():return set(d.exec('volume','ls','-q','--filter','label='+LABEL+'='+nonce).decode('ascii').split())
    def ownedc():return listed(d,'--filter','label='+LABEL+'='+nonce)
    def vfacts(name):return json.loads(d.exec('volume','inspect','--format','[{{json .Name}},{{json .Driver}},{{json .Scope}},{{json .Mountpoint}},{{json (index .Labels "'+LABEL+'")}},{{if .Options}}true{{else}}false{{end}}]',name))
    def cfacts(cid):return json.loads(d.exec('container','inspect','--format','[{{json .Id}},{{json .Name}},{{json .State.Status}},{{json .Image}},{{json (index .Config.Labels "'+LABEL+'")}},{{json .HostConfig.NetworkMode}},{{json .HostConfig.ReadonlyRootfs}}]',cid))
    def create(role,mounts):
        x=d.exec('container','create','--name',prefix+'-'+role,'--label',LABEL+'='+nonce,'--pull=never','--read-only','--network=none','--cap-drop=ALL','--security-opt=no-new-privileges:true','--restart=no','--log-driver=none','--no-healthcheck','--user=65534:65534',*mounts,'--entrypoint=/usr/bin/true',image).strip().decode('ascii');must(HEX(x),'CREATE_ID');must(cfacts(x)==[x,'/'+prefix+'-'+role,'created',image,nonce,'none',True],'OWNED_CREATE');containers[role]=x;return x
    try:
        d=Desktop(engine); image_fact=json.loads(d.exec('image','inspect','--format','[{{json .Id}},{{json .Os}},{{json .Architecture}},{{json (index .Config "Volumes")}}]',image));must(image_fact[:3]==[image,'linux','amd64'] and not image_fact[3],'IMAGE');must(not ownedv() and not ownedc(),'COLLISION');admitted=True
        root=d.exec('info','--format','{{.DockerRootDir}}');must(DOCKER_ROOT(root),'ROOT');root=root.decode().strip();existing=set(d.exec('volume','ls','-q').decode().split());must(existing.isdisjoint(names.values()),'NAME_COLLISION')
        stage='fresh_volumes'
        for role,name in names.items():
            ack=d.exec('volume','create','--driver','local','--label',LABEL+'='+nonce,name).strip().decode();got=vfacts(name);must(ack==name and got==[name,'local','local',root+'/volumes/'+name+'/_data',nonce,False],'VOLUME');vols[role]=dict(name=name,source=got[3])
        mountargs=[a for role in dest for a in ('--mount','type=volume,source='+names[role]+',target='+dest[role]['destination']+',readonly,volume-nocopy')];stage='baseline';worker=create('worker',mountargs)
        try:check_mount_census(d,worker,vols,dest)
        except Problem as exc:
            must(exc.code=='DOCKER_VOLUME_CENSUS','BASELINE_CONFLICT');note('baseline_cannot_certify_all_shared_host_sources',code=exc.code)
        else:note('baseline_visible_mounts_match',observed_roles=sorted(dest))
        stage='bind';alias=create('alias',['--mount','type=bind,source='+vols['pair']['source']+',target=/empty-alias,readonly,bind-recursive=disabled']);expected=[['bind',vols['pair']['source'],'/empty-alias',False]];actual=json.loads(d.exec('container','inspect','--format','[{{range $i,$m := .Mounts}}{{if $i}},{{end}}[{{json $m.Type}},{{json $m.Source}},{{json $m.Destination}},{{json $m.RW}}]{{end}}]',alias));must(actual==expected,'BIND_INDEPENDENT');note('created_foreign_container_has_exact_readonly_bind',running=False)
        byname=listed(d,'--filter','volume='+names['pair']);note('named_filter_observation',alias_in_named_filter=alias in byname,owned_pair_users_in_filter=len(byname & {worker,alias}));stage='reject_foreign'
        try:check_mount_census(d,worker,vols,dest)
        except Problem as exc:must(exc.code=='DOCKER_VOLUME_OVERLAP','WRONG_REFUSAL');note('private_scan_rejected_foreign_alias',code=exc.code)
        else:raise ValueError('FALSE_CLEAR')
        must(ownedc()=={worker,alias} and ownedv()==set(names.values()) and cfacts(worker)[2]==cfacts(alias)[2]=='created','OWNERSHIP_AFTER');note('observer_left_owned_containers_and_five_volumes_intact',owned_volumes=len(ownedv()),container_starts=0)
    except Exception as exc:failure=str(exc) if re.fullmatch(r'[A-Z_]{1,80}',str(exc)) else type(exc).__name__
    finally:
        if admitted:
            try:
                for cid in ownedc():
                    fact=cfacts(cid);must(fact in [[cid,'/'+prefix+'-'+role,'created',image,nonce,'none',True] for role in ('worker','alias')],'NOT_OWNED');must(d.exec('container','rm','--',cid).strip().decode()==cid,'REMOVE_CONTAINER');must(cid not in ownedc(),'CONTAINER_REMAINS')
                for name in ownedv():
                    must(name in names.values() and vfacts(name)==[name,'local','local',root+'/volumes/'+name+'/_data',nonce,False],'NOT_OWNED_VOLUME');must(d.exec('volume','rm','--',name).strip().decode()==name,'REMOVE_VOLUME');must(name not in ownedv(),'VOLUME_REMAINS')
                must(not ownedc() and not ownedv(),'RESIDUAL');clean=True
            except Exception as exc:errs.append(type(exc).__name__);clean=False
        else:clean=False
        stable=all(digest((ROOT/p).read_bytes())==h for p,h in inputs.items());ok=failure is None and not errs and clean and stable;report=dict(fingerprint=fp,exit=0 if ok else 2,scope=MODE,first_unpassed=stage if failure else None,failure=failure,checks=events,owned_artifacts_absent=clean,cleanup_errors=errs,inputs_unchanged=stable,product_removals=0,full_departure=False,time=utc());dump(folder/'result.json',report);print(json.dumps(report))
    return report['exit']
if __name__=='__main__':raise SystemExit(run())
