"""Local-only retirement primitives. No request supplies a path, PID or command."""
import fcntl
import json
import os
import select
import signal
import sqlite3
import stat
import subprocess
import time
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from tenant_activation import (IM_CHECKS, LOCAL_CHECKS, admin_directory, canon, hexval, ident,
                               need, present, seat_key, valid_binding)


# /proc must enumerate PID numbers in the same namespace as pidfd_open().
def proc_status(pid):
    fields = {}
    with open(f'/proc/{pid}/status', encoding='ascii', errors='replace') as f:
        for row in f:
            name, _, value = row.partition(':')
            if name in ('Uid', 'PPid', 'NSpid', 'State'):
                fields[name] = value.split()
    return fields


def children(pid):
    result = set()
    tasks = Path(f'/proc/{pid}/task')
    for task in tasks.iterdir():
        try:
            result.update(map(int, (task / 'children').read_text().split()))
        except FileNotFoundError:
            if not tasks.is_dir():
                raise
    return result


def exited(fd, ms=0):
    p = select.poll()
    p.register(fd, select.POLLIN)
    return any(event & select.POLLIN for _, event in p.poll(ms))


class OwnedWorker:
    """Pin the Popen child at launch. Never recover ownership from a PID file.

    Production uses an owned unshare wrapper and dedicated PID namespace init.
    The direct-child seam is for a trusted, single-process fixture launch only.
    """
    def __init__(self, proc, uid, namespace, *, expected_argv=None):
        need(isinstance(proc, subprocess.Popen) and proc.pid > 1 and proc.returncode is None
             and os.readlink('/proc/self') == str(os.getpid()), 'STOP_IDENTITY')
        self.proc, self.uid, self.namespace = proc, uid, namespace
        self.expected_argv = None if expected_argv is None else b'\0'.join(map(os.fsencode, expected_argv)) + b'\0'
        fd = os.pidfd_open(proc.pid)
        try:
            fields = proc_status(proc.pid)
            need(fields['PPid'] == [str(os.getpid())] and not exited(fd), 'STOP_IDENTITY')
            expected = os.geteuid() if namespace else uid
            need(fields['Uid'] == [str(expected)] * 4 and
                 fields['State'][0] not in ('Z', 'X'), 'STOP_UID')
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _stop_namespace(self):
        # Only the exact, immediate init of our own wrapper is signaled. A
        # transient child/procfs error is uncertainty, not a stopped worker.
        need(not exited(self.fd), 'STOP_NAMESPACE')
        child, = children(self.proc.pid)
        nsfd = os.pidfd_open(child)
        with closing_fd(nsfd):
            fields = proc_status(child)
            own_pidns = os.readlink('/proc/self/ns/pid')
            worker_pidns = os.readlink(f'/proc/{child}/ns/pid')
            need(fields['PPid'] == [str(self.proc.pid)] and fields['Uid'] == ['0'] * 4
                 and fields['NSpid'][0] == str(child) and len(fields['NSpid']) == 2
                 and fields['NSpid'][-1] == '1' and worker_pidns != own_pidns
                 and not exited(nsfd) and not exited(self.fd), 'STOP_NAMESPACE')
            if self.expected_argv is not None:
                with open(f'/proc/{child}/cmdline', 'rb') as f:
                    need(f.read(len(self.expected_argv) + 1) == self.expected_argv, 'STOP_BINDING')
            # Verify the seat UID in the live namespace's descendant tree. PID
            # namespace init exit kills/drains its entire tree, including bwrap's
            # nested namespace and model subprocesses in independent sessions.
            todo = [(child, p) for p in children(child)]
            seen = {child}
            proved = False
            while todo and len(seen) < 512:
                parent, pid = todo.pop()
                if pid in seen:
                    continue
                seen.add(pid)
                try:
                    row = proc_status(pid)
                    if row['PPid'] != [str(parent)]:
                        continue
                    if (len(row['NSpid']) >= 2 and row['NSpid'][0] == str(pid) and
                            row['Uid'] == [str(self.uid)] * 4 and row['State'][0] not in ('Z', 'X')):
                        proved = True
                        break
                    todo.extend((pid, p) for p in children(pid))
                except (OSError, ValueError, KeyError, IndexError):
                    continue
            need(proved and not exited(nsfd) and not exited(self.fd), 'STOP_UID')
            signal.pidfd_send_signal(nsfd, signal.SIGKILL)
            need(exited(nsfd, 3500), 'STOP_UNVERIFIED')
        need(exited(self.fd, 750), 'STOP_UNVERIFIED')
        self.proc.wait(timeout=.5)

    def _stop_direct(self):
        # A direct fixture has no descendants. Freeze it before checking this
        # property; don't use killpg, process-name searches, or UID-wide signals.
        fields = proc_status(self.proc.pid)
        need(fields['PPid'] == [str(os.getpid())] and fields['Uid'] == [str(self.uid)] * 4
             and not exited(self.fd), 'STOP_UID')
        signal.pidfd_send_signal(self.fd, signal.SIGSTOP)
        try:
            deadline = time.monotonic() + .5
            while True:
                fields = proc_status(self.proc.pid)
                if fields['State'][0] == 'T':
                    break
                need(time.monotonic() < deadline, 'STOP_UNVERIFIED')
                time.sleep(.01)
            need(fields['Uid'] == [str(self.uid)] * 4 and not children(self.proc.pid)
                 and not exited(self.fd), 'STOP_UNVERIFIED')
            signal.pidfd_send_signal(self.fd, signal.SIGKILL)
        except BaseException:
            try:
                signal.pidfd_send_signal(self.fd, signal.SIGCONT)
            except ProcessLookupError:
                pass
            raise
        need(exited(self.fd, 3500), 'STOP_UNVERIFIED')
        self.proc.wait(timeout=.5)

    def stop(self):
        try:
            need(self.fd is not None, 'STOP_IDENTITY')
            (self._stop_namespace if self.namespace else self._stop_direct)()
            self.close()
            return True
        except (OSError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired):
            return False


@contextmanager
def closing_fd(fd):
    try:
        yield fd
    finally:
        os.close(fd)


def mount_id(fd):
    # Unlike st_dev this distinguishes even same-filesystem bind mounts.
    with open(f'/proc/self/fdinfo/{fd}', encoding='ascii') as f:
        matches = [int(line.split()[1]) for line in f if line.startswith('mnt_id:')]
    result, = matches
    return result


def identity(fd):
    s = os.fstat(fd)
    return (s.st_dev, s.st_ino, mount_id(fd))


def shadow(fd):
    s = os.fstat(fd)
    return (identity(fd), s.st_mode, s.st_uid, s.st_nlink, s.st_size,
            s.st_mtime_ns, s.st_ctime_ns)


def pin(parent, name, flags=os.O_PATH):
    return os.open(name, flags | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=parent)


def same_name(parent, name, fd):
    with closing_fd(pin(parent, name)) as visible:
        need(identity(visible) == identity(fd), 'CLEANUP_INODE')


def missing(parent, name):
    try:
        fd = pin(parent, name)
    except FileNotFoundError:
        return True
    os.close(fd)
    return False


def seat_dir(parent, name, uid, stack, private=True):
    fd = stack.enter_context(closing_fd(pin(parent, name, os.O_RDONLY | os.O_DIRECTORY)))
    s = os.fstat(fd)
    need(s.st_uid == uid and not s.st_mode & (0o077 if private else 0o022)
         and mount_id(fd) == mount_id(parent), 'CLEANUP_DIRECTORY')
    return fd


def open_home(home, uid, stack):
    need(home.is_absolute() and len(home.parts) > 1 and '..' not in home.parts, 'CLEANUP_HOME')
    parent = stack.enter_context(closing_fd(os.open('/', os.O_RDONLY | os.O_DIRECTORY)))
    chain = []
    for name in home.parts[1:-1]:
        fd = stack.enter_context(closing_fd(pin(parent, name, os.O_RDONLY | os.O_DIRECTORY)))
        s = os.fstat(fd)
        need(s.st_uid == 0 and (not s.st_mode & 0o022 or s.st_mode & stat.S_ISVTX)
             and mount_id(fd) == mount_id(parent), 'CLEANUP_HOME')
        chain.append((parent, name, fd))
        parent = fd
    result = seat_dir(parent, home.name, uid, stack, private=False)
    chain.append((parent, home.name, result))
    return result, chain


def read_file_at(parent, name, uid, limit, *, record, readonly=False, minimum=1):
    with closing_fd(pin(parent, name, os.O_RDONLY)) as fd:
        before = shadow(fd)
        _, mode, owner, links, size, _, _ = before
        need(before == record and stat.S_ISREG(mode) and owner == uid and links == 1 and minimum <= size <= limit
             and mount_id(fd) == mount_id(parent) and (not readonly or not mode & 0o222), 'CLEANUP_RECORD')
        with os.fdopen(os.dup(fd), 'rb') as f:
            data = f.read(limit + 1)
        need(len(data) == size and shadow(fd) == before, 'CLEANUP_RECORD')
        same_name(parent, name, fd)
        return data


def immutable_rows(parent, name, uid, sql, record):
    # Parse only pinned bytes, not a pathname SQLite might reopen through a
    # different inode. Do not accept a WAL/journal or execute schema code.
    need(all(missing(parent, name + ext) for ext in ('-wal', '-shm', '-journal')), 'CLEANUP_RECORD')
    data = read_file_at(parent, name, uid, 16 * 1024 * 1024, record=record)
    with closing(sqlite3.connect(':memory:')) as db:
        db.deserialize(data)
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        return db.execute(sql).fetchmany(2)


def inspect_install(slot, tree, binding, public, uid):
    from tenant_profile_receiver import verify

    digest = binding['digest']
    reg = dict(target=binding['target'], revision=binding['revision'], digest=digest, public=public)
    rows = immutable_rows(slot, 'registration.sqlite', uid, 'SELECT id,reg,active FROM seat',
                          tree['registration.sqlite'][0])
    need(rows == [(1, canon(reg).decode(), digest)], 'CLEANUP_REGISTRATION')
    versions = set()
    owners = set()
    names = tuple(tree)
    need(digest in names and len(names) <= 257 and set(os.listdir(slot)) == set(names), 'CLEANUP_REGISTRATION')
    for name in names:
        if name == 'registration.sqlite':
            continue
        need(hexval(name, 64), 'CLEANUP_REVISION')
        with ExitStack() as stack:
            revdir = seat_dir(slot, name, uid, stack)
            expected, files = tree[name]
            need(shadow(revdir) == expected and files is not None, 'CLEANUP_INODE')
            wire = read_file_at(revdir, 'release.json', uid, 192000, record=files['release.json'][0], readonly=True)
            body = json.loads(wire)
            sig = read_file_at(revdir, 'signature.hex', uid, 128, record=files['signature.hex'][0], readonly=True).decode('ascii')
            rev = body['config']['revision']
            need(wire == canon(body) and type(rev) is int and 0 < rev <= binding['revision']
                 and rev not in versions and (rev == binding['revision']) == (name == digest), 'CLEANUP_REVISION')
            versions.add(rev)
            parts = verify(body, sig, dict(reg, revision=rev, digest=name))
            need(set(os.listdir(revdir)) == set(parts) | {'release.json', 'signature.hex'}, 'CLEANUP_REVISION')
            for path, value in parts.items():
                need(read_file_at(revdir, path, uid, 192000, record=files[path][0], readonly=True, minimum=0) == value,
                     'CLEANUP_REVISION')
            owners.add(body['config']['profile']['owner'])
            same_name(slot, name, revdir)
    need(owners and all(ident(v) and v != binding['target']['employee'] for v in owners), 'CLEANUP_REVISION')
    return owners


def inspect_workspace(state, tree, binding, owners, uid, stack):
    lock = stack.enter_context(closing_fd(pin(state, 'worker.lock', os.O_RDWR)))
    s = os.fstat(lock)
    need(shadow(lock) == tree['worker.lock'][0] and stat.S_ISREG(s.st_mode) and s.st_uid == uid and s.st_nlink == 1 and
         mount_id(lock) == mount_id(state), 'CLEANUP_LOCK')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    row, = immutable_rows(state, 'progress.sqlite', uid, 'SELECT k,binding FROM scope', tree['progress.sqlite'][0])
    need(type(row[1]) is str and row[0] == 1, 'CLEANUP_SCOPE')
    scope = json.loads(row[1])
    need(type(scope) is list and len(scope) == 4 and canon(scope).decode() == row[1]
         and scope[:3] == [binding['target'], binding['computer'], binding['room']]
         and scope[3] in owners, 'CLEANUP_SCOPE')


def snapshot(fd, uid, budget, depth=0):
    """Preflight the entire tree; reject aliases and unexpected inode types."""
    need(depth < 32, 'CLEANUP_SIZE')
    entries = {}
    with os.scandir(fd) as listing:
        for entry in listing:
            budget[0] -= 1
            need(budget[0] >= 0, 'CLEANUP_SIZE')
            with closing_fd(pin(fd, entry.name)) as child:
                record = shadow(child)
                inode, mode, owner, links, *_ = record
                need(owner == uid and not mode & 0o022 and inode[2] == mount_id(fd), 'CLEANUP_INODE')
                if stat.S_ISDIR(mode):
                    with closing_fd(pin(fd, entry.name, os.O_RDONLY | os.O_DIRECTORY)) as sub:
                        need(shadow(sub) == record, 'CLEANUP_INODE')
                        desc = snapshot(sub, uid, budget, depth + 1)
                else:
                    need(links == 1 and (stat.S_ISREG(mode) or stat.S_ISSOCK(mode)), 'CLEANUP_INODE')
                    desc = None
                entries[entry.name] = record, desc
    return entries


def clear(fd, entries, check_path):
    need(set(os.listdir(fd)) == set(entries), 'CLEANUP_INODE')
    for name, (record, desc) in entries.items():
        with closing_fd(pin(fd, name, os.O_PATH if desc is None else os.O_RDONLY | os.O_DIRECTORY)) as child:
            need(shadow(child) == record, 'CLEANUP_INODE')
            def check():
                check_path()
                same_name(fd, name, child)
            if desc is not None:
                clear(child, desc, check)
            check()
            if desc is None:
                os.unlink(name, dir_fd=fd)
            else:
                os.rmdir(name, dir_fd=fd)
    need(not os.listdir(fd), 'CLEANUP_INODE')
    os.fsync(fd)


def clean_private(home, key, uid, binding, public, done):
    """Delete only from validated fd-relative slots, as the bound non-root UID."""
    need(os.getuid() == os.geteuid() == uid > 0 and key == seat_key(binding['target']['tenant'],
         binding['target']['employee']), 'CLEANUP_UID')
    with ExitStack() as stack:
        homefd, chain = open_home(home, uid, stack)
        base = seat_dir(homefd, '.weyai-de-profiles', uid, stack)
        chain.append((homefd, '.weyai-de-profiles', base))
        install = seat_dir(base, key, uid, stack)
        regfd = stack.enter_context(closing_fd(pin(install, 'registration.sqlite', os.O_RDWR)))
        info = os.fstat(regfd)
        need(stat.S_ISREG(info.st_mode) and info.st_uid == uid and info.st_nlink == 1 and
             mount_id(regfd) == mount_id(install), 'CLEANUP_REGISTRATION')
        # Exclude ordinary receiver transactions on this registration inode.
        # POSIX locks are per-process and would drop on another close of this
        # inode; use Linux OFD locks so the pinned lock survives verification.
        from struct import pack
        fcntl.fcntl(regfd, fcntl.F_OFD_SETLK, pack('@hhqqi', fcntl.F_WRLCK, os.SEEK_SET, 0x40000000, 512, 0))
        budget = [4096]
        install_tree = snapshot(install, uid, budget)
        registration_entry = install_tree['registration.sqlite'][0]
        need(shadow(regfd) == registration_entry, 'CLEANUP_REGISTRATION')
        owners = inspect_install(install, install_tree, binding, public, uid)
        if missing(base, 'r'):
            runtime = state = None
        else:
            runtime = seat_dir(base, 'r', uid, stack)
            state = None if missing(runtime, key[:24]) else seat_dir(runtime, key[:24], uid, stack)
        if state is not None:
            need(len({identity(p) for p in (homefd, base, runtime, state, install)}) == 5, 'CLEANUP_INODE')
            state_tree = snapshot(state, uid, budget)
            inspect_workspace(state, state_tree, binding, owners, uid, stack)

        def check_install():
            for parent, name, fd in chain:
                same_name(parent, name, fd)
            same_name(base, key, install)

        def check_state():
            check_install()
            same_name(base, 'r', runtime)
            same_name(runtime, key[:24], state)

        check_install()
        if state is not None:
            clear(state, state_tree, check_state)
            check_state()
            os.rmdir(key[:24], dir_fd=runtime)
        if runtime is not None:
            same_name(base, 'r', runtime)
            os.fsync(runtime)
            need(missing(runtime, key[:24]), 'CLEANUP_INODE')
        else:
            need(missing(base, 'r'), 'CLEANUP_INODE')
            os.fsync(base)
        done(b'W')
        clear(install, install_tree, check_install)
        check_install()
        os.rmdir(key, dir_fd=base)
        os.fsync(base)
        need(missing(base, key), 'CLEANUP_INODE')
        for parent, name, fd in chain:
            same_name(parent, name, fd)
        done(b'I')


def drop_and_clean(home, key, uid, gid, binding, public, checkpoint):
    # Fixed helper; no paths/argv received from the request. Parent publishes
    # each proved result separately so a later failure does not erase proof.
    read, write = os.pipe2(os.O_CLOEXEC)
    try:
        child = os.fork()
    except BaseException:
        os.close(read)
        os.close(write)
        raise
    if child == 0:
        os.close(read)
        try:
            os.setgroups([])
            os.setresgid(gid, gid, gid)
            os.setresuid(uid, uid, uid)
            need(os.getresuid() == (uid,) * 3 and os.getresgid() == (gid,) * 3, 'CLEANUP_UID')
            # Do not expose the proof pipe or a held target fd to another
            # process running with the same UID during the cleanup epoch.
            import ctypes
            prctl = ctypes.CDLL(None).prctl
            need(prctl(4, 0, 0, 0, 0) == 0 and prctl(38, 1, 0, 0, 0) == 0, 'CLEANUP_UID')
            clean_private(home, key, uid, binding, public, lambda b: os.write(write, b))
            os._exit(0)
        except BaseException:
            os._exit(2)
    os.close(write)
    poll = select.poll()
    poll.register(read, select.POLLIN | select.POLLHUP)
    deadline = time.monotonic() + 4
    seen = b''
    try:
        while time.monotonic() < deadline and poll.poll(max(0, int((deadline - time.monotonic()) * 1000))):
            chunk = os.read(read, 2)
            if not chunk:
                break
            for stage in chunk:
                need((seen, stage) in ((b'', ord('W')), (b'W', ord('I'))), 'CLEANUP_PROOF')
                seen += bytes([stage])
                checkpoint({LOCAL_CHECKS[len(seen)-1]: True}, LOCAL_CHECKS)
    finally:
        os.close(read)
        if os.waitpid(child, os.WNOHANG)[0] == 0:
            # A just-exited child is still ours until waitpid reaps it.
            os.kill(child, signal.SIGKILL)
            os.waitpid(child, 0)


def remove_credential(base, key):
    admin_directory(base)
    with closing_fd(os.open(base, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)) as parent:
        name = key + '.device'
        with closing_fd(pin(parent, name)) as fd:
            s = os.fstat(fd)
            need(stat.S_ISREG(s.st_mode) and s.st_uid == 0 and s.st_nlink == 1 and
                 stat.S_IMODE(s.st_mode) == 0o600 and mount_id(fd) == mount_id(parent), 'DEVICE_CREDENTIAL')
            same_name(parent, name, fd)
            os.unlink(name, dir_fd=parent)
            os.fsync(parent)
            need(missing(parent, name), 'DEVICE_CREDENTIAL')


def move_registration(active, archived, cfg):
    """Hide the seat from direct trusted-launch registration lookup as well."""
    need(active.parent == archived.parent and not present(archived), 'REGISTRATION')
    admin_directory(active.parent)
    with closing_fd(os.open(active.parent, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)) as parent:
        with closing_fd(pin(parent, active.name, os.O_RDONLY)) as fd:
            record = shadow(fd)
            _, mode, uid, links, _, _, _ = record
            need(stat.S_IMODE(mode) == 0o600 and stat.S_ISREG(mode) and uid == 0 and links == 1,
                 'REGISTRATION')
            data = read_file_at(parent, active.name, 0, 8192, record=record)
            need(canon(json.loads(data)) == canon(cfg), 'REGISTRATION')
            same_name(parent, active.name, fd)
            os.rename(active.name, archived.name, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
            same_name(parent, archived.name, fd)
            need(missing(parent, active.name), 'REGISTRATION')


def make_retirement(cfg, base, key, home, uid, gid, depart):
    """Create Broker's retire callback; only the independent adapter does IM I/O.

    `base` is the root receipt/credential directory; `home` is the seat's home,
    not its profile directory. The callable is trusted and must be bounded.
    """
    binding = {k: cfg[k] for k in ('target', 'revision', 'digest', 'computer', 'room')}
    public = cfg['public']
    need(valid_binding(binding) and hexval(public, 64) and type(uid) is int and uid > 0
         and type(gid) is int and gid > 0 and key == seat_key(binding['target']['tenant'],
         binding['target']['employee']) and callable(depart), 'RETIRE_REGISTRATION')
    base, home = Path(base), Path(home)

    def retire(expected, checkpoint):
        need(canon(expected) == canon(binding), 'RETIRE_BINDING')
        facts = depart(expected)
        need(type(facts) is dict and set(facts) == set(IM_CHECKS) and
             all(type(v) is bool for v in facts.values()), 'RETIRE_IM_PROOF')
        checkpoint(facts, IM_CHECKS)
        if facts['device_revoked']:
            remove_credential(base, key)
        if all(facts.values()):
            drop_and_clean(home, key, uid, gid, binding, public, checkpoint)

    return retire
