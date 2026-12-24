"""Build and inspect a closed local QA candidate; never release or sign."""
import hashlib,json,zipfile,shutil,subprocess as sp,tempfile,tarfile,runpy,sys
from pathlib import Path
here=Path(__file__).resolve().parent
root=here.parents[2];dist=root/'dist';version='2.1.0-rc.1'
archive=dist/f'WeyAi-DE-{version}-B-qa.zip'
base=dist/'WeyAi-DE-2.0.0-rc.7-qa.zip'
server='sha256:191895009fdea4e91f9ff44e0832a6e3766ed4489e1350b93ad40fd1b911e7d7'
worker='sha256:060ebd734ad4beb6b47f3e563283962af497910abfd1fd129f0e59dd08cd8498'
node=dist/'rc210/de-node';exe=dist/'v200/pc/release/WeyAi-IM-Setup-2.0.0.exe'
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def checkimage(p,pin):
    with tarfile.open(p) as t:
        row,=json.load(t.extractfile('manifest.json'));blob=t.extractfile(row['Config']).read()
        assert 'sha256:'+hashlib.sha256(blob).hexdigest()==pin
        c=json.loads(blob);assert (c['os'],c['architecture'])==('linux','amd64')
        if pin==worker:assert not c['config'].get('Labels')
        if pin==server:assert c['config']['Labels']['org.opencontainers.image.version']==version

def check(z):
    sums={s[66:]:s[:64] for s in z.read('SHA256SUMS').decode().splitlines()}
    assert len(sums)+1==len(z.namelist()) and set(z.namelist())==set(sums)|{'SHA256SUMS'}
    for name,h in sums.items():
        with z.open(name) as f:assert hashlib.file_digest(f,'sha256').hexdigest()==h,name
    return sums

def build():
    assert not archive.exists() and shutil.disk_usage(dist).free>8<<30
    assert digest(base)=='8d4b3f48609f1262e44335b2ee7ed80a2434c758ae21a26fce72300a9b4c18c6'
    assert digest(node)=='a75f2fa95e4ac30a369cf53b234f2a9f66ab1811a08cfb44a51a83ff2d7f6b74'
    assert digest(exe)=='27dbd68f9222ca6277075bc8fe72f739faaa839e5f657b1e5d24bd4387492647'
    with tempfile.TemporaryDirectory(dir=dist) as tmp,zipfile.ZipFile(base) as src:
        work=Path(tmp);dest=work/archive.name;old=json.loads(src.read('images.json'));pins=dict(old,worker=worker,candidate=worker,server=server)
        files={'README.md':here/'README.md','bin/de-node':node,'windows/'+exe.name:exe}
        for k in ['im','member','server','worker']:
            f=work/(k+'.tar');files['images/'+f.name]=f
            with f.open('xb') as out:
                if k in ('im','member'):
                    with src.open('images/'+f.name) as stream:shutil.copyfileobj(stream,out,1048576)
                else:sp.run(['docker','image','save',pins[k]],stdout=out,check=True)
            checkimage(f,pins[k]);print('PASS archive image',k,pins[k])
        store=work/'store';release=runpy.run_path(str(root/'deploy/enterprise20/rc51/publish.py'))['publish'](store,worker)
        for f in store.iterdir():files['store/'+f.name]=f
        for name in ('compose.yaml','managed.yaml','stack.sh','de-node.service'):
            s=src.read(name).decode().replace('de-node-rc6','de-node').replace('derc47local','derc210local').replace('2.0.0-rc.7',version)
            for k in ('server','worker','candidate'):s=s.replace(old[k],pins[k])
            if name=='managed.yaml':
                s=s.replace('      DE_NODE_IMAGE:',f'      DE_REPOSITORY_WORKER_IMAGE: {worker}\n      DE_NODE_IMAGE:').replace('      - ./store:/store:ro','      - ./store:/store:ro\n      - ${{DE_NODE_HOME:?required}}/repo-keys:/run/de-repository:ro'.replace('{{','{').replace('}}','}'))
            if name=='stack.sh':s=s.replace('mkdir -m 700 "$state/control"','mkdir -m 700 "$state/repo-keys" "$state/control"')
            f=work/name;f.write_bytes(s.encode());files[name]=f
        for name in ['licenses/Cumora.txt','licenses/MemOS.txt','licenses/NOTICES.txt','bin/runtime-edge','bin/node-check','bin/node-install','bin/de-bootstrap','publish.py','runtime.lock.json','upstream.lock.json']:
            files[name]=None
        source=sp.check_output(['git','ls-files','-co','--exclude-standard','--','de-node','de-server/tenant','de-client/runtime16','de-client/enterprise16','deploy/enterprise16/server.Dockerfile'],cwd=root,text=True).splitlines()
        frozen={n:digest(root/n) for n in sorted(set(source)) if (root/n).is_file()}
        for name,obj in [('images.json',pins),('release.json',dict(version=version,build="B",qa=True,head=sp.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),source=frozen,node=digest(node),windows=digest(exe),imBaseline='2.0.0-rc.7',images=pins))]:
            f=work/name;f.write_text(json.dumps(obj,indent=2,sort_keys=True));files[name]=f
        sums={}
        with zipfile.ZipFile(dest,'x',zipfile.ZIP_STORED) as z:
            for name,path in sorted(files.items()):
                with (path.open('rb') if path else src.open(name)) as f,z.open(name,'w') as out:
                    h=hashlib.sha256()
                    for b in iter(lambda:f.read(1<<20),b''):h.update(b);out.write(b)
                    sums[name]=h.hexdigest()
            z.writestr('SHA256SUMS',''.join(f'{v}  {k}\n' for k,v in sums.items()))
        with zipfile.ZipFile(dest) as z:assert check(z)==sums
        dest.rename(archive);print('PASS candidate',len(sums)+1,archive.stat().st_size,digest(archive))
if __name__=='__main__':
    if not __debug__:raise SystemExit('requires assertions')
    build()
