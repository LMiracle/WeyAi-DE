"""Build from exact local images, never include local keys or mutable data."""
import json,subprocess,secrets,shutil,zipfile
import sys,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from offline16 import root,digest,image

def docker(*args):return subprocess.check_output(['docker',*args],text=True).strip()
parser=argparse.ArgumentParser()
parser.add_argument('--dsh',action='store_true')
parser.add_argument('--server-image')
parser.add_argument('--im-image')
parser.add_argument('--worker-image')
args=parser.parse_args();dsh=args.dsh
if not dsh and (args.server_image or args.worker_image or args.im_image):parser.error('image overrides require --dsh')
if docker('context','show')!='desktop-linux':raise SystemExit('local Docker Desktop only')
files=['deploy/enterprise16/'+p for p in ('offline16.py','trial.py','compose.yaml','remote16.yaml','remote-pair16.yaml','standby1.yaml','standby2.yaml','cold16.py','tenant_files16.py','im_archive16.py','snapshot16.py','switch16.py')]+['de-server/sales/sales_model.py']
lock='de-client/runtime16/runtime.lock.json'
if dsh:files.extend(['deploy/enterprise16/dsh16.yaml','deploy/enterprise16/sealed16.yaml','deploy/enterprise16/skills16.yaml',lock])
out=root/'dist'/('Enterprise16-'+('DSH-' if dsh else '')+secrets.token_hex(5));out.mkdir(parents=True)
for name in files:
    (out/name).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,out/name)
shutil.copyfile(root/'deploy/enterprise16/OFFLINE.md',out/'README.md')
(out/'Start-v1.6.cmd').write_bytes((root/'Start-v1.6.cmd').read_bytes().replace(b'trial.py',b'offline16.py'))
configs={out/n:(out/n).read_bytes() for n in files if n.endswith(('/compose.yaml','/dsh16.yaml'))}
tags={};created=[]
try:
    for role in ('server','im','worker'):
        repo='weyai-de16-'+role
        source=repo+(':dsh' if dsh and role!='im' else ':dev')
        pin=image(getattr(args,role+'_image',None) or source)
        if not pin or not any(source.encode() in data for data in configs.values()):raise RuntimeError(source)
        if dsh and role=='worker':
            entry=json.loads(docker('image','inspect','-f','{{json .Config.Entrypoint}}',pin))
            if entry!=['/usr/bin/python3','-B','de-client/enterprise16/worker16.py']:raise ValueError('NOT_DSH_WORKER')
            actual=docker('run','--rm','--pull=never','--network=none','--read-only','--entrypoint',
                          '/usr/bin/python3',pin,'-IB','-c',
                          "import json,pathlib; p=pathlib.Path; lock=json.loads(p('/app/runtime16/runtime.lock.json').read_bytes()); print(json.dumps(lock)); lock.pop('sha256'); assert lock==json.loads(p('/opt/dsh/runtime.json').read_bytes()) and (p('/opt/dsh')/lock['entry']).is_file()")
            if json.loads(actual)!=json.loads((out/lock).read_bytes()):raise ValueError('DSH_LOCK')
        target=repo+':offline-'+pin[7:23];found=image(target)
        if found and found!=pin:raise RuntimeError('tag collision')
        if not found:docker('tag',pin,target);created.append(target)
        tags[target]=pin
        for path,data in configs.items():
            configs[path]=data.replace((repo+':dev').encode(),target.encode()).replace(source.encode(),target.encode())
    for path,data in configs.items():
        if b':dev' in data or b':dsh' in data:raise ValueError('UNPINNED')
        path.write_bytes(data)
    docker('save','-o',str(out/'images.tar'),*tags)
    if any(image(tag)!=pin for tag,pin in tags.items()):raise ValueError('TAG_DRIFT')
finally:
    for tag in created:
        if image(tag)==tags[tag]:docker('image','rm',tag)
meta=dict(flavor='dsh' if dsh else 'standard',images=tags,files={n:digest(out/n) for n in [*files,'README.md','Start-v1.6.cmd','images.tar']})
(out/'manifest.json').write_bytes(json.dumps(meta,indent=2,sort_keys=True).encode())
archive=out.with_suffix('.zip')
with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
    for n in sorted([*meta['files'],'manifest.json']):
        info=zipfile.ZipInfo(n);info.compress_type=zipfile.ZIP_DEFLATED;info.create_system=3
        with (out/n).open('rb') as src,z.open(info,'w',force_zip64=True) as dest:
            shutil.copyfileobj(src,dest,1024*1024)
print(archive,archive.stat().st_size,digest(archive),flush=True)
