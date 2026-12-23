"""RC6 QA: reuse authenticated RC53 payload, replace only server, node and deployment references."""
import hashlib,json,runpy,shutil,subprocess,tempfile,zipfile
from pathlib import Path
here=Path(__file__).resolve().parent
dist=here.parents[2]/'dist'
base=dist/'WeyAi-DE-2.0.0-rc.5.3-qa.zip'
archive=dist/'WeyAi-DE-2.0.0-rc.6-qa.zip'
server='sha256:67b88fdd54b438b57c0436110e308a1668c3a2a999261aec8748064bfd58f275'
node=dist/'rc6/de-node-rollback'
def digest(f):return hashlib.file_digest(f,'sha256').hexdigest()

def build():
    if archive.exists():raise FileExistsError(archive)
    if shutil.disk_usage(dist).free<4<<30:raise OSError('insufficient staging space')
    with base.open('rb') as f:assert digest(f)=='08a85c1a87c16742bd642aa7526160fd8893e50d784ffa9680e6afe907ce8bfa'
    with node.open('rb') as f:assert digest(f)=='95cedb76b2fb68005096ef4763958fd3fec599d8c0712f8a0d67fdbabb4cd6d0'
    with tempfile.TemporaryDirectory(dir=dist) as tmp,zipfile.ZipFile(base) as src:
        work=Path(tmp);target=work/'candidate.zip';image=work/'server.tar'
        with image.open('xb') as f:subprocess.run(['docker','image','save',server],stdout=f,check=True,timeout=360)
        runpy.run_path(str(here.parent/'rc51/build.py'))['check_image'](image,server)
        pins=json.loads(src.read('images.json'));old=pins['server'];pins['server']=server
        files={name:None for name in src.namelist() if name not in ('bin/de-node-rc53','SHA256SUMS')}
        files.update({'images/server.tar':image,'bin/de-node-rc6':node,'README.md':here/'README.md'})
        for name in ('compose.yaml','managed.yaml','images.json','stack.sh'):
            data=src.read(name).replace(old.encode(),server.encode()).replace(b'de-node-rc53',b'de-node-rc6').replace(b'derc453local',b'derc46local')
            path=work/name;path.write_bytes(data);files[name]=path
        assert json.loads((work/'images.json').read_bytes())==pins
        sums={}
        with zipfile.ZipFile(target,'x',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
            for name,path in sorted(files.items()):
                with (path.open('rb') if path else src.open(name)) as f,z.open(name,'w') as out:
                    h=hashlib.sha256()
                    for block in iter(lambda:f.read(1048576),b''):h.update(block);out.write(block)
                    sums[name]=h.hexdigest()
            z.writestr('SHA256SUMS',''.join(f'{v}  {k}\n' for k,v in sums.items()))
        with zipfile.ZipFile(target) as z:
            assert len(z.namelist())==len(src.namelist()) and set(z.namelist())==set(files)|{'SHA256SUMS'}
            for name,pin in sums.items():
                with z.open(name) as f:assert digest(f)==pin,name
        with target.open('rb') as f:pin=digest(f)
        target.rename(archive)
        print('PASS RC6 archive',len(sums)+1,archive.stat().st_size,pin)
if __name__=='__main__':
    if not __debug__:raise SystemExit('assertions required')
    build()
