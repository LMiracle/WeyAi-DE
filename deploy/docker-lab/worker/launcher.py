"""Root-only startup shim; resident/DSH execute as nobody with no retained boot fd."""
import fcntl
import json
import os
import socket
import stat

UID = GID = 65534
STATE = '/var/lib/weyai-de-worker'
PY = '/usr/bin/python3'
RESIDENT = '/opt/weyai-de/service/resident.py'
KEYS = {'release', 'computer', 'device_token', 'im_base', 'model_base'}


def need(ok, code):
    if not ok:
        raise ValueError(code)


def boot_frame():
    parent = os.open('/run/wey-boot', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open('boot.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, 'rb', closefd=True) as source:
            s = os.fstat(source.fileno())
            need(stat.S_ISREG(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o077
                 and s.st_nlink == 1 and 0 < s.st_size <= 8192, 'BOOT_PERMISSIONS')
            raw = source.read(8193)
            need(len(raw) <= 8192, 'BOOT_SIZE')
    finally:
        os.close(parent)
    try:
        boot = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError('BOOT_FRAME') from None
    need(type(boot) is dict and set(boot) == KEYS and all(type(x) is str for x in boot.values()), 'BOOT_FRAME')
    need(boot['im_base'] == 'http://127.0.0.1:18443' and boot['model_base'] == 'http://127.0.0.1:18444/v1', 'BOOT_ROUTE')
    return json.dumps(boot, separators=(',', ':'), ensure_ascii=False).encode() + b'\n'


def launch():
    need(os.geteuid() == 0 and socket.gethostname() == 'A-test-linux'
         and {n for _, n in socket.if_nameindex()} == {'lo'}, 'WORKER_NAMESPACE')
    frame = boot_frame()
    read, write = os.pipe2(os.O_CLOEXEC)
    need(len(frame) <= min(fcntl.fcntl(write, fcntl.F_GETPIPE_SZ), 8192), 'BOOT_SIZE')
    need(os.write(write, frame) == len(frame), 'BOOT_WRITE')
    os.close(write)
    os.dup2(read, 0, inheritable=True)
    os.close(read)
    os.setgroups([])
    os.setgid(GID)
    os.setuid(UID)
    os.umask(0o077)
    os.chdir(STATE)
    with open('/dev/null', 'wb') as sink:
        os.dup2(sink.fileno(), 2)
    os.execve(PY, [PY, '-IB', RESIDENT], {'HOME': STATE, 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})


if __name__ == '__main__':
    try:
        launch()
    except (OSError, ValueError, UnicodeError) as ex:
        codes = {'WORKER_NAMESPACE', 'BOOT_PERMISSIONS', 'BOOT_FRAME', 'BOOT_ROUTE', 'BOOT_SIZE', 'BOOT_WRITE'}
        code = str(ex) if type(ex) is ValueError and str(ex) in codes else 'BOOT_UNAVAILABLE'
        print(json.dumps(dict(event='launcher_stopped', code=code)), flush=True)
        raise SystemExit(2) from None
