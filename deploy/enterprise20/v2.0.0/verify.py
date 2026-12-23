"""Offline verification only. No deployment, login, signing or network requests."""
import hashlib,json,runpy,subprocess,sys,zipfile
from pathlib import Path

def sha(stream):
    h=hashlib.sha256()
    for block in iter(lambda:stream.read(1<<20),b''):h.update(block)
    return h.hexdigest()

def check(source,dist):
    spec=json.loads(Path(__file__).with_name('freeze.json').read_bytes())
    assert spec['status']=='FEATURE_FREEZE' and spec['releaseApproved'] is False
    def git(*args):return subprocess.check_output(['git',*args],cwd=source).decode().strip()
    assert git('write-tree')==spec['sourceTree'],'source index changed'
    git('diff','--quiet');git('diff','--cached','--check',spec['baseCommit'])
    assert not git('ls-files','--others','--exclude-standard'),'unexpected files in source checkout'
    with (dist/spec['archive']).open('rb') as raw:
        assert sha(raw)==spec['sha256'],'archive drift'
        with zipfile.ZipFile(raw) as z:
            sums={n:v for v,n in (line.split('  ',1) for line in z.read('SHA256SUMS').decode().splitlines())}
            assert len(sums)==24 and len(z.namelist())==25 and set(z.namelist())==set(sums)|{'SHA256SUMS'}
            for name,digest in sums.items():
                with z.open(name) as f:assert sha(f)==digest,name
            assert json.loads(z.read('images.json'))==spec['images']
            assert sums['bin/de-node-rc6']==spec['node']
            assert sums['windows/WeyAi-IM-Setup-2.0.0-rc.7.exe']==spec['installer']
            catalog=json.loads(z.read('store/index.json'));pin=spec['images']['candidate']
            release=catalog[pin];name='store/'+release['sha256']+'.tar.gz'
            assert sums[name]==release['sha256'] and z.getinfo(name).file_size==release['size']
            assert spec['baseline'].encode() in z.read('managed.yaml') and pin.encode() in z.read('managed.yaml')
            for name in ('runtime.lock.json','upstream.lock.json'):
                folder='de-im' if name.startswith('upstream') else 'de-client/runtime16'
                assert json.loads(z.read(name))==json.loads((source/folder/name).read_bytes())
    qa=dist/'rc7';tools=source/'qa/validation/node20'
    with (qa/'WeyAi-IM-RC7-Windows-QA-r2.zip').open('rb') as f:assert sha(f)==spec['windowsKit']
    for name,digest in spec['evidence'].items():
        with (qa/name).open('rb') as f:assert sha(f)==digest,name
    hour=runpy.run_path(str(tools/'stability_receipt7.py'))['audit'](qa/'derc4723af5d209f7f.jsonl',3600)
    dual=runpy.run_path(str(tools/'rotation_receipt7.py'))['summary'](qa/'bundle1/dual/result.log')
    assert dual['archive']==spec['sha256'] and dual['unique']==10
    print(json.dumps(dict(status='FREEZE_VERIFIED',tree=spec['sourceTree'],files=len(sums)+1,receipts=len(spec['evidence']),steady=hour['summary'],dual=dual['unique'],releaseApproved=False)))

if __name__=='__main__':
    if not __debug__:raise SystemExit('assertions required')
    check(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
