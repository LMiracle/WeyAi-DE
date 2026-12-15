"""Issue/install a QA companion for ONE pinned v1 runtime. Linux, Python stdlib + OpenSSL 3.
Callers supply the trust anchor separately and own the input/output directories exclusively.
Neither command imports application sources, runs archive members or uses general ZIP extraction.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import zipfile

RUNTIME = '46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b'
V1_MANIFEST = 'cddf6209418dc7a5fa35ca55f81419ca8348fd576fe328772de8fc7015b65d63'
RUNTIME_BYTES = 185330208
TARGET = dict(tenant='A', employee='A-sales', host='A-test-linux', instance='inst-sales-01', im='fixture-im-sales')
APP = ('employee.py', 'engine.py')
META = ('manifest.json', 'manifest.sig')
MEMBERS = META + APP
SOURCE_LIMIT = 2 * 1024 * 1024
LIMITS = dict(zip(MEMBERS, (8192, 64, SOURCE_LIMIT, SOURCE_LIMIT)))
ZIP_LIMIT = sum(LIMITS.values()) + 2048
DER_PREFIX = bytes.fromhex('302a300506032b6570032100')  # RFC 8410 Ed25519 SPKI


class Refused(Exception):
    pass


def require(condition, code):
    if not condition:
        raise Refused(code)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stream_digest(stream, size, code):
    h = hashlib.sha256()
    remaining = size
    while remaining:
        block = stream.read(min(1024 * 1024, remaining))
        require(block, code)
        h.update(block)
        remaining -= len(block)
    require(not stream.read(1), code)
    return h.hexdigest()


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


@contextlib.contextmanager
def regular(path, limit, code):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise Refused(code) from None
    with os.fdopen(fd, 'rb') as f:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= limit, code)
        yield f, st.st_size


def read(path, limit, code):
    with regular(path, limit, code) as (f, size):
        data = f.read(size + 1)
        require(len(data) == size, code)
        return data


def directory(path, code):
    require(not path.is_symlink() and path.is_dir(), code)


def runtime(path):
    # Pin the whole envelope BEFORE using any v1 member name or policy.
    with regular(path, RUNTIME_BYTES, 'RUNTIME_PIN') as (f, size):
        require(size == RUNTIME_BYTES and stream_digest(f, size, 'RUNTIME_PIN') == RUNTIME, 'RUNTIME_PIN')
        f.seek(0)
        with zipfile.ZipFile(f) as z:
            raw = z.read('manifest.json')
            require(digest(raw) == V1_MANIFEST, 'V1_PIN')
            m = json.loads(raw)
            require(m['target'] == TARGET, 'V1_TARGET')
            sizes = {n: z.getinfo(n).file_size for n in m['files']}
            return raw, z.read('manifest.sig'), m['files'], sizes


def check_active(active, frozen):
    raw, sig, pins, sizes = frozen
    directory(active, 'ACTIVE_MANIFEST')
    require(read(active / META[0], 16384, 'ACTIVE_MANIFEST') == raw, 'ACTIVE_MANIFEST')
    require(read(active / META[1], 64, 'ACTIVE_SIGNATURE') == sig, 'ACTIVE_SIGNATURE')
    # Names come only from the independently pinned v1 manifest, never from employee.zip.
    expected = {}
    for name in (*pins, *META):
        parent = active
        for component in Path(name).parts:
            expected.setdefault(parent, set()).add(component)
            parent = parent / component
    for parent, children in expected.items():
        directory(parent, 'ACTIVE_MEMBERS')
        with os.scandir(parent) as scan:
            seen = set()
            for entry in scan:
                require(entry.name in children and not entry.is_symlink(), 'ACTIVE_MEMBERS')
                seen.add(entry.name)
            require(seen == children, 'ACTIVE_MEMBERS')
    for n, pin in pins.items():
        with regular(active / n, sizes[n], 'ACTIVE_PAYLOAD') as (f, size):
            require(size == sizes[n] and stream_digest(f, size, 'ACTIVE_PAYLOAD') == pin, 'ACTIVE_PAYLOAD')


def manifest(files):
    return dict(format='de-employee-companion/1', runtime_sha256=RUNTIME,
                runtime_manifest_sha256=V1_MANIFEST, target=TARGET, modelRef='A-sales/chat',
                files={n: digest(files[n]) for n in APP})


def archive(values):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w', compression=zipfile.ZIP_STORED, allowZip64=False) as z:
        for n in MEMBERS:
            i = zipfile.ZipInfo(n, (1980, 1, 1, 0, 0, 0))
            i.create_system = 3
            i.external_attr = (stat.S_IFREG | 0o444) << 16
            z.writestr(i, values[n])
    return b.getvalue()


def openssl(tmp, code, *args):
    r = subprocess.run(['/usr/bin/openssl', *args], cwd=tmp,
                       env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'OPENSSL_CONF': '/dev/null'},
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    require(r.returncode == 0, code)


def check_der(der):
    require(len(der) == 44 and der.startswith(DER_PREFIX), 'SIGNATURE')


def issue(pkg, source, output):
    runtime(pkg)
    directory(source, 'SOURCE')
    files = {n: read(source / n, SOURCE_LIMIT, 'SOURCE') for n in APP}
    m = manifest(files)
    raw = canon(m)
    # Disposable private key inside this private temp dir only. Never write it to output.
    with tempfile.TemporaryDirectory(prefix='employee-sign-') as tmp:
        d = Path(tmp)
        (d / 'msg').write_bytes(raw)
        openssl(d, 'SIGNING', 'genpkey', '-algorithm', 'ED25519', '-out', 'private.pem')
        openssl(d, 'SIGNING', 'pkey', '-in', 'private.pem', '-pubout', '-outform', 'DER', '-out', 'public.der')
        openssl(d, 'SIGNING', 'pkeyutl', '-sign', '-rawin', '-inkey', 'private.pem', '-in', 'msg', '-out', 'sig')
        der = read(d / 'public.der', 44, 'SIGNING'); check_der(der)
        signature = read(d / 'sig', 64, 'SIGNING')
        require(len(signature) == 64, 'SIGNING')
    blob = archive(dict(files, **{'manifest.json': raw, 'manifest.sig': signature}))
    output.mkdir(exist_ok=True, mode=0o700)
    directory(output, 'OUTPUT')
    # Single writer: stage complete files, never replace a previous issuance, publish ZIP last.
    for n in ('root.der', 'employee.zip'):
        require(not os.path.lexists(output / n), 'OUTPUT_EXISTS')
    with tempfile.TemporaryDirectory(dir=output, prefix='.issue-') as stage:
        d = Path(stage)
        for n, data in [('root.der', der), ('employee.zip', blob)]:
            (d / n).write_bytes(data)
        (d / 'root.der').rename(output / 'root.der')
        try:
            (d / 'employee.zip').rename(output / 'employee.zip')
        except OSError:
            (output / 'root.der').unlink()
            raise
    return dict(employee_sha256=digest(blob), root_sha256=digest(der), manifest_sha256=digest(raw), **m)


def authenticate(pkg, root):
    der = read(root, 44, 'SIGNATURE'); check_der(der)
    blob = read(pkg, ZIP_LIMIT, 'MEMBERS')
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        entries = z.infolist()
        require(len(entries) == len(MEMBERS) and set(z.namelist()) == set(MEMBERS), 'MEMBERS')
        for i in entries:
            require(i.filename == i.orig_filename and i.compress_type == zipfile.ZIP_STORED and not i.flag_bits
                    and stat.S_ISREG(i.external_attr >> 16) and 0 < i.file_size == i.compress_size <= LIMITS[i.filename], 'MEMBERS')
        values = {n: z.read(n) for n in MEMBERS}
    # Reject hidden prefix/trailer, alternate headers, extras, comments and noncanonical order as well.
    require(archive(values) == blob, 'MEMBERS')
    raw, signature = (values[n] for n in META)
    require(len(signature) == 64, 'SIGNATURE')
    with tempfile.TemporaryDirectory(prefix='employee-verify-') as tmp:
        d = Path(tmp)
        for name, data in [('pub.der', der), ('msg', raw), ('sig', signature)]:
            (d / name).write_bytes(data)
        openssl(d, 'SIGNATURE', 'pkeyutl', '-verify', '-rawin', '-pubin', '-keyform', 'DER', '-inkey', 'pub.der', '-in', 'msg', '-sigfile', 'sig')
    signed = json.loads(raw)
    expected = manifest(values)
    require(isinstance(signed, dict) and canon(signed) == raw and 'files' in signed, 'FORMAT')
    require(dict(signed, files=expected['files']) == expected, 'BINDING')
    require(signed['files'] == expected['files'], 'PAYLOAD')
    return values, dict(employee_sha256=digest(blob), root_sha256=digest(der), manifest_sha256=digest(raw), **expected)


def install(pkg, app_pkg, root, seat):
    frozen = runtime(pkg)
    require(socket.gethostname() == TARGET['host'], 'HOST')
    directory(seat, 'SEAT')
    require(not os.path.lexists(seat / 'app'), 'APP_EXISTS')
    values, receipt = authenticate(app_pkg, root)
    check_active(seat / 'active', frozen)
    # Fresh app only: no upgrade, no merging with an existing tree, no writes to active.
    stage = Path(tempfile.mkdtemp(dir=seat, prefix='.employee-stage-'))
    try:
        for n in MEMBERS:
            with (stage / n).open('xb') as f:
                f.write(values[n])
            (stage / n).chmod(0o444)
        stage.chmod(0o755)
        stage.rename(seat / 'app')  # same filesystem, one atomic visibility point
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return dict(installed=list(APP), **receipt)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    cmd = p.add_subparsers(dest='cmd', required=True)
    for name, fields in [('issue', ('runtime_zip', 'app_source_dir', 'output_dir')),
                         ('install', ('runtime_zip', 'employee_zip', 'trusted_root_der', 'seat'))]:
        sub = cmd.add_parser(name)
        for field in fields:
            sub.add_argument(field, type=Path)
    a = p.parse_args()
    try:
        result = (issue(a.runtime_zip, a.app_source_dir, a.output_dir) if a.cmd == 'issue' else
                  install(a.runtime_zip, a.employee_zip, a.trusted_root_der, a.seat))
    except (Refused, OSError, ValueError, KeyError, TypeError, RecursionError, RuntimeError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
        print(json.dumps(dict(error=str(e) if isinstance(e, Refused) else 'INVALID_INPUT')))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
