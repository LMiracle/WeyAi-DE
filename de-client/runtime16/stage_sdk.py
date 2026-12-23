"""Import a pinned SDK without looking up a sibling source tree. Python 3.11+."""
import argparse,hashlib,json,shutil,tarfile,tempfile,zipfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
SDK=json.loads((HERE/'sdk.lock.json').read_bytes())
RUNTIME=json.loads((HERE/'runtime.lock.json').read_bytes())


def check_manifest(manifest,names):
    if SDK['schema']!=1 or manifest!=dict(schema=1,runtime=RUNTIME,files=SDK['files']):raise ValueError('SDK_CONTRACT')
    if sorted(names)!=sorted(['manifest.json',*SDK['files']]):raise ValueError('SDK_CONTENTS')


def verify(root):
    paths=list(root.rglob('*'))
    if any(p.is_symlink() or p.resolve()!=p.absolute() for p in paths):raise ValueError('SDK_LINK')
    if {p.relative_to(root).as_posix() for p in paths if p.is_file()}!=set(SDK['files']):raise ValueError('SDK_CONTENTS')
    for name,pin in SDK['files'].items():
        with (root/name).open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=pin:raise ValueError('SDK_COMPONENT '+name)
    if SDK['files']['runtime.tar.gz']!=RUNTIME['sha256']:raise ValueError('RUNTIME_DIGEST')
    with tarfile.open(root/'runtime.tar.gz') as tar:
        stream=tar.extractfile('runtime.json')
        if stream is None or json.load(stream)!={k:v for k,v in RUNTIME.items() if k!='sha256'}:raise ValueError('RUNTIME_LOCK')


def stage(archive,dest):
    if dest.exists() or dest.is_symlink():raise FileExistsError(dest)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with archive.open('rb') as f,tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        if hashlib.file_digest(f,'sha256').hexdigest()!=SDK['sha256']:raise ValueError('SDK_DIGEST')
        root=Path(folder).resolve()/'stage'
        with zipfile.ZipFile(f) as z:
            check_manifest(json.loads(z.read('manifest.json')),z.namelist())
            for name in SDK['files']:
                path=root/name
                if not path.resolve().is_relative_to(root):raise ValueError('SDK_PATH')
                path.parent.mkdir(parents=True,exist_ok=True)
                with z.open(name) as src,path.open('xb') as out:shutil.copyfileobj(src,out,1<<20)
        verify(root);root.rename(dest)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',nargs='?',type=Path)
    parser.add_argument('--dest',type=Path,default=HERE.parents[1]/'dist/sdk')
    args=parser.parse_args()
    if args.archive:stage(args.archive,args.dest)
    else:verify(args.dest)
    print('PASS SDK',RUNTIME['engine'],RUNTIME['platform'],len(SDK['files']))
