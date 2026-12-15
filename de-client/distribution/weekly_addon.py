"""Standalone A03 weekly add-on; Linux, Python stdlib and /usr/bin/openssl 3.

Issue from a trusted checkout. Install as root in a trusted, caller-owned tree
using independently provisioned approval inputs and an Ed25519 public key.
Neither API reads or writes legacy releases or executes any package member.
"""
import contextlib
import ctypes
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile
import zipfile


_FORMAT = 'de-weekly-addon/1'
_CAPABILITY = 'read_weekly_sales'
_TARGET_FIELDS = ('tenant', 'employee', 'host', 'instance', 'im')
_SOURCES = {
    'weekly_engine.py': ('weekly-addon', 'weekly_engine.py'),
    'weekly_resident.py': ('weekly-addon', 'weekly_resident.py'),
    'dsh.mjs': ('tools', 'weekly-sales', 'dsh.mjs'),
    'core.mjs': ('tools', 'weekly-sales', 'core.mjs'),
    'aggregate.mjs': ('tools', 'weekly-sales', 'aggregate.mjs'),
}
_META = ('manifest.json', 'manifest.sig')
_MEMBERS = (*_META, *_SOURCES)
_SOURCE_LIMIT = 2 * 1024 * 1024 - 1  # Match weekly_resident's strict size bound.
_LIMITS = dict.fromkeys(_SOURCES, _SOURCE_LIMIT) | {'manifest.json': 8192, 'manifest.sig': 64}
_CENTRAL_SIZE = sum(46 + len(name) for name in _MEMBERS)  # No extra fields or comments.
_LOCAL_SIZE = sum(30 + len(name) for name in _MEMBERS)
_END = struct.Struct('<4s4H2IH')  # End of central directory, no ZIP64/comments.
_ZIP_LIMIT = sum(_LIMITS.values()) + _CENTRAL_SIZE + _LOCAL_SIZE + _END.size
_DER_PREFIX = bytes.fromhex('302a300506032b6570032100')  # RFC 8410 Ed25519 SPKI.


class Refused(ValueError):
    """An input, approval, or filesystem policy check failed (stable code in str)."""


def _require(ok, code):
    if not ok:
        raise Refused(code)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _validate_sha(value, code):
    _require(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value), code)


def _binding(base_release, target):
    _validate_sha(base_release, 'BASE_RELEASE')
    _require(isinstance(target, dict) and set(target) == set(_TARGET_FIELDS), 'TARGET')
    snapshot = {field: target[field] for field in _TARGET_FIELDS}
    _require(all(isinstance(v, str) and 0 < len(v) <= 128 and v.isprintable()
                 for v in snapshot.values()), 'TARGET')
    return dict(format=_FORMAT, base_release=base_release, target=snapshot,
                capability=_CAPABILITY)


def _canon(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode('ascii')


@contextlib.contextmanager
def _directory(path, code, *, dir_fd=None):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
    except OSError:
        raise Refused(code) from None
    try:
        yield fd
    finally:
        os.close(fd)


def _read(path, limit, code, *, dir_fd=None, installed=False):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
        with os.fdopen(fd, 'rb') as f:
            st = os.fstat(fd)
            _require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= limit, code)
            if installed:
                _require((st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) == (0, 0, 0o444), code)
            data = f.read(st.st_size + 1)
            _require(len(data) == st.st_size, code)
            return data
    except OSError:
        raise Refused(code) from None


def _source_files(repo):
    files = {}
    with _directory(repo, 'SOURCE') as root, _directory('de-client', 'SOURCE', dir_fd=root) as client:
        for name, (*parents, leaf) in _SOURCES.items():
            with contextlib.ExitStack() as opened:
                fd = client
                for parent in parents:
                    fd = opened.enter_context(_directory(parent, 'SOURCE', dir_fd=fd))
                files[name] = _read(leaf, _SOURCE_LIMIT, 'SOURCE', dir_fd=fd)
    return files


def _file_shas(values):
    return {name: _sha(values[name]) for name in _SOURCES}


def _encode_zip(values):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_STORED, allowZip64=False) as z:
        for name in _MEMBERS:
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o444) << 16
            z.writestr(entry, values[name])
    return buffer.getvalue()


def _decode_zip(blob):
    _require(len(blob) >= _END.size, 'MEMBERS')
    end = len(blob) - _END.size
    # Bound the central directory before ZipFile allocates entries from untrusted bytes.
    count = len(_MEMBERS)
    _require(_END.unpack_from(blob, end) ==
             (b'PK\x05\x06', 0, 0, count, count, _CENTRAL_SIZE, end - _CENTRAL_SIZE, 0), 'MEMBERS')
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            entries = z.infolist()
            _require(tuple(i.filename for i in entries) == _MEMBERS, 'MEMBERS')
            for i in entries:
                _require(i.filename == i.orig_filename and i.compress_type == zipfile.ZIP_STORED
                         and not i.flag_bits and stat.S_ISREG(i.external_attr >> 16)
                         and 0 < i.file_size == i.compress_size <= _LIMITS[i.filename], 'MEMBERS')
            values = {i.filename: z.read(i) for i in entries}
    except (zipfile.BadZipFile, UnicodeError, struct.error, NotImplementedError, ValueError) as e:
        if isinstance(e, Refused):
            raise
        raise Refused('MEMBERS') from None
    # Enforce the complete flat envelope, including local headers, flags, extras and ordering.
    _require(_encode_zip(values) == blob, 'MEMBERS')
    return values


def _openssl(tmp, code, *args):
    try:
        proc = subprocess.run(['/usr/bin/openssl', *args], cwd=tmp, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                              env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'OPENSSL_CONF': '/dev/null'})
    except (OSError, subprocess.SubprocessError):
        raise Refused(code) from None
    _require(proc.returncode == 0, code)


def _check_der(der, code):
    _require(len(der) == 44 and der.startswith(_DER_PREFIX), code)


def _sign(raw):
    # Only the disposable key inside this isolated 0700 directory can sign.
    with tempfile.TemporaryDirectory(prefix='weekly-sign-') as dirname:
        tmp = Path(dirname)
        (tmp / 'msg').write_bytes(raw)
        _openssl(tmp, 'SIGNING', 'genpkey', '-algorithm', 'ED25519', '-out', 'private.pem')
        _openssl(tmp, 'SIGNING', 'pkey', '-in', 'private.pem', '-pubout', '-outform', 'DER', '-out', 'root.der')
        _openssl(tmp, 'SIGNING', 'pkeyutl', '-sign', '-rawin', '-inkey', 'private.pem', '-in', 'msg', '-out', 'sig')
        der = _read(tmp / 'root.der', 44, 'SIGNING')
        sig = _read(tmp / 'sig', 64, 'SIGNING')
    _check_der(der, 'SIGNING')
    _require(len(sig) == 64, 'SIGNING')
    return der, sig


def _verify_signature(raw, sig, root_der):
    der = _read(root_der, 44, 'SIGNATURE')
    _check_der(der, 'SIGNATURE')
    _require(len(sig) == 64, 'SIGNATURE')
    with tempfile.TemporaryDirectory(prefix='weekly-verify-') as dirname:
        tmp = Path(dirname)
        for name, data in [('root.der', der), ('msg', raw), ('sig', sig)]:
            (tmp / name).write_bytes(data)
        _openssl(tmp, 'SIGNATURE', 'pkeyutl', '-verify', '-rawin', '-pubin', '-keyform', 'DER',
                 '-inkey', 'root.der', '-in', 'msg', '-sigfile', 'sig')


def _verify_manifest(raw, binding, shas):
    try:
        signed = json.loads(raw)
        canonical = _canon(signed)
    except (ValueError, RecursionError):
        raise Refused('FORMAT') from None
    _require(isinstance(signed, dict) and canonical == raw and 'files' in signed, 'FORMAT')
    signed_files = signed.pop('files')
    _require(signed == binding, 'BINDING')
    _require(signed_files == shas, 'PAYLOAD')


def _receipt(addon_sha256, binding, shas):
    return dict(addon_sha256=addon_sha256, base_release=binding['base_release'], files=shas)


def issue(repo: Path, out: Path, base_release: str, target: dict) -> dict:
    """Issue weekly.zip and a separate root.der in a trusted output directory."""
    binding = _binding(base_release, target)
    values = _source_files(repo)
    shas = _file_shas(values)
    raw = _canon(dict(binding, files=shas))
    _require(len(raw) <= _LIMITS['manifest.json'], 'FORMAT')
    out.mkdir(mode=0o700, exist_ok=True)
    with _directory(out, 'OUTPUT'):
        root = out / 'root.der'
        package = out / 'weekly.zip'
        _require(not os.path.lexists(root) and not os.path.lexists(package), 'OUTPUT_EXISTS')
        der, sig = _sign(raw)
        values.update(dict(zip(_META, (raw, sig))))
        blob = _encode_zip(values)
        with tempfile.TemporaryDirectory(dir=out, prefix='.weekly-issue-') as dirname:
            stage = Path(dirname)
            (stage / root.name).write_bytes(der)
            (stage / package.name).write_bytes(blob)
            # Publish the ZIP last, with no replacement of either existing name.
            try:
                os.link(stage / root.name, root)
                try:
                    os.link(stage / package.name, package)
                except OSError:
                    root.unlink()
                    raise
            except FileExistsError:
                raise Refused('OUTPUT_EXISTS') from None
    return dict(_receipt(_sha(blob), binding, shas), root_sha256=_sha(der))


def _publish(stage, dest):
    # A plain POSIX rename can replace an empty directory that appeared after preflight.
    # Never fall back to it when Linux no-replace rename is unavailable.
    try:
        renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError:
        raise Refused('ATOMIC_INSTALL_UNAVAILABLE') from None
    renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    renameat2.restype = ctypes.c_int
    at_fdcwd, rename_noreplace = -100, 1
    if renameat2(at_fdcwd, os.fsencode(stage), at_fdcwd, os.fsencode(dest), rename_noreplace) != 0:
        code = ctypes.get_errno()
        if code in (errno.EEXIST, errno.ENOTEMPTY):
            raise Refused('DEST_EXISTS')
        if code in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.EXDEV):
            raise Refused('ATOMIC_INSTALL_UNAVAILABLE')
        raise OSError(code, os.strerror(code), dest)


def _readback(directory, values):
    code = 'READBACK'
    with _directory(directory, code) as fd:
        st = os.fstat(fd)
        _require((st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) == (0, 0, 0o755), code)
        _require(set(os.listdir(fd)) == set(_MEMBERS), code)
        for name in _MEMBERS:
            _require(_read(name, _LIMITS[name], code, dir_fd=fd, installed=True) == values[name], code)


def install(archive: Path, root_der: Path, dest: Path, base_release: str, target: dict, *,
            candidate_sha256: str | None = None) -> dict:
    """Authenticate and atomically create the final weekly/ dir; return a readback receipt.

    root_der, base_release, target and (if used) candidate_sha256 must come from
    independent trusted configuration, not from the untrusted archive.
    """
    binding = _binding(base_release, target)
    if candidate_sha256 is not None:
        _validate_sha(candidate_sha256, 'CANDIDATE_SHA256')
    _require(os.geteuid() == 0, 'INSTALL_REQUIRES_ROOT')
    _require(dest.name == 'weekly', 'DEST')
    with _directory(dest.parent, 'DEST_PARENT') as fd:
        parent = os.fstat(fd)
        _require(parent.st_uid == 0 and not parent.st_mode & 0o022, 'DEST_PARENT')
    _require(not os.path.lexists(dest), 'DEST_EXISTS')
    blob = _read(archive, _ZIP_LIMIT, 'MEMBERS')
    addon_sha = _sha(blob)
    if candidate_sha256 is not None:
        _require(addon_sha == candidate_sha256, 'CANDIDATE_SHA256')
    values = _decode_zip(blob)
    raw, sig = (values[name] for name in _META)
    _verify_signature(raw, sig, root_der)
    shas = _file_shas(values)
    _verify_manifest(raw, binding, shas)

    with tempfile.TemporaryDirectory(dir=dest.parent, prefix='.weekly-stage-') as dirname:
        stage = Path(dirname) / 'weekly'
        stage.mkdir(mode=0o700)
        for name in _MEMBERS:
            with (stage / name).open('xb') as f:
                f.write(values[name])
                os.fchown(f.fileno(), 0, 0)
                os.fchmod(f.fileno(), 0o444)
        os.chown(stage, 0, 0)
        stage.chmod(0o755)
        _readback(stage, values)
        _publish(stage, dest)
        _readback(dest, values)
    return _receipt(addon_sha, binding, shas)
