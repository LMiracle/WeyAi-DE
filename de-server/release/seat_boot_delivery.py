"""One registered, exclusively mounted OFFLINE Linux image. No remote shell or guest code.
The trusted composition root supplies all paths and enrollment. Never mount a live guest.
This is a separate release/approval from the employee's existing signed release.
"""
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import zipfile

from ledger import Ledger, Refused, canon, key, need

UNIT = 'usr/lib/systemd/system/'
W = 'weyai-de-worker.service'
S = 'weyai-de-im-link.socket'
L = 'weyai-de-im-link.service'
P = 'weyai-de-seat-network.service'
DROP = '.d/20-seat-network.conf'
# Fixed independently from the controller input: accepted cold-boot modules and base units.
PAYLOAD = {
    'prepare.py': ('usr/libexec/weyai-de-seat/prepare.py', '3715a0f0746d2c208213ecf5dc4e4b7dd300c57afb6ebd40bd9c2f6016dbced5', 0o755),
    P: (UNIT+P, '320c8a5c2d33b5242e4c9b5f33b2ba8a0a09d5cb07695177c7f8d93d050848da', 0o644),
    'worker.conf': (UNIT+W+DROP, '28a77ad8438fa582cb5bc3106e5ada4e0621f44e273caaec6883333b401c99bd', 0o644),
    'socket.conf': (UNIT+S+DROP, 'ff956059662a8b3c202dfb48a18e5219e73abec503f139f369d67c9dace7c5a4', 0o644),
    'link.conf': (UNIT+L+DROP, 'ff956059662a8b3c202dfb48a18e5219e73abec503f139f369d67c9dace7c5a4', 0o644),
}
BASE_UNITS = {UNIT+W: '9de89b5d6efc15e9be344df4a72eaaea7b635a905405b6cf461808b76de3ba53',
              UNIT+S: '69e8432ad200a3c29bf25d0dfc8e2d36fa3d51f8cb3657b9298b22615fc7ceb6',
              UNIT+L: '20e1e1a8bbfc360ef638576ad1e499210e5bd36f2e34f25c6888af19b5d0ff1c'}
ENABLE = {'etc/systemd/system/multi-user.target.wants/'+W: '/'+UNIT+W,
          'etc/systemd/system/sockets.target.wants/'+S: '/'+UNIT+S}
MAX_ZIP = 65536
APP_ID = 0x57425331


def sha(data): return hashlib.sha256(data).hexdigest()


def read_bundle(path):
    """Only the bytes examined here can be written. ZIP names never select a destination."""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        st = os.fstat(f.fileno()); need(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= MAX_ZIP, 'BUNDLE_SIZE')
        blob = f.read(MAX_ZIP+1); need(len(blob) == st.st_size, 'BUNDLE_CHANGED')
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            members = z.infolist()
            need(len(members) == len(PAYLOAD) and {m.filename for m in members} == set(PAYLOAD), 'BUNDLE_MEMBERS')
            files = {}
            for m in members:
                need(m.compress_type == zipfile.ZIP_STORED and not m.flag_bits & 1 and 0 < m.file_size == m.compress_size <= 16384 and stat.S_IFMT(m.external_attr >> 16) in (0, stat.S_IFREG), 'BUNDLE_ENTRY')
                raw = z.read(m); need(sha(raw) == PAYLOAD[m.filename][1], 'BUNDLE_PAYLOAD'); files[m.filename] = raw
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError):
        raise Refused('INVALID_BUNDLE') from None
    return sha(blob), files


def mount_id(fd):
    for line in Path('/proc/self/fdinfo', str(fd)).read_text().splitlines():
        if line.startswith('mnt_id:'): return int(line.split(':')[1])
    raise Refused('MOUNT_ID')


class Image:
    """Paths below root come solely from the constant policy. Pin every opened ancestor."""
    def __init__(self, fd):
        self.fd = fd; self.mount = mount_id(fd)
        self.protected(fd, stat.S_ISDIR)
        s = os.fstat(fd); need(s.st_dev != os.stat('/').st_dev, 'OFFLINE_VOLUME_REQUIRED')

    def protected(self, fd, kind):
        s = os.fstat(fd)
        need(kind(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o022 and mount_id(fd) == self.mount, 'UNSAFE_IMAGE_PATH')
        return s

    @contextmanager
    def parent(self, path, *, create=False):
        parts = path.split('/'); fd = os.dup(self.fd)
        try:
            for name in parts[:-1]:
                if create:
                    try: os.mkdir(name, 0o755, dir_fd=fd); os.fsync(fd)
                    except FileExistsError: pass
                child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=fd)
                os.close(fd); fd = child; self.protected(fd, stat.S_ISDIR)
            yield fd, parts[-1]
        finally: os.close(fd)

    def read(self, path, limit=32768, mode=None):
        with self.parent(path) as (directory, leaf):
            obj = os.open(leaf, os.O_PATH | os.O_NOFOLLOW, dir_fd=directory)
            try:
                s = self.protected(obj, stat.S_ISREG)
                need(s.st_nlink == 1 and 0 < s.st_size <= limit and (mode is None or (stat.S_IMODE(s.st_mode) == mode and s.st_gid == 0)), 'IMAGE_FILE')
                with open('/proc/self/fd/'+str(obj),'rb') as f: data = f.read(limit+1)
                need(len(data) == s.st_size, 'IMAGE_FILE_SIZE'); return data
            finally: os.close(obj)

    def absent(self, path):
        try:
            with self.parent(path) as (directory, leaf): os.stat(leaf, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError: return True
        return False

    def match(self, body):
        need(self.absent('run/systemd/private') and self.absent('run/systemd/system'), 'IMAGE_IS_LIVE')
        need(self.read('etc/machine-id',64).decode().strip() == body['machine_id'], 'WRONG_MACHINE')
        grant = json.loads(self.read('etc/weyai-de/approval.json',4096,0o600))
        need(grant == {'release':body['base_release'],'target':body['target'],'binding':body['binding']}, 'BASE_APPROVAL')
        raw = self.read('var/lib/weyai-de-host/current/release.json'); need(sha(raw) == body['base_release'], 'BASE_DIGEST')
        base = json.loads(raw); need(isinstance(base,dict) and base.get('format') == 'de-release/1' and base.get('target') == body['target'] and base.get('binding') == body['binding'], 'BASE_TARGET')
        for name, digest in BASE_UNITS.items(): need(sha(self.read(name,mode=0o644)) == digest, 'BASE_UNIT_DRIFT')
        for prefix in ('etc/systemd/system/', 'run/systemd/system/', 'usr/local/lib/systemd/system/'):
            for unit in (P,W,S,L):
                need(self.absent(prefix+unit) and self.absent(prefix+unit+'.d'), 'UNIT_OVERRIDE')

    def enable_status(self, unit):
        # systemctl cannot chase absolute unit links under a procfs magic-link root.
        # Use the canonical path only for the read-only query; all writes stay fd-relative.
        path = os.readlink('/proc/self/fd/'+str(self.fd)); pinned = os.fstat(self.fd)
        need(os.path.isabs(path) and os.path.samestat(pinned,os.stat(path,follow_symlinks=False)),'IMAGE_REPLACED')
        p = subprocess.run(['/usr/bin/systemctl', '--root='+path, 'is-enabled',unit],
                           capture_output=True, timeout=8,
                           env={'PATH':'/usr/bin:/bin','LC_ALL':'C','SYSTEMD_OFFLINE':'1'},stdin=subprocess.DEVNULL)
        need(os.path.samestat(pinned,os.stat(path,follow_symlinks=False)),'IMAGE_REPLACED')
        state = p.stdout.strip(); need((p.returncode,state) in ((0,b'enabled'),(1,b'disabled')), 'ENABLEMENT_UNKNOWN')
        return state.decode('ascii')

    def preflight(self):
        for path in [*(v[0] for v in PAYLOAD.values()), *ENABLE]: need(self.absent(path),'PREEXISTING_OUTPUT')
        need(all(self.enable_status(u) == 'disabled' for u in (W,S)), 'ALREADY_ENABLED')

    def install(self, files):
        # O_EXCL prevents overwriting operator files. An interrupted write remains pending;
        # a repeated request never completes, deletes, or overwrites a partial installation.
        for name, (path, _, mode) in PAYLOAD.items():
            with self.parent(path, create=True) as (directory, leaf):
                fd = os.open(leaf, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600, dir_fd=directory)
                with os.fdopen(fd,'wb') as f:
                    f.write(files[name]); f.flush(); os.fchmod(fd,mode); os.fsync(fd)
                os.fsync(directory)
        for path, target in ENABLE.items():
            with self.parent(path, create=True) as (directory, leaf):
                os.symlink(target,leaf,dir_fd=directory); os.fsync(directory)

    def inspect(self, body, digest):
        self.match(body); actual = {}
        for path, pin, mode in PAYLOAD.values():
            found = sha(self.read(path,mode=mode)); need(found == pin,'INSTALLED_DRIFT'); actual['/'+path]=found
        links = {}
        for path, dest in ENABLE.items():
            with self.parent(path) as (directory, leaf):
                link = os.stat(leaf,dir_fd=directory,follow_symlinks=False)
                need(stat.S_ISLNK(link.st_mode) and link.st_uid == link.st_gid == 0 and os.readlink(leaf,dir_fd=directory)==dest,'ENABLE_LINK_DRIFT')
                links['/'+path]=dest
        enabled = {u:self.enable_status(u) for u in (W,S)}; need(all(v=='enabled' for v in enabled.values()),'NOT_ENABLED')
        return dict(release=digest,base_release=body['base_release'],machine_id=body['machine_id'],target=body['target'],archive_sha256=body['archive_sha256'],files=actual,links=links,enabled=enabled,im_online=None)


class BootLedger(Ledger):
    def __init__(self, path):
        # A different ledger, never reuse/overwrite an employee-release approval.
        with sqlite3.connect(path) as db:
            db.execute('BEGIN IMMEDIATE'); app,=db.execute('PRAGMA application_id').fetchone()
            if app==0:
                need(not db.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone(),'WRONG_LEDGER');db.execute(f'PRAGMA application_id={APP_ID}')
            else: need(app==APP_ID,'WRONG_LEDGER')
        super().__init__(path)

    def record_files(self,p,e,d,facts):
        with self.tx() as db:
            r=self._row(db,p,e,'deployer',d); need(r['approver'] and r['phase'] in ('pending_reconcile','boot_files_verified'),'NOT_DISPATCHED')
            raw=canon(facts)
            if r['phase']=='boot_files_verified': need(r['facts']==raw,'RECEIPT_DRIFT'); return
            db.execute("UPDATE heads SET phase='boot_files_verified',facts=? WHERE org=? AND employee=?",(raw,p.org,e));self.log(db,(p.org,e),d,p.actor,'boot_files_verified')


class BootDelivery:
    def __init__(self, db_path, root_path, archive_path, target, binding, machine_id, base_digest):
        need(re.fullmatch('[0-9a-f]{32}',machine_id) and machine_id!='0'*32 and re.fullmatch('[0-9a-f]{64}',base_digest),'REGISTRATION')
        self.root=Path(root_path); self.archive=Path(archive_path)
        need(self.root.is_absolute() and self.root.resolve(strict=True)==self.root,'ROOT_REGISTRATION')
        archive_sha,_=read_bundle(self.archive)
        with self.image() as image:
            st=os.fstat(image.fd);self.volume=(st.st_dev,st.st_ino,image.mount)
        self.ledger=BootLedger(db_path); self.ledger.enroll(target,binding)
        body=dict(format='de-offline-boot-files/1',machine_id=machine_id,base_release=base_digest,binding=binding,target=target,
                  archive_sha256=archive_sha,files={'/'+p:{'sha256':h,'mode':format(m,'04o')} for p,h,m in PAYLOAD.values()},enable_on_boot=[W,S])
        self.ledger.stage(body);self.release_key=key(body)

    @contextmanager
    def image(self):
        fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            image=Image(fd);st=os.fstat(fd)
            if hasattr(self,'volume'): need(self.volume==(st.st_dev,st.st_ino,image.mount),'IMAGE_REPLACED')
            yield image
        finally: os.close(fd)

    def action(self,p,e,op,digest):
        view=self.ledger.view(p,e)
        if op=='review': return view
        need(op in ('approve','deploy'),'NOT_FOUND'); need(p.role==('publisher' if op=='approve' else 'deployer'),'FORBIDDEN')
        need(isinstance(digest,str) and digest==view['digest']==self.release_key,'STALE')
        if op=='deploy': need(view['approved_by'],'NOT_APPROVED')
        try:
            body=view['release']; archive,files=read_bundle(self.archive);need(archive==body['archive_sha256'],'ARCHIVE_DRIFT')
            with self.image() as image:
                image.match(body)
                if op=='approve': self.ledger.approve(p,e,digest)
                else:
                    if self.ledger.reserve(p,e,digest)=='send':
                        image.preflight();image.install(files)
                    facts=image.inspect(body,digest); self.ledger.record_files(p,e,digest,facts)
        except (OSError,UnicodeError,json.JSONDecodeError,subprocess.TimeoutExpired) as ex:
            raise Refused('IMAGE_OR_CATALOG_UNAVAILABLE') from ex
        return self.ledger.view(p,e)


def boot_api(delivery,resolve_principal):
    """Dedicated private listener; never replace the normal employee release API."""
    from control import local_api
    return local_api(delivery,resolve_principal)
