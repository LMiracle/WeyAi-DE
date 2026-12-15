"""Reproducibly build the fixed WeyAi-DE pilot host package. No downloads, keys or installation."""
import argparse, hashlib, os, subprocess, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
VERSION='0.1.0~pilot1-1'
NAME='weyai-de-worker-host'
DEB=f'{NAME}_{VERSION}_amd64.deb'
PAYLOAD={
    'opt/weyai-de/service/resident.py': (HERE.parent/'resident.py',0o644),
    'usr/lib/systemd/system/weyai-de-worker.service': (HERE.parent/'weyai-de-worker.service',0o644),
    'usr/lib/sysusers.d/weyai-de-worker.conf': (HERE/'weyai-de-worker.conf',0o644),
    'usr/libexec/weyai-de-host/publish.py': (HERE/'publish.py',0o644),
    'usr/share/doc/weyai-de-worker-host/README.md': (HERE/'ADMIN.md',0o644),
}
CONTROL=f'''Package: {NAME}
Version: {VERSION}
Architecture: amd64
Section: admin
Priority: optional
Maintainer: WeyAi-DE Packaging <packaging@example.invalid>
Depends: python3 (>= 3.11), systemd (>= 252), openssl (>= 3.0), util-linux
Description: WeyAi-DE single-seat worker host (operator-installed pilot)
 Service identity, startup unit and fixed release verification. No employee
 credentials, model credentials, deployment key or runtime bundle included.
'''

def build(output):
    if output.exists() or output.is_symlink():raise FileExistsError('OUTPUT_EXISTS')
    output.parent.mkdir(parents=True,exist_ok=True)
    # Keep staging on the Linux filesystem to avoid source-machine permission or timestamp inheritance.
    with tempfile.TemporaryDirectory(prefix='de-host-build-') as tmp:
        root=Path(tmp)/'pkg';ctrl=root/'DEBIAN';ctrl.mkdir(parents=True);md5=[]
        for dest,(src,mode) in sorted(PAYLOAD.items()):
            data=src.read_bytes().replace(b'\r\n',b'\n');p=root/dest;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);p.chmod(mode)
            md5.append(hashlib.md5(data,usedforsecurity=False).hexdigest()+'  '+dest+'\n')
        for key in ('preinst','postinst'):
            p=ctrl/key;p.write_bytes((HERE/key).read_bytes().replace(b'\r\n',b'\n'));p.chmod(0o755)
        (ctrl/'control').write_text(CONTROL,encoding='ascii');(ctrl/'md5sums').write_text(''.join(md5),encoding='ascii')
        for n in ('opt/weyai-de/running','var/lib/weyai-de-host','etc/weyai-de'):(root/n).mkdir(parents=True,exist_ok=True)
        for p in [root,*root.rglob('*')]:
            if p.is_dir():p.chmod(0o700 if p in (root/'etc/weyai-de',root/'var/lib/weyai-de-host') else 0o755)
            elif p.name in ('control','md5sums'):p.chmod(0o644)
            os.utime(p,(1,1))
        archive=Path(tmp)/DEB
        subprocess.run(['/usr/bin/dpkg-deb','--root-owner-group','--threads-max=1','-Zxz','-z6','--build',str(root),str(archive)],env={'PATH':'/usr/bin:/bin','LC_ALL':'C','SOURCE_DATE_EPOCH':'1'},stdout=subprocess.DEVNULL,check=True)
        data=archive.read_bytes()
        with output.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    return hashlib.sha256(data).hexdigest()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output_directory',type=Path);args=parser.parse_args();p=args.output_directory/DEB
    print(build(p),p.name)
