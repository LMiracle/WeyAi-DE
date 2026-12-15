"""Prepare permissions and immutable inputs on this lab's volumes only."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

sys.path.insert(0, '/lab')
from transport import PINS, SERVER_UID, SEAT_GID, SEAT_UID, TARGET, require

T05 = 'd5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44'
REGISTRATION = '4192f106ed972e9ad07037edfe8d96b3cc4c7760abe2a0c941ab6a3930206dc0'


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def immutable(name, destination, pin=None, mode=0o444):
    src = Path('/input') / name
    dst = Path(destination) / name
    require(stat.S_ISREG(src.lstat().st_mode), 'LAB_INPUT_TYPE')
    expected = pin or digest(src)
    if os.path.lexists(dst):
        require(digest(src) == expected and stat.S_ISREG(dst.lstat().st_mode) and
                stat.S_IMODE(dst.stat().st_mode) == mode and digest(dst) == expected, 'LAB_INPUT_DRIFT')
        return
    h = hashlib.sha256()
    with src.open('rb') as stream, tempfile.NamedTemporaryFile(dir=destination) as tmp:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
            tmp.write(chunk)
        require(h.hexdigest() == expected, 'LAB_INPUT_DRIFT')
        tmp.flush()
        os.fsync(tmp.fileno())
        os.chmod(tmp.name, mode)
        os.link(tmp.name, dst)  # no replacement even if another process races


def main():
    require(os.getuid() == 0, 'LAB_INIT_USER')
    os.umask(0o077)
    for directory, uid, mode in (('/seat', SEAT_UID, 0o700), ('/state', SERVER_UID, 0o700),
                                 ('/channel', SEAT_UID, 0o750)):
        os.chmod(directory, mode)
        os.chown(directory, uid, SEAT_GID)
    os.chmod('/catalog', 0o750)
    os.chown('/catalog', 0, SEAT_GID)
    os.chmod('/trusted', 0o755)
    for name, pin in (('runtime.zip', PINS['runtime_sha256']), ('employee.zip', PINS['employee_sha256']),
                      ('t05.sqlite', T05)):
        immutable(name, '/catalog', pin, mode=0o444)
    require(json.loads(Path('/input/registration.json').read_bytes()) == TARGET, 'LAB_TARGET')
    for name, pin in (('registration.json', REGISTRATION), ('runtime.der', PINS['runtime_root']),
                      ('employee.der', PINS['employee_root']), ('receiver.py', None),
                      ('install.py', None), ('employee_release.py', None)):
        immutable(name, '/trusted', pin)
    print(json.dumps({'catalog_copies_verified': True, 'target': TARGET}, sort_keys=True))


if __name__ == '__main__':
    main()
