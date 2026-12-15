"""Build only the three pilot-validated transport files and the operator note."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
NAME = 'weyai-de-im-link'
VERSION = '0.1.0~pilot1-1'
ARCHIVE = f'{NAME}_{VERSION}_amd64.deb'
# Reviewed against the private systemd activation receipt, not inferred from the newly built package.
PINS = {
    'im_link.py': ('opt/weyai-de/service/im_link.py', '20afb35402b7a265809e5bcf4fb41f2f4408f26c9486f4c08fc0c16f809762ab'),
    NAME+'.socket': ('usr/lib/systemd/system/'+NAME+'.socket', '69e8432ad200a3c29bf25d0dfc8e2d36fa3d51f8cb3657b9298b22615fc7ceb6'),
    NAME+'.service': ('usr/lib/systemd/system/'+NAME+'.service', '20e1e1a8bbfc360ef638576ad1e499210e5bd36f2e34f25c6888af19b5d0ff1c'),
}
CONTROL = f'''Package: {NAME}
Version: {VERSION}
Architecture: amd64
Section: admin
Priority: optional
Maintainer: WeyAi-DE Packaging <packaging@example.invalid>
Depends: weyai-de-worker-host (= 0.1.0~pilot1-1), python3 (>= 3.11), systemd (>= 252)
Description: Opt-in enterprise IM transport for a single WeyAi-DE pilot seat
 Socket-activated, pinned TLS transport. No configuration, credentials,
 installation hooks, automatic enablement or namespace provisioning.
'''

def build(directory):
    files = {}
    for name, (dest, sha) in PINS.items():
        data = (HERE.parent/name).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError('UNREVIEWED_PAYLOAD: '+name)
        files[dest] = data
    files['usr/share/doc/'+NAME+'/README.md'] = (HERE/'ADMIN.md').read_bytes()
    directory.mkdir(parents=True,exist_ok=True)
    out = directory/ARCHIVE
    if out.exists() or out.is_symlink(): raise FileExistsError('OUTPUT_EXISTS')
    with tempfile.TemporaryDirectory(prefix='im-link-pkg-') as t:
        root = Path(t)/'root'; ctrl = root/'DEBIAN'; ctrl.mkdir(parents=True)
        sums=[]
        for dest, data in sorted(files.items()):
            p=root/dest;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
            sums.append(hashlib.md5(data,usedforsecurity=False).hexdigest()+'  '+dest+'\n')
        (ctrl/'md5sums').write_text(''.join(sums),encoding='ascii');(ctrl/'control').write_text(CONTROL,encoding='ascii')
        for p in (root,*root.rglob('*')):
            p.chmod(0o755 if p.is_dir() else 0o644);os.utime(p,(1,1))
        archive=Path(t)/ARCHIVE
        subprocess.run(['/usr/bin/dpkg-deb','--root-owner-group','--threads-max=1','-Zxz','-z6','--build',root,archive],env={'PATH':'/usr/bin:/bin','LC_ALL':'C','SOURCE_DATE_EPOCH':'1'},stdout=subprocess.DEVNULL,check=True)
        data=archive.read_bytes()
        with out.open('xb') as f:
            f.write(data);f.flush();os.fsync(f.fileno())
    return hashlib.sha256(data).hexdigest()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output_directory',type=Path);a=parser.parse_args();print(build(a.output_directory),ARCHIVE)
