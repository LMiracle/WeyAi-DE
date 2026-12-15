"""Prepare or inspect only the three named volumes of this local, synthetic Compose lab."""
import argparse
import json
from pathlib import Path
import subprocess as sp

PROJECT = 'weyai-de-lab-r1'
ROOT = Path(__file__).resolve().parents[2]
DC = ['docker','--context','desktop-linux']
VOLUMES = {k: PROJECT+'-'+k for k in ('release','imwire','boot')}
OWNER = 'com.weyai.de.lab'
ALPINE = 'sha256:bf8527eb54c3680e728d5b4b383a8ba730d72dae7236fbc8dff97ed6b224a731'


def require(value, code):
    if not value: raise RuntimeError(code)


def run(args, *, data=None, timeout=40):
    # Error messages are codes, not unfiltered stdout/stderr (can contain private session data).
    p=sp.run(DC+list(args),cwd=ROOT,input=data,capture_output=True,timeout=timeout)
    require(not p.returncode,'DOCKER_'+args[0].upper()+'_EXIT_'+str(p.returncode))
    return p.stdout


def verify_context():
    pipe=run(['context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}']).decode().strip()
    require(pipe=='npipe:////./pipe/dockerDesktopLinuxEngine','NOT_LOCAL_ENGINE')


def volumes(create):
    verify_context();known=set(run(['volume','ls','--format','{{.Name}}']).decode().splitlines())
    for role,name in VOLUMES.items():
        if name not in known:
            require(create,'MISSING_VOLUME_'+role.upper()); got=run(['volume','create','--driver','local','--label',OWNER+'='+PROJECT,'--label',OWNER+'.role='+role,name]).decode().strip(); require(got==name,'CREATE')
        desc=json.loads(run(['volume','inspect',name]))[0]
        require(desc['Driver']=='local' and not desc.get('Options') and desc['Name']==name and desc.get('Labels',{}).get(OWNER)==PROJECT and desc['Labels'].get(OWNER+'.role')==role,'FOREIGN_VOLUME_'+role.upper())
    return VOLUMES


def service(name, *, running=True):
    flags=[] if running else ['-a'];ids=run(['ps',*flags,'--no-trunc', '--filter','label=com.docker.compose.project='+PROJECT,'--filter','label=com.docker.compose.service='+name,'--format','{{.ID}}']).decode().splitlines()
    require(len(ids)==1 and len(ids[0])==64,'EXPECTED_SINGLE_'+name.upper());return ids[0]


if __name__=='__main__':
    arg=argparse.ArgumentParser();arg.add_argument('action',choices=('prepare','inspect'));a=arg.parse_args();print(json.dumps(volumes(a.action=='prepare'),sort_keys=True))
