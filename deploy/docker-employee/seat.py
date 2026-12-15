"""Fixed in-image employee transport. No path, command, or endpoint from the caller."""
import ctypes
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import struct
import sys
import time
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parent))  # fixed image path; Python -I skips the script directory
import tenant_profile_receiver as profile
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

UID = GID = 65534
BOOT = Path('/boot-data')
SIGNED = Path('/signed')
CONTROL = Path('/control')
STATE = Path('/state')
JOURNAL = CONTROL / 'lifecycle.json'
USED = CONTROL / 'consumed.json'
BASE = SIGNED / 'profiles'
TARGET = {'tenant', 'workspace', 'employee', 'host', 'instance'}
REQUEST = {'op', 'target', 'revision', 'digest'}
BOOT_KEYS = {'target', 'revision', 'digest', 'public', 'computer', 'room', 'device_token', 'im_base', 'model_base'}
IM_BASE = 'http://127.0.0.1:18443'
MODEL_BASE = 'http://127.0.0.1:18444/v1'
need, enc, sha, hex64, ident = profile.need, profile.enc, profile.sha, profile.hex64, profile.valid_id


def unique(items):
    out = dict(items)
    need(len(out) == len(items), 'FORMAT')
    return out


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique)


def root_dir(p, mode=None):
    s = p.lstat()
    need(stat.S_ISDIR(s.st_mode) and p.resolve(strict=True) == p and s.st_uid == 0 and
         not s.st_mode & 0o022 and (mode is None or stat.S_IMODE(s.st_mode) == mode), 'PRIVATE_DIRECTORY')


def owned_dir(p):
    s = p.lstat()
    need(stat.S_ISDIR(s.st_mode) and p.resolve(strict=True) == p and s.st_uid == UID and
         s.st_gid == GID and stat.S_IMODE(s.st_mode) == 0o700, 'PRIVATE_DIRECTORY')


def private_read(p, *, limit=8192):
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        s = os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid == 0 and s.st_nlink == 1 and
             stat.S_IMODE(s.st_mode) == 0o600 and 0 < s.st_size <= limit, 'PRIVATE_FILE')
        raw = f.read(limit + 1)
    need(len(raw) <= limit, 'SIZE')
    return raw


def scope(data):
    t = data['target']
    need(type(t) is dict and set(t) == TARGET and all(ident(v) for v in t.values()) and
         type(data['revision']) is int and 0 < data['revision'] < 2**53 and hex64(data['digest']), 'TARGET_MISMATCH')
    return {k: data[k] for k in ('target', 'revision', 'digest')}


def validate_boot(b):
    need(type(b) is dict and set(b) == BOOT_KEYS, 'BOOT_BINDING')
    scope(b)
    need(hex64(b['public']) and all(ident(b[k]) for k in ('computer', 'room')) and
         type(b['device_token']) is str and re.fullmatch(r'[!-~]{1,2048}', b['device_token']) and
         b['im_base'] == IM_BASE and b['model_base'] == MODEL_BASE, 'BOOT_BINDING')
    return b


def boot(req=None):
    root_dir(BOOT)
    need(os.statvfs(BOOT).f_flag & os.ST_RDONLY and {p.name for p in BOOT.iterdir()} == {'boot.json'}, 'BOOT_BINDING')
    b = validate_boot(decode(private_read(BOOT / 'boot.json')))
    if req is not None:
        need(scope(req) == scope(b), 'BOOT_BINDING')
    return b


def put_new(p, data):
    with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'wb') as f:
        f.write(enc(data)); f.flush(); os.fsync(f.fileno())
    profile.syncdir(p.parent)


def save_journal(value):
    import tempfile
    with tempfile.NamedTemporaryFile(dir=CONTROL, prefix='.lifecycle-', delete=False) as f:
        path = Path(f.name)
        try:
            f.write(enc(value)); f.flush(); os.fsync(f.fileno())
            os.replace(path, JOURNAL)
            profile.syncdir(CONTROL)
        finally:
            path.unlink(missing_ok=True)


def drop():
    os.setgroups([]); os.setgid(GID); os.setuid(UID)
    need(ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) == 0, 'PRIVATE_PROCESS')  # PR_SET_DUMPABLE
    need(os.getuid() == os.geteuid() == UID and os.getgid() == GID, 'NONROOT_REQUIRED')


def slot(b):
    t = b['target']
    return BASE / sha(enc([t['tenant'], t['employee']]))


def installed(b):
    owned_dir(BASE); owned_dir(slot(b))
    s = slot(b) / 'registration.sqlite'
    st = s.lstat()
    need(stat.S_ISREG(st.st_mode) and st.st_uid == UID and st.st_nlink == 1 and not st.st_mode & 0o077, 'TARGET_DRIFT')
    reg = dict(scope(b), public=b['public'])
    with closing(sqlite3.connect(s.as_uri() + '?mode=ro', uri=True)) as db:
        row = db.execute('SELECT reg,active FROM seat WHERE id=1').fetchone()
        need(row == (enc(reg).decode(), b['digest']), 'TARGET_NOT_ACTIVE')
    return profile.readback(slot(b), reg)


def verify_installed(b):
    # Fork leaves the durable control and boot handles inaccessible to receiver UID.
    pid = os.fork()
    if pid == 0:
        try:
            drop(); installed(b)
        except BaseException:
            os._exit(2)
        os._exit(0)
    need(os.waitpid(pid, 0)[1] == 0, 'TARGET_NOT_ACTIVE')


def verify_ticket(req, b):
    want = {k: b[k] for k in ('target', 'revision', 'digest', 'computer', 'room')}
    t, sig = req.get('ticket'), req.get('signature')
    need(type(t) is dict and set(t) == set(want) | {'format', 'request_id', 'expires'} and
         all(enc(t[k]) == enc(v) for k, v in want.items()) and t['format'] == 'de-activate/1' and
         type(t['request_id']) is str and re.fullmatch('[a-f0-9]{32}', t['request_id']) and
         type(t['expires']) is int, 'ACTIVATION_BINDING')
    need(type(sig) is str and re.fullmatch('[a-f0-9]{128}', sig), 'ACTIVATION_SIGNATURE')
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(b['public'])).verify(bytes.fromhex(sig), enc(t))
    except InvalidSignature:
        raise ValueError('ACTIVATION_SIGNATURE') from None
    return sha(enc([t, sig]))


def status(b):
    root_dir(CONTROL)
    try:
        j = decode(private_read(JOURNAL))
    except FileNotFoundError:
        return None
    need(type(j) is dict and j.get('binding') == scope(b) and
         j.get('boot_pin') == sha(enc(b)) and j.get('phase') in ('pending', 'armed', 'requested'), 'ACTIVATION_RECONCILE')
    return j


def public_journal(j):
    return {k: j[k] for k in ('generation', 'relay_at', 'container_id', 'started_at', 'phase', 'old_id') if k in j} if j else {}


def journal(req, b):
    j = status(b)
    op, gen = req['op'], req.get('generation')
    if op == 'status':
        return public_journal(j)
    if op == 'claim_activate':
        ticket_pin = verify_ticket(req, b)
        verify_installed(b)
        if j is not None:
            need(j['phase'] == 'requested' and not j.get('old_id') and j['ticket_pin'] == ticket_pin and
                 j.get('relay_at') == req['relay_at'], 'ACTIVATION_RECONCILE')
            return public_journal(j)
        now = time.time()
        need(now < req['ticket']['expires'] <= now + 90, 'ACTIVATION_EXPIRED')
        j = dict(binding=scope(b), boot_pin=sha(enc(b)), phase='pending', generation=gen,
                 relay_at=req['relay_at'], ticket_pin=ticket_pin, old_id=None)
    elif op == 'claim_replace':
        verify_installed(b)
        need(j and j['phase'] == 'requested' and j['container_id'] == req['old_id'] and
             j['started_at'] == req['started_at'] and j['relay_at'] == req['relay_at'], 'DOCKER_REPLACE_RECONCILE')
        j = dict(binding=j['binding'], boot_pin=j['boot_pin'], phase='pending', generation=gen,
                 relay_at=j['relay_at'], ticket_pin=j['ticket_pin'], old_id=req['old_id'])
    elif op == 'arm':
        need(j and j['phase'] == 'pending' and j['generation'] == gen and hex64(req['container_id']), 'ACTIVATION_RECONCILE')
        j.update(phase='armed', container_id=req['container_id'])
    elif op == 'complete':
        need(j and j['phase'] == 'armed' and j['generation'] == gen and j['container_id'] == req['container_id'], 'ACTIVATION_RECONCILE')
        for _ in range(40):
            try:
                if decode(private_read(USED)) == dict(container_id=j['container_id'], generation=gen):
                    break
            except FileNotFoundError:
                pass
            time.sleep(.1)
        else:
            raise ValueError('ACTIVATION_RECONCILE')
        j.update(phase='requested', started_at=req['started_at'])
    else:
        raise ValueError('FORMAT')
    if op in ('claim_activate', 'claim_replace'):
        need(type(gen) is str and re.fullmatch('[a-f0-9]{32}', gen), 'FORMAT')
        if op == 'claim_replace':
            # The old permit can no longer be consumed once the pending phase is durable.
            save_journal(j)
            USED.unlink()
            profile.syncdir(CONTROL)
            return public_journal(j)
    save_journal(j)
    return public_journal(j)


def init():
    for d in (SIGNED, STATE, CONTROL):
        root_dir(d)
    for d in (BASE, STATE / 'worker'):
        try:
            d.mkdir(mode=0o700)
        except FileExistsError:
            owned_dir(d)
        else:
            os.chown(d, UID, GID, follow_symlinks=False)
            profile.syncdir(d.parent)
            owned_dir(d)


def receive(mode, req):
    if mode in ('provision-pair', 'pair_approve', 'pair', 'pair_status', 'pair_ready'):
        from seat_pairing import run
        return run(mode, req)
    if mode in ('init_unpaired', 'authorize_unpaired'):
        root_dir(BOOT)
        need(os.statvfs(BOOT).f_flag & os.ST_RDONLY and not list(BOOT.iterdir()), 'PAIR_APPROVAL')
        fixed = scope(req)
        if mode == 'init_unpaired':
            need(set(req) == set(fixed), 'FORMAT')
            init()
            return {'initialized': True}
        need(set(req) == REQUEST | {'public'} and req['op'] == 'authorize' and hex64(req['public']), 'FORMAT')
        drop(); owned_dir(BASE)
        return profile.main(req, BASE)
    if mode == 'provision':
        root_dir(BOOT)
        b = validate_boot(req)
        need(not list(BOOT.iterdir()), 'BOOT_EXISTS')
        put_new(BOOT / 'boot.json', b)
        return {'provisioned': True}
    b = boot(req)
    if mode == 'boot_check':
        return {k: b[k] for k in ('public', 'computer', 'room')}
    if mode == 'init':
        init()
        return {'initialized': True}
    if mode == 'journal':
        return journal(req, b)
    if mode == 'receiver':
        if req['op'] == 'authorize':
            need(req.get('public') == b['public'], 'BOOT_BINDING')
        drop(); owned_dir(BASE)
        if req['op'] == 'inspect':
            return installed(b)
        return profile.main(req, BASE)
    raise ValueError('FORMAT')


def launch(gen):
    b = boot()
    j = status(b)
    need(j and j['phase'] == 'armed' and j['generation'] == gen and hex64(j['container_id']), 'ACTIVATION_RECONCILE')
    need({n for _, n in socket.if_nameindex()} == {'lo'}, 'PRIVATE_SEAT_REQUIRED')
    s = slot(b)
    # Check the mount point, not a descendant owned by the seat (root deliberately lacks DAC_OVERRIDE).
    need(os.statvfs(SIGNED).f_flag & os.ST_RDONLY, 'TARGET_DRIFT')
    verify_installed(b)
    put_new(USED, dict(container_id=j['container_id'], generation=gen))
    drop()
    import tenant_worker
    tenant_worker.SLOT = s
    tenant_worker.STATE = STATE / 'worker'
    os.chdir(tenant_worker.STATE)
    tenant_worker.serve(b)


def presence(req):
    unknown = {'im_online': None}
    try:
        need(os.geteuid() == UID, 'NONROOT_REQUIRED')
        scope(req)
        d = STATE / 'worker'
        owned_dir(d)
        p = d / 'online.sock'
        s = p.lstat()
        need(stat.S_ISSOCK(s.st_mode) and s.st_uid == UID and stat.S_IMODE(s.st_mode) == 0o600, 'STATUS_PATH')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(4)
            client.connect(str(p))
            pid, uid, gid = struct.unpack('3i', client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            need(pid > 0 and uid == UID and gid == GID, 'STATUS_PEER')
            with client.makefile('rb') as reader:
                raw = reader.readline(2049)
        need(0 < len(raw) <= 2048 and raw.endswith(b'\n'), 'STATUS_FORMAT')
        v = decode(raw)
        expected = {k: req['target'][k] for k in ('tenant', 'workspace', 'employee')}
        expected.update(revision=req['revision'], digest=req['digest'], heartbeat=True,
                        room=req['room'], computer=req['computer'])
        need(enc(v) == enc(expected), 'STATUS_BINDING')
        return dict(expected, im_online=True)
    except Exception:
        return unknown


if __name__ == '__main__':
    sys.modules['seat'] = sys.modules[__name__]  # fixed in-image pairing module shares the same seat primitives
    os.umask(0o077)
    try:
        mode = sys.argv[1]
        if mode == 'launch':
            need(len(sys.argv) == 3, 'ACTIVATION_RECONCILE')
            launch(sys.argv[2])
        else:
            need(len(sys.argv) == 2, 'FORMAT')
            raw = sys.stdin.buffer.read(256001)
            need(len(raw) <= 256000, 'SIZE')
            req = decode(raw)
            need(type(req) is dict, 'FORMAT')
            result = presence(req) if mode == 'presence' else receive(mode, req)
            print(enc(result).decode())
    except Exception as exc:
        code = str(exc)
        print(json.dumps({'error': code if type(exc) is ValueError and re.fullmatch('[A-Z_]{3,48}', code) else 'DOCKER_SEAT_UNAVAILABLE'}), flush=True)
        sys.exit(2)
