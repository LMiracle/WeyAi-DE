"""Build a closed-file-set internal rehearsal kit from pinned local Docker images."""
import json,sys,zipfile,subprocess as sp
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from offline import ROOT,FILES,check_image,digest,engine
from candidate import docker
engine()
cache=ROOT/'dist/offline20';cache.mkdir(exist_ok=True)
files={f:ROOT/f for f in FILES}
files.update({'OFFLINE.md':HERE/'OFFLINE.md','Start.cmd':HERE/'Start.cmd','LICENSE-Cumora':ROOT/'dist/im20-remote/LICENSE'})
exe='WeyAi-IM-Setup-2.0.0-alpha.1.exe';files[exe]=ROOT/'dist/im20-remote/release'/exe
if digest(files[exe])!='a40c93ea38ae2fa20be082700e5086db99898b2aeb5cc234a6345d208e07294b':raise ValueError('EXE_DRIFT')
images={}
for role,tag in dict(server='relay20',member='relay20',im='upgrade20',worker='upgrade20').items():
    pin=docker('image','inspect','-f','{{.Id}}','weyai-de16-'+role+':'+tag)
    temp=cache/(role+'.tar')
    if not temp.exists():sp.run(['docker','image','save','-o',str(temp),pin],check=True,timeout=550)
    check_image(temp,pin);images[role]=pin;files['images/'+temp.name]=temp
manifest={'release':'2.0.0-alpha.1','scope':'isolated-no-sso','images':images,'files':{n:digest(f) for n,f in files.items()}}
archive=ROOT/'dist/WeyAi-DE-2.0.0-alpha.1-offline-r2.zip'
with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED,compresslevel=2) as z:
    for name,path in files.items():z.write(path,name)
    z.writestr('manifest.json',json.dumps(manifest,indent=2,sort_keys=True))
print(archive,archive.stat().st_size,digest(archive),flush=True)
