"""Offline, no-root builder for the group membership pilot. No hooks, enrollment or source-tree walk."""
import argparse,hashlib,json,os,subprocess,tempfile
from pathlib import Path,PurePosixPath
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
NAME='weyai-de-group-console';VERSION='0.1.0~pilot1-2';DEB=f'{NAME}_{VERSION}_amd64.deb';DOC='usr/share/doc/'+NAME+'/'
CONTROL=f"""Package: {NAME}
Version: {VERSION}
Architecture: amd64
Section: admin
Priority: optional
Maintainer: WeyAi-DE Packaging <packaging@example.invalid>
Depends: python3 (>= 3.11), python3-cryptography, bubblewrap (>= 0.9.0), util-linux
Description: WeyAi-DE isolated single-seat membership console pilot
 Data-only installation of the trusted seat supervisor, reader and console.
 No maintainer scripts, services, accounts, credentials or tenant data.
"""

def unique(items):
    result=dict(items)
    if len(result)!=len(items):raise ValueError('DUPLICATE_DESTINATION')
    return result

def build(outdir):
    target=outdir/DEB
    if target.exists() or target.is_symlink():raise FileExistsError('OUTPUT_EXISTS')
    entries=json.loads((HERE/'payload.json').read_bytes(),object_pairs_hook=unique);files={}
    for dest,relative in entries.items():
        d=PurePosixPath(dest);src=ROOT/relative
        if (d.as_posix()!=dest or d.is_absolute() or '..' in d.parts or
            not dest.startswith(('usr/lib/weyai-de/tenant-service/','usr/lib/weyai-de/tenant-console/',DOC)) or
            src!=src.resolve(strict=True) or not src.is_relative_to(ROOT) or not src.is_file()):raise ValueError('INVENTORY_PATH')
        files[dest]=src.read_bytes()
    files[DOC+'payload.sha256']=''.join(hashlib.sha256(v).hexdigest()+'  '+n+'\n' for n,v in sorted(files.items())).encode()
    meta={'control':CONTROL.encode(),'md5sums':''.join(hashlib.md5(v,usedforsecurity=False).hexdigest()+'  '+n+'\n' for n,v in sorted(files.items())).encode()}
    with tempfile.TemporaryDirectory(prefix='weyde-group-deb-') as temp:
        root=Path(temp)/'pkg';archive=Path(temp)/DEB
        for n,raw in (files|{'DEBIAN/'+k:v for k,v in meta.items()}).items():
            p=root/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw);p.chmod(0o644)
        for p in [root,*root.rglob('*')]:
            if p.is_dir():p.chmod(0o755)
            os.utime(p,(1,1))
        subprocess.run(['/usr/bin/dpkg-deb','--root-owner-group','--threads-max=1','-Zxz','-z6','--build',str(root),str(archive)],env={'PATH':'/usr/bin:/bin','LC_ALL':'C','SOURCE_DATE_EPOCH':'1'},stdout=subprocess.DEVNULL,timeout=45,check=True)
        data=archive.read_bytes();outdir.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    return target,hashlib.sha256(data).hexdigest()
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('outdir',type=Path);args=parser.parse_args();path,pin=build(args.outdir);print(pin,path.name)
