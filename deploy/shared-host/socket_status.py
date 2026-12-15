"""Follow-up only: classify local Docker access. No sudo, Docker API, socket connect, or file writes."""
import errno
import json
import os
import shutil
import stat
import subprocess


def socket_status(path):
    try:
        s = os.stat(path)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR):
            return {'state': 'absent'}
        return {'state': 'stat_denied' if exc.errno in (errno.EACCES, errno.EPERM) else 'unknown'}
    if not stat.S_ISSOCK(s.st_mode):
        return {'state': 'not_socket'}
    # Access takes the caller's group set and filesystem ACLs into account. It is
    # not a successful connect, and does not imply authority to mutate anything.
    return {'state': 'socket', 'connect_mode_allowed': os.access(path, os.W_OK),
            'owned_by_login': s.st_uid == os.getuid()}


def service_state():
    exe = '/usr/bin/systemctl'
    if not os.access(exe, os.X_OK):
        return 'unknown'
    try:
        r = subprocess.run([exe, 'is-active', 'docker.service'], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=4,
                           env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'SYSTEMD_PAGER': ''})
        value = r.stdout.strip().decode('ascii')
        return value if value in ('active', 'inactive', 'failed', 'activating', 'deactivating') else 'unknown'
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 'unknown'


def inventory():
    return dict(format='weyde-docker-access-followup/1', system_socket=socket_status('/var/run/docker.sock'),
                user_socket=socket_status('/run/user/%d/docker.sock' % os.getuid()),
                system_docker_unit=service_state(),
                rootless_launcher_on_path=shutil.which('dockerd-rootless.sh') is not None,
                docker_api_contacted=False, permits_mutation=False)


if __name__ == '__main__':
    print(json.dumps(inventory(), sort_keys=True))
