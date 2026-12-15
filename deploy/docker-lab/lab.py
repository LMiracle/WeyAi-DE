"""Local Docker lab operator. status is read-only; start never approves or deploys a release."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from accept_dialog import Observer, execute
from bind_employee import pair_to_volume
from lab_resources import PROJECT, ROOT, require, run, service, volumes

PART='deploy/docker-lab/worker'
COMPOSE=['compose','--env-file',PART+'/compose.env.empty','-p',PROJECT,'-f',PART+'/compose.yml']
TARGET={'tenant':'A','employee':'A-sales','instance':'inst-sales-01','host':'A-test-linux','im':'fixture-im-sales'}


def read_status():
    volumes(False)
    im,server,seat=(service(k) for k in ('im','server','release-target'))
    v=json.loads(run(['exec',server,'/usr/bin/python3','-IB','/lab/server.py','status']))
    require(v['target']==TARGET and v['binding']=='docker-local:'+seat and re.fullmatch('[a-f0-9]{64}',v['digest']),'NOT_THE_REGISTERED_TARGET')
    health=json.loads(run(['exec',im,'/lab/im-client','health']))
    require(health==dict(ok=True,postgres=True,redis=True),'IM_DEPENDENCIES')
    return {**{k:v[k] for k in ('digest','target','binding','approved_by','deployment','cli_version')},'im_service_health':health,'services':run(['ps','--filter','label=com.docker.compose.project='+PROJECT,'--format','{{.Label "com.docker.compose.service"}}: {{.Status}}']).decode().strip().splitlines()}


def require_installed(s):
    require(s['deployment']=='installed_verified' and bool(s['approved_by']),'RELEASE_NOT_APPROVED_AND_INSTALLED')


def observer():
    return Observer(service('im'),('--user','11001:11001','/usr/lib/postgresql/16/bin/psql','-U','im','-d','im_test','-h','/run/im','-p','5432'))


def operate(action,evidence):
    s=read_status()
    if action=='status':return s
    require_installed(s)
    if action=='accept':
        require(evidence is not None,'EVIDENCE_REQUIRED');execute(s['digest'],Path(evidence).resolve(),observer());return None
    require(action=='start','UNKNOWN_ACTION')
    run(['image','inspect','weyai-de-lab-r1-worker:local','--format','{{.Id}}'])
    run(COMPOSE+['config','--quiet'])
    receipt=pair_to_volume(s['digest'])
    # This command cannot recreate a running worker, replace the relay, or remove other components.
    run(COMPOSE+['up','-d','--pull','never','--no-build','--no-recreate','--wait','--wait-timeout','75','worker'],timeout=110)
    cid=service('worker');r=json.loads(run(['exec','--user','65534:65534',cid,'/usr/bin/python3','-IB','/opt/wey-lab/health.py','status']));require(r.get('im_online') is True and r.get('target')==s['target'] and r.get('computer')==receipt['computer'] and r.get('release')==s['digest'],'WORKER_NOT_ON_APPROVED_RELEASE');return dict(release=s['digest'],computer=receipt['computer'],enrollment=receipt['enrollment'],status=r)


if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=('status','start','accept'));a.add_argument('--evidence');args=a.parse_args(); out=operate(args.action,args.evidence)
    if out is not None:print(json.dumps(out,ensure_ascii=False,indent=2))
