"""Cold transfer between stopped, independently created Compose projects."""
import argparse,json,re,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from snapshot16 import ROLES


def docker(*args):
    return subprocess.check_output(['docker',*args],text=True,timeout=300).strip()


def transfer(action,project,backup):
    if docker('context','show')!='desktop-linux':raise ValueError('LOCAL_ONLY')
    if action not in ('pack','restore') or not re.fullmatch('[a-z0-9][a-z0-9_-]{2,60}',project):raise ValueError('INVALID_PROJECT')
    if not re.fullmatch('de16backup-[a-z0-9]{10,48}',backup):raise ValueError('INVALID_BACKUP')
    def inspect(name):return json.loads(docker('volume','inspect',name))[0]
    mounts=[]
    for role in ROLES:
        name=project+'_'+role
        labels=inspect(name)['Labels'] or {}
        if labels.get('com.docker.compose.project')!=project or labels.get('com.docker.compose.volume')!=role:
            raise ValueError('VOLUME_SCOPE')
        if docker('ps','-q','--filter','volume='+name):raise ValueError('ACTIVE_VOLUME')
        mounts.extend(['-v',name+':/stack/'+role+(':ro' if action=='pack' else '')])
    if action=='pack':
        if docker('volume','ls','-q','--filter','name=^'+backup+'$'):raise ValueError('BACKUP_EXISTS')
        docker('volume','create','--label','de16.source='+project,backup)
    source=(inspect(backup)['Labels'] or {}).get('de16.source')
    if not source or (action=='restore' and source==project):raise ValueError('BACKUP_SCOPE')
    cid=docker('ps','-aq','--filter','label=com.docker.compose.project='+project,'--filter','label=com.docker.compose.service=server')
    if not re.fullmatch('[0-9a-f]{12,64}',cid):raise ValueError('CREATE_STACK_FIRST')
    image=docker('inspect','-f','{{.Image}}',cid)
    script="from pathlib import Path;import sys;sys.path.insert(0,'/tools');import snapshot16 as s;a=Path('/stack');b=Path('/backup');"
    script+=('s.pack_set(a,b)' if action=='pack' else 's.restore_set(b,a)')
    docker('run','--rm','--pull=never','--network','none','--user','0:0','--entrypoint','python3',
           '-v',str(HERE)+':/tools:ro','-v',backup+':/backup'+(':ro' if action=='restore' else ''),
           *mounts,image,'-IB','-c',script)
    print(action,project,backup,*ROLES,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('pack','restore'));parser.add_argument('project');parser.add_argument('backup')
    transfer(**vars(parser.parse_args()))
