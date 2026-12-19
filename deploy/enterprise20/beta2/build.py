"""Build a closed-set beta rehearsal archive. No .env, site secrets, runtime volumes or staging tree."""
from pathlib import Path
import hashlib,json,zipfile,tarfile,sys,os,stat
here=Path(__file__).resolve().parent
root=here.parents[2];dist=root/'dist'
pins=json.loads((here/'images.json').read_bytes())
assert set(pins)=={'server','member','im','worker'}
exe='WeyAi-IM-Setup-2.0.0-beta.2.exe'
inputs={n:here/n for n in ['stack.sh','compose.yaml','images.json','README.md']}
inputs.update({'bin/'+n:dist/'node20'/n for n in ['node-install','de-node-n2','runtime-edge','de-bootstrap']})
inputs.update({'windows/'+exe:dist/'beta2/verified'/exe,'licenses/Cumora.txt':dist/'beta2/LICENSE','licenses/MemOS.txt':dist/'dsh16/memory/LICENSE-MemOS.txt','licenses/NOTICES.txt':dist/'dsh16/memory/NOTICES.txt','de-node.service':here.parent/'de-node.service','runtime.lock.json':root/'de-client/runtime16/runtime.lock.json','upstream.lock.json':root/'de-im/upstream.lock.json'})
inputs.update({'images/'+k+'.tar':dist/'offline-beta2'/(k+'.tar') for k in pins})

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
    for name,path in inputs.items():
        assert path.resolve()==path and path.is_file(),name
        if name.startswith('images/'):check_image(path,pins[path.stem])
    hashes={}
    for n,p in inputs.items():
        with p.open('rb') as f:hashes[n]=digest(f)
    assert hashes['windows/'+exe]=='78750dae0e6d9702c3218dfd51045680875810dc2d181042c5158c4fb142e9f4'
    assert hashes['bin/node-install']=='fdea9b61010c9e93e48c280c0cb33901dcf90f36988e2895e5832d4ffa023b29'
    assert hashes['bin/de-node-n2']=='74301cbbe8b0d8b9d557d9171621b823e854757a58f00ab0c909b3301008fbeb'
    assert hashes['bin/runtime-edge']=='3bd73dc6f91a861218e16106eb9048d7f3920090070695afeb348c57e27f99fa'
    assert hashes['bin/de-bootstrap']=='21debd0b9010558222eed93d39ba2d129a8ff8aa2398e22a4171a3b353c87380'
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
    build(dist/'WeyAi-DE-2.0.0-beta.2-qa.zip')
