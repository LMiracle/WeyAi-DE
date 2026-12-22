"""Build RC.5.2 using the verified RC.5.1 R2 payload without duplicating its image cache."""
from pathlib import Path
import hashlib,json,runpy,subprocess,tempfile,zipfile
here=Path(__file__).resolve().parent
dist=here.parents[2]/'dist'
old=dist/'WeyAi-DE-2.0.0-rc.5.1-qa-r2.zip'
new=dist/'WeyAi-DE-2.0.0-rc.5.2-qa.zip'

def digest(f):return hashlib.file_digest(f,'sha256').hexdigest()

def build():
    if new.exists():raise FileExistsError(new)
    with old.open('rb') as f:assert digest(f)=='60f7077104d2f407509beb461d4bca052bb9cd0f82964dcc167765a6edbd4091'
    pin='sha256:4e5297635bb4421ef352a58fc72ea4f8348d75cf94b0bfb905f733d2ed508920'
    with tempfile.TemporaryDirectory(dir=dist) as tmp,zipfile.ZipFile(old) as src:
        pins=json.loads(src.read('images.json'));previous=pins['server'];pins['server']=pin
        work=Path(tmp);target=work/'stage.zip';server=work/'server.tar'
        with server.open('xb') as f:subprocess.run(['docker','image','save',pin],stdout=f,check=True,timeout=360)
        runpy.run_path(str(here.parent/'rc51/build.py'))['check_image'](server,pin)
        changes={'README.md':(here/'README.md').read_bytes(),'images.json':json.dumps(pins,indent=2).encode()}
        for name in ('compose.yaml','managed.yaml','stack.sh'):
            changes[name]=src.read(name).replace(previous.encode(),pin.encode()).replace(b'derc451local',b'derc452local')
        assert pin.encode() in changes['compose.yaml'] and pin.encode() in changes['managed.yaml']
        sums={}
        with zipfile.ZipFile(target,'x',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
            for name in sorted(src.namelist()):
                if name=='SHA256SUMS':continue
                if name in changes:z.writestr(name,changes[name]);sums[name]=hashlib.sha256(changes[name]).hexdigest();continue
                with (server.open('rb') if name=='images/server.tar' else src.open(name)) as f,z.open(name,'w') as out:
                    h=hashlib.sha256()
                    for block in iter(lambda:f.read(1048576),b''):h.update(block);out.write(block)
                    sums[name]=h.hexdigest()
            z.writestr('SHA256SUMS',''.join(f'{v}  {k}\n' for k,v in sums.items()))
        with zipfile.ZipFile(target) as z:
            assert sorted(z.namelist())==sorted(src.namelist())
            for k,v in sums.items():
                with z.open(k) as f:assert digest(f)==v,k
        with target.open('rb') as f:print('PASS RC52 archive',len(sums)+1,target.stat().st_size,digest(f))
        target.rename(new)

if __name__=='__main__':
    if not __debug__:raise SystemExit('assertions required')
    build()
