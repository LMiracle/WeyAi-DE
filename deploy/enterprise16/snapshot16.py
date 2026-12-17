"""Cold local volume transfer. Caller must stop writers and protect the manifest."""
import argparse
import hashlib
import json
import os
import shutil
import tarfile
from pathlib import Path, PurePosixPath


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def manifest(path):
    return path.with_name(path.name + '.json')


def pack(src, out, volume, version):
    src = src.resolve(strict=True)
    if not src.is_dir() or not any(src.iterdir()) or src in out.resolve().parents:
        raise ValueError('INVALID_SOURCE')
    if manifest(out).exists():
        raise ValueError('ALREADY_EXISTS')
    with out.open('xb') as f, tarfile.open(fileobj=f, mode='w', dereference=False) as tar:
        for path in sorted(src.rglob('*')):
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                raise ValueError('UNSUPPORTED_ENTRY')
            info = tar.gettarinfo(str(path), arcname=path.relative_to(src).as_posix())
            if info.isdir():
                tar.addfile(info)
            elif info.isfile():
                with path.open('rb') as data:
                    tar.addfile(info, data)
            else:
                raise ValueError('UNSUPPORTED_ENTRY')
    with manifest(out).open('x', encoding='utf8') as f:
        json.dump(dict(volume=volume, version=version, sha256=digest(out)), f)


def restore(src, dest, volume, version):
    meta = json.loads(manifest(src).read_text(encoding='utf8'))
    if meta != dict(volume=volume, version=version, sha256=digest(src)):
        raise ValueError('WRONG_VOLUME_VERSION_OR_DIGEST')
    if dest.is_symlink() or (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))):
        raise ValueError('NONEMPTY_TARGET')
    with tarfile.open(src, 'r:') as tar:
        entries = tar.getmembers()
        for item in entries:
            name = PurePosixPath(item.name)
            if (not name.parts or name.is_absolute() or '..' in name.parts or ':' in item.name
                    or '\\' in item.name or not (item.isdir() or item.isfile())):
                raise ValueError('INVALID_ENTRY')
        dest.mkdir(exist_ok=True)
        for item in entries:
            path = dest / item.name
            if item.isdir():
                path.mkdir()
            else:
                stream = tar.extractfile(item)
                if stream is None:
                    raise ValueError('MISSING_DATA')
                with stream as data, path.open('xb') as f:
                    shutil.copyfileobj(data, f)
        for item in reversed(entries):
            path = dest / item.name
            if hasattr(os, 'geteuid') and os.geteuid() == 0:
                os.chown(path, item.uid, item.gid)
            path.chmod(item.mode & 0o777)


ROLES=('server','im','worker1','worker2')


def pack_set(source,backup):
    if any(backup.iterdir()):raise ValueError('NONEMPTY_BACKUP')
    index={}
    for role in ROLES:
        folder=source/role
        stat=folder.stat()
        archive=backup/(role+'.tar')
        pack(folder,archive,role,'v1.6')
        index[role]=dict(sha256=digest(archive),uid=stat.st_uid,gid=stat.st_gid,mode=stat.st_mode&0o777)
    with (backup/'complete.json').open('x') as f:json.dump(index,f,sort_keys=True)


def restore_set(backup,target):
    index=json.loads((backup/'complete.json').read_bytes())
    if set(index)!=set(ROLES):raise ValueError('INCOMPLETE_SET')
    for role in ROLES:
        dest=target/role
        if dest.is_symlink() or any(dest.iterdir()):raise ValueError('NONEMPTY_TARGET')
        archive=backup/(role+'.tar')
        expected=dict(sha256=index[role]['sha256'],volume=role,version='v1.6')
        if digest(archive)!=expected['sha256'] or json.loads(manifest(archive).read_bytes())!=expected:
            raise ValueError('INVALID_SET')
    for role in ROLES:
        dest=target/role;meta=index[role]
        restore(backup/(role+'.tar'),dest,role,'v1.6')
        if hasattr(os,'geteuid') and os.geteuid()==0:
            os.chown(dest,meta['uid'],meta['gid']);dest.chmod(meta['mode'])


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['pack', 'restore'])
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('volume')
    parser.add_argument('version')
    args = parser.parse_args()
    (pack if args.action == 'pack' else restore)(args.source, args.target, args.volume, args.version)
