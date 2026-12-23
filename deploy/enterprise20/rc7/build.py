"""RC7 upgrade QA: pinned old worker, new server, release store and isolated desktop."""
import hashlib,json,runpy,shutil,subprocess,tempfile,zipfile
from pathlib import Path
here=Path(__file__).resolve().parent
dist=here.parents[2]/'dist'
base=dist/'WeyAi-DE-2.0.0-rc.6-qa.zip'
archive=dist/'WeyAi-DE-2.0.0-rc.7-qa.zip'
server='sha256:ccbced9b501f59d4b2afca688cb407ca696a35f54486b95efa20bfe571a76fa1'
node=dist/'rc6/de-node-rollback'
def digest(f):return hashlib.file_digest(f,'sha256').hexdigest()

def build():
    if archive.exists():raise FileExistsError(archive)
    if shutil.disk_usage(dist).free<6<<30:raise OSError('insufficient staging space')
    with base.open('rb') as f:assert digest(f)=='1d3befcb61164a69947a49de1c01bce3f28bc6ce24bc673542ae3c5249f69e17'
    with node.open('rb') as f:assert digest(f)=='95cedb76b2fb68005096ef4763958fd3fec599d8c0712f8a0d67fdbabb4cd6d0'
    with tempfile.TemporaryDirectory(dir=dist) as tmp,zipfile.ZipFile(base) as src:
        work=Path(tmp);target=work/'candidate.zip';image=work/'server.tar'
        with image.open('xb') as f:subprocess.run(['docker','image','save',server],stdout=f,check=True,timeout=360)
        runpy.run_path(str(here.parent/'rc51/build.py'))['check_image'](image,server)
        pins=json.loads(src.read('images.json'));old=pins['server'];pins['server']=server
        previous=pins['candidate'];pins['candidate']='sha256:bd96060a1baf407cbf0ba79a8b546bd8837a41e884b8cdc1c9cc4cad8f1e7d43'
        store=work/'store'
        release=runpy.run_path(str(here.parent/'rc51/publish.py'))['publish'](store,pins['candidate'])
        installer=dist/'rc7/pc/release/WeyAi-IM-Setup-2.0.0-rc.7.exe'
        with installer.open('rb') as f:assert digest(f)=='1804123e1ae3f6c6e55400fec4d9fe24f8ef11b6b439842f0d99b2fce81edd8c'
        files={name:None for name in src.namelist() if not name.startswith(('store/','windows/')) and name!='SHA256SUMS'}
        files['windows/'+installer.name]=installer
        for name in ('index.json',release['sha256']+'.tar.gz'):files['store/'+name]=store/name
        files.update({'images/server.tar':image,'bin/de-node-rc6':node,'README.md':here/'README.md'})
        for name in ('compose.yaml','managed.yaml','images.json','stack.sh'):
            data=src.read(name).replace(old.encode(),server.encode()).replace(previous.encode(),pins['candidate'].encode()).replace(b'2.0.0-rc.5.5',b'2.0.0-rc.7').replace(b'derc46local',b'derc47local')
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
        print('PASS RC7 archive',len(sums)+1,archive.stat().st_size,pin)
if __name__=='__main__':
    if not __debug__:raise SystemExit('assertions required')
    build()