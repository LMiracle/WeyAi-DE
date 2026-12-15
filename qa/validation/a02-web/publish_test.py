"""Standalone disposable check (does not need the parent A-02 scenario).

From the repo root in WSL, with the existing Chrome, Playwright, and sshd:
  sudo unshare --mount --net --uts --pid --fork --kill-child --mount-proc -- \
    /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/bin LANG=C.UTF-8 HOME=/tmp \
    /usr/bin/python3 -IB qa/validation/a02-web/publish_test.py
"""

import hashlib
import json
import os
from pathlib import Path
import pwd
import socket
import subprocess as sp
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish


def run(*args):
    sp.run(args, check=True, stdin=sp.DEVNULL, timeout=20)


def bootstrap():
    assert __debug__ and os.getpid() == 1 and os.geteuid() == 0
    assert [name for _, name in socket.if_nameindex()] == ['lo']

    for name, uid in (('deinstall', 61121), ('decontrol', 61122)):
        assert not any(entry.pw_name == name or entry.pw_uid == uid for entry in pwd.getpwall())
    chrome = Path('/opt/google/chrome/chrome')
    assert chrome.is_file()
    run('/usr/bin/mount', '--make-rprivate', '/')
    run('/usr/bin/mount', '-t', 'tmpfs', '-o', 'noswap,nosuid,nodev,size=768m,mode=1777', 'tmpfs', '/tmp')
    retained = Path('/tmp/chrome-mount')
    retained.mkdir(mode=0o755)
    run('/usr/bin/mount', '--bind', '/opt/google', str(retained))
    for mount in ('/run', '/var/lib', '/opt'):
        run('/usr/bin/mount', '-t', 'tmpfs', '-o', 'noswap,nosuid,nodev,size=768m,mode=0755', 'tmpfs', mount)
    Path('/opt/google').mkdir(mode=0o755)
    run('/usr/bin/mount', '--bind', str(retained), '/opt/google')
    run('/usr/bin/mount', '-o', 'remount,bind,ro,nosuid,nodev', '/opt/google')
    run('/usr/bin/umount', str(retained))
    retained.rmdir()
    run('/usr/sbin/ip', 'link', 'set', 'lo', 'up')
    run('/usr/bin/hostname', 'A-test-linux')
    passwd = Path('/tmp/passwd')
    passwd.write_bytes(Path('/etc/passwd').read_bytes() +
                       b'deinstall:*:61121:65534:fixture:/var/lib/weyai-de:/bin/sh\n'
                       b'decontrol:*:61122:65534:fixture:/tmp/control:/bin/sh\n')
    passwd.chmod(0o644)
    run('/usr/bin/mount', '--bind', str(passwd), '/etc/passwd')
    run('/usr/bin/mount', '-o', 'remount,bind,ro', '/etc/passwd')
    run('/usr/bin/install', '-d', '-m755', '/run/sshd', '/opt/weyai-de/trusted', '/var/lib/weyai-de')
    run('/usr/bin/install', '-d', '-m700', '-o61121', '-g65534', '/var/lib/weyai-de/seat')
    os.umask(0o077)


def test_deploy():
    digest, body, evidence = publish.deploy()
    active = Path('/var/lib/weyai-de/seat/current')
    installed = (active / 'release.json').read_bytes()
    assert hashlib.sha256(installed).hexdigest() == digest and json.loads(installed) == body
    assert evidence['release'] == digest and evidence['cli_version'] == '0.2.3-alpha.3'
    assert evidence['apply_count'] == 1 and evidence['im_online'] is None
    assert evidence['approval_digest'] == evidence['installed_digest'] == digest
    assert evidence['config_owner'] == json.loads((active / 'active/manifest.json').read_bytes())['config']['owner'] == 'A-backup'
    assert evidence['denied'] == {'wrong_binding': 'BINDING', 'tampered_signature': 'SIGNATURE'}
    assert all(evidence['checks'].values()), evidence['checks']
    print(json.dumps(evidence, sort_keys=True))


if __name__ == '__main__':
    if sys.argv[1:] == ['--prepared']:
        test_deploy()
    else:
        assert not sys.argv[1:]
        bootstrap()
        test_deploy()
