"""Offline recovery QA. Reuse only pinned shared resources from RC.5.2."""
import hashlib,json,runpy,subprocess,tempfile,zipfile
from pathlib import Path
here=Path(__file__).resolve().parent
dist=here.parents[2]/'dist'
old=dist/'WeyAi-DE-2.0.0-rc.5.2-qa.zip'
new=dist/'WeyAi-DE-2.0.0-rc.5.3-qa.zip'
pins=dict(server='sha256:455287e0c1b914bae1f0a44d476f85d7fec965ad3edc3fa01a98cda84cfa4e1c',
          im='sha256:e93c764058b8c2a9820582378d35650a567658dca1e936e0bf1007674045c5b7',
          worker='sha256:bdd4848358acd1bbbe7b9d3297c3509311f099bf64593e488a61fd3579b21dc4',
          candidate='sha256:cac2c13700c56e71f703cd6e3b15923987b058641d56924987811d86ee98da90')
def digest(f):return hashlib.file_digest(f,'sha256').hexdigest()
def build():
    if new.exists():raise FileExistsError(new)
    with old.open('rb') as f:assert digest(f)=='3be4bab1e93781a32761b4d1f48797fdca592c0ebccf59d973eb97a1e80288a3'
    check=runpy.run_path(str(here.parent/'rc51/build.py'))['check_image']
    with tempfile.TemporaryDirectory(dir=dist) as tmp,zipfile.ZipFile(old) as src:
        work=Path(tmp);target=work/'stage.zip';previous=json.loads(src.read('images.json'))
        files={n:None for n in src.namelist() if not n.startswith(('store/','windows/','bin/de-node-')) and n!='SHA256SUMS'}
        exe=dist/'voice54/release/WeyAi-IM-Setup-2.0.0-rc.5.4.exe';node=dist/'rc53/de-node-inspect'
        for p,expected in [(exe,'0d62860c15b911f103c3bccf848946aab9af3444032eafb12093b565be157b56'),(node,'3f708f5d562e2b5d002fcfff8c017f597239aa511eba00bb7681d74094ae2a35')]:
            with p.open('rb') as f:assert digest(f)==expected
        files['windows/'+exe.name]=exe;files['bin/de-node-rc53']=node;files['README.md']=here/'README.md'
        for role in ('server','im','worker'):
            path=work/(role+'.tar');files['images/'+path.name]=path
            with path.open('xb') as f:subprocess.run(['docker','image','save',pins[role]],stdout=f,check=True,timeout=360)
            check(path,pins[role])
        store=work/'store';record=runpy.run_path(str(here.parent/'rc51/publish.py'))['publish'](store,pins['candidate'])
        for n in ('index.json',record['sha256']+'.tar.gz'):files['store/'+n]=store/n
        for name in ('compose.yaml','managed.yaml','stack.sh','images.json'):
            data=src.read(name).decode().replace('derc452local','derc453local').replace('de-node-rc51','de-node-rc53').replace('2.0.0-rc.5.1','2.0.0-rc.5.5')
            for role,pin in pins.items():data=data.replace(previous[role],pin)
            files[name]=work/name;files[name].write_bytes(data.encode())
        assert json.loads(files['images.json'].read_bytes())==dict(previous,**pins)
        sums={}
        with zipfile.ZipFile(target,'x',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
            for name,p in sorted(files.items()):
                with (p.open('rb') if p else src.open(name)) as f,z.open(name,'w') as out:
                    h=hashlib.sha256()
                    for block in iter(lambda:f.read(1048576),b''):h.update(block);out.write(block)
                    sums[name]=h.hexdigest()
            z.writestr('SHA256SUMS',''.join(f'{v}  {k}\n' for k,v in sums.items()))
        with zipfile.ZipFile(target) as z:
            assert len(z.namelist())==len(src.namelist()) and set(z.namelist())==set(files)|{'SHA256SUMS'}
            for k,v in sums.items():
                with z.open(k) as f:assert digest(f)==v,k
        with target.open('rb') as f:print('PASS RC53 archive',len(sums)+1,target.stat().st_size,digest(f))
        target.rename(new)
if __name__=='__main__':
    if not __debug__:raise SystemExit('assertions required')
    build()
