"""Export only the hash-pinned offline Ed25519 dependency from the build cache."""
import hashlib
from pathlib import Path
import sys
import tarfile

PIN = '0031d60d95751005900e5c66190161d3ab467bafadcaa785b246711e4fad54c5'
if __name__ == '__main__':
    root = Path('/usr/local/lib/python3.12/dist-packages')
    files = sorted({p.relative_to(root).as_posix() for pattern in
                    ('cryptography/**/*', 'cffi/**/*', '_cffi_backend*.so') for p in root.glob(pattern)
                    if p.is_file() and '__pycache__' not in p.parts})
    entries = {}
    h = hashlib.sha256()
    for name in files:
        p = root / name
        if p.resolve() != p:
            raise SystemExit('DEPENDENCY_SYMLINK')
        entries[name] = p.read_bytes()
        h.update(name.encode() + b'\0' + hashlib.sha256(entries[name]).digest())
    if h.hexdigest() != PIN:
        raise SystemExit('OFFLINE_DEPENDENCY_PIN')
    import io
    with tarfile.open(fileobj=sys.stdout.buffer, mode='w|') as tar:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o444
            tar.addfile(info, io.BytesIO(data))
