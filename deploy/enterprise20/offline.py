"""Run only after authenticating the complete ZIP using a trusted external digest."""
import argparse,getpass,hashlib,json,os,re,sys,tarfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(HERE))
sys.path.insert(0,str(ROOT/'deploy/enterprise16'))
from candidate import bundle,docker,verify
from trusted16 import engine
from cold16 import transfer
ROLES=('im','server','member','worker')
FILES=['deploy/enterprise16/'+f for f in ('compose.yaml','dsh16.yaml','snapshot16.py','cold16.py','trusted16.py')]+['deploy/enterprise20/'+f for f in ('candidate.py','offline.py','README.md')]+['WeyAi-IM-Setup-2.0.0-alpha.1.exe','de-im/upstream.lock.json','de-client/runtime16/runtime.lock.json','LICENSE-Cumora','OFFLINE.md','Start.cmd']

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def check_image(path,pin):
    with tarfile.open(path,'r:') as t:
        def entry(name):
            stream=t.extractfile(name)
            if stream is None:raise ValueError('MISSING_ENTRY')
            return stream
        entries=json.load(entry('manifest.json'))
        index=json.load(entry('index.json'))['manifests']
        if len(entries)!=1 or entries[0].get('RepoTags') or len(index)!=1 or index[0].get('annotations'):
            raise ValueError('UNEXPECTED_IMAGE_TAG')
        manifest=json.load(entry('blobs/'+index[0]['digest'].replace(':','/')))
        if manifest['config']['digest']!=pin:raise ValueError('OCI_CONFIG')
        config=entry(entries[0]['Config']).read()
        if 'sha256:'+hashlib.sha256(config).hexdigest()!=pin:raise ValueError('IMAGE_CONFIG')
        if json.loads(config)['architecture']!='amd64':raise ValueError('IMAGE_ARCH')

def check():
    meta=json.loads((ROOT/'manifest.json').read_bytes());files=meta['files'];images=meta['images']
    if set(images)!=set(ROLES) or set(files)!=set(FILES+['images/'+r+'.tar' for r in ROLES]):raise ValueError('FILE_SET')
    for name,expected in files.items():
        f=ROOT/name
        if f.resolve()!=f or not f.is_file() or digest(f)!=expected:raise ValueError('DIGEST '+name)
    for role,pin in images.items():check_image(ROOT/'images'/(role+'.tar'),pin)
    print('PASS integrity',len(files),'files',len(images),'images',flush=True)
    return images

def main():
    parser=argparse.ArgumentParser();parser.add_argument('op',choices=['check','load','up','verify','stop','init-admin','pack','restore'])
    parser.add_argument('--project',default='de20pkg');parser.add_argument('--port',default=18871,type=int);parser.add_argument('--backup')
    a=parser.parse_args();name=a.project
    if not re.fullmatch('de20pkg[a-z0-9]{0,20}',name) or not 18871<=a.port<=18997:raise SystemExit('invalid deployment scope')
    if a.op=='check':check();return
    engine()
    images=check() if a.op=='load' else json.loads((ROOT/'manifest.json').read_bytes())['images']
    if a.op=='load':
        for role,pin in images.items():
            docker('image','load','--input',str(ROOT/'images'/(role+'.tar')))
            if docker('inspect','--type=image','-f','{{.Id}}',pin)!=pin:raise ValueError('IMAGE_DRIFT')
            print('loaded',role,pin,flush=True)
        return
    private=ROOT/'.de16'/name
    if a.op=='restore' and (docker('volume','ls','-q','--filter','name='+name) or docker('ps','-aq','--filter','label=com.docker.compose.project='+name)):raise ValueError('RESTORE_NEW_PROJECT_ONLY')
    pins,compose=bundle(project=name,private=private,images={k:images['worker' if k.startswith('worker') else k] for k in ('server','member','worker1','worker2','im')},port=a.port,initialize=a.op=='up')
    if a.op in ('pack','restore'):
        if not a.backup or not re.fullmatch('de16backup-[a-z0-9]{10,48}',a.backup):raise ValueError('BACKUP_NAME')
        if a.op=='restore':
            source=docker('volume','inspect','-f','{{index .Labels "de16.source"}}',a.backup)
            if not re.fullmatch('de20pkg[a-z0-9]{0,20}',source) or source==name:raise ValueError('SOURCE_SCOPE')
            if docker('ps','-q','--filter','label=com.docker.compose.project='+source):raise ValueError('ACTIVE_SOURCE')
            for k in ('private.json','slot.key'):
                if digest(private/k)!=digest(ROOT/'.de16'/source/k):raise ValueError('CREDENTIAL_DRIFT')
            compose('create','--no-build','--pull','never')
        transfer(a.op,name,a.backup);return
    if a.op=='stop':
        for roles in [('member','server'),('worker1','worker2'),('im',)]:
            compose('stop','-t','45',*roles)
            for role in roles:
                if docker('inspect','-f','{{.State.ExitCode}} {{.State.OOMKilled}}',compose('ps','-a','-q',role))!='0 false':raise SystemExit('unclean shutdown '+role)
        print('PASS stopped');return
    if a.op=='up':compose('up','-d','--no-recreate','--no-build','--pull','never','--wait','--wait-timeout','150')
    verify(pins,compose,project=name,port=a.port)
    if a.op=='init-admin':
        if not sys.stdin.isatty():raise SystemExit('interactive console required')
        pw=getpass.getpass('Initial password for admin: ')
        if len(pw)<12 or pw!=getpass.getpass('Repeat password: '):raise SystemExit('invalid password')
        docker('exec','-i',compose('ps','-q','server'),'python3','-B','/enterprise/login16.py',data=pw+'\n')
        print('admin initialized')
if __name__=='__main__':main()
