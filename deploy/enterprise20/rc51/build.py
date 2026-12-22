"""Build a closed-set RC.5.1 rehearsal archive. No .env, site secrets, runtime volumes or staging tree."""
from pathlib import Path
import hashlib,json,zipfile,tarfile,sys,os,stat
here=Path(__file__).resolve().parent
root=here.parents[2];dist=root/'dist'
pins=json.loads((here/'images.json').read_bytes())
assert set(pins)=={'server','member','im','worker','candidate'}
exe='WeyAi-IM-Setup-2.0.0-rc.4.3.exe'
inputs={n:here/n for n in ['stack.sh','managed.yaml','compose.yaml','images.json','README.md']}
inputs.update({'bin/'+n:dist/'node20'/n for n in ['node-install','de-node-rc51','runtime-edge','de-bootstrap','node-check']})
inputs['bin/de-node-rc51']=dist/'rc51/de-node'
inputs['bin/de-bootstrap']=dist/'rc44/de-bootstrap'
inputs['publish.py']=here/'publish.py'
inputs['bin/node-check']=dist/'node20/node-check-rc3'
inputs.update({'windows/'+exe:dist/'pc43final/release'/exe,'licenses/Cumora.txt':dist/'rc1/LICENSE','licenses/MemOS.txt':dist/'dsh16/memory/LICENSE-MemOS.txt','licenses/NOTICES.txt':dist/'dsh16/memory/NOTICES.txt','de-node.service':here.parent/'de-node.service','runtime.lock.json':root/'de-client/runtime16/runtime.lock.json','upstream.lock.json':root/'de-im/upstream.lock.json'})
inputs.update({'images/'+k+'.tar':dist/'offline-rc51'/(k+'.tar') for k in pins})

def digest(f):return hashlib.file_digest(f,'sha256').hexdigest()

def check_image(path,pin):
    with tarfile.open(path,'r:') as t:
        def stream(name):
            result=t.extractfile(name)
            if result is None:raise ValueError('missing image entry')
            return result
        entries=json.load(stream('manifest.json'));assert len(entries)==1 and not entries[0].get('RepoTags')
        entry=entries[0];b=stream(entry['Config']).read();assert 'sha256:'+hashlib.sha256(b).hexdigest()==pin
        meta=json.loads(b);assert (meta['os'],meta['architecture'])==('linux','amd64')
        assert not any(any(k in item.split('=',1)[0].upper() for k in ('PASSWORD','SECRET','TOKEN','API_KEY')) for item in meta['config'].get('Env',[]))
        for layer in entry['Layers']:
            assert layer.startswith('blobs/sha256/') and digest(stream(layer))==layer.split('/')[-1]
            with tarfile.open(fileobj=stream(layer),mode='r|*') as records:
                for info in records:
                    n=info.name.lstrip('./');name=n.rsplit('/',1)[-1]
                    if info.isfile() and (n.startswith(('data/employee/','state/app/uploads/','run/secrets/','.de16/')) or name in ('org.sqlite','fleet.sqlite','control.json','admin.scrypt','requests.sqlite','enroll.json','de_slot_wrap','.env','id_rsa','id_ed25519')):raise ValueError('unexpected image data: '+name)

def build(dest):
    import subprocess
    assert pins=={'server': 'sha256:0be0c56e9c85eebecd3f1543fba94aeb6c6bc1814c15abc68ba709effa6744d9', 'im': 'sha256:ad1fb95202e47179565ad0b732b5ba902b43368c8b95c5bf5301dce976fd13be', 'worker': 'sha256:ae0e120cb60a72e1e5b3d0518dda3ae491c524374e97e20cd6dabcb19c6f7a10', 'member': 'sha256:e7b9598a460e26496bb54154c1cbc724f011c093dce28501ec82b9f2b419519e', 'candidate': 'sha256:05359fe46c8d30fcf75ac62e19f2e715e79f8b4b9e80fbab67e2258cddbc963c'}
    if dest.exists():raise FileExistsError(dest)
    folder=dist/'offline-rc51';folder.mkdir(exist_ok=True)
    assert folder.resolve()==folder
    for role,pin in pins.items():
        path=folder/(role+'.tar')
        if not path.exists():
            with path.open('xb') as out:
                subprocess.run(['docker','image','save',pin],stdout=out,check=True,timeout=360)
    assert (here/'compose.yaml').read_text().count('image: sha256:')==4
    assert all('image: '+pin in (here/'compose.yaml').read_text() for k,pin in pins.items() if k!='candidate')
    assert pins['candidate'] in (here/'managed.yaml').read_text()
    for name,path in inputs.items():
        assert path.resolve()==path and path.is_file(),name
        if name.startswith('images/'):check_image(path,pins[path.stem])
    import runpy
    store=folder/'store';record=runpy.run_path(str(here/'publish.py'))['publish'](store,pins['candidate'])
    for name in ['index.json',record['sha256']+'.tar.gz']:inputs['store/'+name]=store/name
    del inputs['images/candidate.tar']
    hashes={}
    for n,p in inputs.items():
        with p.open('rb') as f:hashes[n]=digest(f)
    assert hashes['windows/'+exe]=='0c88f398eb026451f5f079e871ce66637a3138f1213bf3ce636cfaeb36c1348b'
    assert hashes['bin/node-install']=='fdea9b61010c9e93e48c280c0cb33901dcf90f36988e2895e5832d4ffa023b29'
    assert hashes['bin/de-node-rc51']=='4278623736d5489a8c665dd55152ea4fb6accebcf0a056bb6ec4eef02271950a'
    assert hashes['bin/runtime-edge']=='3bd73dc6f91a861218e16106eb9048d7f3920090070695afeb348c57e27f99fa'
    assert hashes['bin/de-bootstrap']=='d326a05090bad3035cd7b51c2d042467a4de3c0956176ecc209a986b558030b0'
    assert hashes['bin/node-check']=='0b9c6ce6d532ac5b40113b2071961a3f747b94a75452f93ef8f66ad2d39b9fb7'
    manifest=''.join(f'{v}  {n}\n' for n,v in sorted(hashes.items()))
    with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
        for n,p in sorted(inputs.items()):z.write(p,n)
        z.writestr('SHA256SUMS',manifest)
    with zipfile.ZipFile(dest) as z:
        assert sorted(z.namelist())==sorted([*inputs,'SHA256SUMS']) and z.read('SHA256SUMS')==manifest.encode()
        for n,v in hashes.items():
            with z.open(n) as f:assert digest(f)==v,n
    with dest.open('rb') as f:print('PASS closed set',len(inputs)+1,'bytes',dest.stat().st_size,'SHA256',digest(f))

if __name__=='__main__':
    if not __debug__:raise SystemExit('do not run optimized')
    build(dist/'WeyAi-DE-2.0.0-rc.5.1-qa-r2.zip')