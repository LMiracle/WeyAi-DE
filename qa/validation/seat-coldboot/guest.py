"""Private PID 1 preflight; QA provides only a veth uplink, never product netns."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path('/tmp/root')
NS = ('mnt', 'pid', 'net', 'cgroup')


def need(ok, tag):
    if not ok:
        raise RuntimeError(tag)


def call(*args):
    subprocess.run(args, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=10)


def boot(scope, generation, *outer):
    need(__debug__ and os.getpid() == 1 and os.geteuid() == 0, 'GUEST_NOT_PID1')
    need(re.fullmatch(r'weyai-qa-[a-f0-9]{16}', scope) and
         re.fullmatch(r'[a-f0-9]{16}', generation) and len(outer) == len(NS), 'GUEST_ARGS')
    path = '/system.slice/' + scope + '.scope'
    need(Path('/proc/self/cgroup').read_text().strip() == '0::' + path and
         (ROOT/'qa/fixture-id').read_text() == scope, 'GUEST_SCOPE')
    need(all(os.readlink('/proc/self/ns/'+n) != old for n, old in zip(NS[:3], outer)), 'GUEST_NAMESPACES')
    group = Path('/sys/fs/cgroup'+path)/('boot-'+generation)
    group.mkdir()  # Never reuse an existing group, including an empty one.
    need(not (group/'cgroup.procs').read_text().strip() and not any(p.is_dir() for p in group.iterdir()),
         'GUEST_CGROUP_NOT_EMPTY')
    (group/'cgroup.procs').write_text('0')
    os.unshare(os.CLONE_NEWCGROUP)
    need(os.readlink('/proc/self/ns/cgroup') != outer[3], 'GUEST_CGROUP_NS')
    need((ROOT/'etc/machine-id').read_text().strip() != Path('/etc/machine-id').read_text().strip(), 'GUEST_MACHINE_ID')
    where = ROOT/'run'
    need(not any(where.iterdir()), 'PERSISTENT_RUN_NOT_EMPTY')
    # unshare --propagation private detached all inherited mounts from the host;
    # only this newly mounted /run is promoted to a local peer group.
    call('mount', '-t', 'tmpfs', '-o', 'mode=755,nosuid,nodev,size=32M', 'seatboot-run', str(where))
    call('mount', '--make-shared', str(where))
    mount = next(row.split() for row in Path('/proc/self/mountinfo').read_text().splitlines()
                 if row.split()[4] == str(where))
    need(mount[mount.index('-')+1:mount.index('-')+3] == ['tmpfs', 'seatboot-run'] and
         any(x.startswith('shared:') for x in mount[6:mount.index('-')]) and
         not any(x.startswith('master:') for x in mount[6:mount.index('-')]), 'GUEST_RUN_MOUNT')
    need(not any(where.iterdir()) and where.stat().st_dev != Path('/run').stat().st_dev, 'GUEST_RUN_NOT_EMPTY')
    (where/'seatboot-generation').write_text(generation+'\n')
    for name, fs, opts in [('proc', 'proc', 'nosuid,nodev,noexec'), ('sys', 'sysfs', 'ro,nosuid,nodev,noexec')]:
        dst = ROOT/name
        dst.mkdir(exist_ok=True)
        call('mount', '-t', fs, '-o', opts, fs, str(dst))
    for name in ('proc/sys', 'proc/sysrq-trigger'):
        dst = str(ROOT/name)
        call('mount', '--bind', dst, dst)
        call('mount', '-o', 'remount,bind,ro', dst)
        need(os.statvfs(dst).f_flag & os.ST_RDONLY, 'GUEST_PROC_NOT_RO')
    cg = ROOT/'sys/fs/cgroup'
    call('mount', '-t', 'cgroup2', '-o', 'nosuid,nodev,noexec', 'cgroup2', str(cg))
    need((ROOT/'proc/1/cgroup').read_text().strip() == '0::/' and
         (cg/'cgroup.procs').read_text().split() == ['1'] and not (cg/'system.slice').exists(), 'GUEST_CGROUP_VIEW')
    # Match the known working manager mount plan. An ordinary nonrecursive
    # self-bind can hide the mounted systemd, loader and procfs.
    call('mount', '--rbind', str(ROOT), str(ROOT))
    need(os.path.samefile(ROOT/'usr/lib/systemd/systemd', '/usr/lib/systemd/systemd'), 'GUEST_SYSTEMD_FILE')
    print(json.dumps(dict(marker=generation, run_dev=where.stat().st_dev, run_mount_id=int(mount[0]),
                          run_fs='tmpfs', run_shared=True, preboot_pins_absent=not (where/'netns').exists(),
                          ns={n: os.readlink('/proc/self/ns/'+n) for n in NS})), flush=True)
    need(sys.stdin.buffer.readline(16) == b'boot\n', 'GUEST_BOOT_GATE')
    diag = os.open(ROOT/'qa'/'manager.stderr', os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    os.chroot(ROOT)
    os.chdir('/')
    devnull = os.open('/dev/null', os.O_RDWR)
    for fd in range(2):
        os.dup2(devnull, fd)
    os.close(devnull)
    os.dup2(diag, 2)
    os.close(diag)
    env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C', 'container': 'weyai-qa',
           'SYSTEMD_IN_CHROOT': '0', 'SYSTEMD_GENERATOR_PATH': '/dev/null',
           'SYSTEMD_ENVIRONMENT_GENERATOR_PATH': '/dev/null', 'SYSTEMD_LOG_TARGET': 'stderr',
           'SYSTEMD_LOG_LEVEL': 'warning'}
    os.execve('/usr/lib/systemd/systemd',
              ['/usr/lib/systemd/systemd', '--system', '--unit=qa.target', '--show-status=no'], env)


if __name__ == '__main__':
    try:
        boot(*sys.argv[1:])
    except Exception as exc:
        tag = str(exc) if type(exc) is RuntimeError and re.fullmatch('[A-Z_]+', str(exc)) else type(exc).__name__
        print(json.dumps(dict(error=tag, returncode=getattr(exc, 'returncode', None),
                              errno=getattr(exc, 'errno', None))), flush=True)
        sys.exit(2)
