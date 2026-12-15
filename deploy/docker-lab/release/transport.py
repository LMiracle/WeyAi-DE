"""Docker Desktop lab-only UDS transport. The Docker-created CID is not an SSH key."""
import json
import os
from pathlib import Path
import re
import socket
import stat
import struct
import subprocess
import sys

CHANNEL = Path('/channel/receiver.sock')
SERVER_UID, SEAT_UID, SEAT_GID = 65533, 65534, 65534
TARGET = dict(tenant='A', employee='A-sales', host='A-test-linux',
              instance='inst-sales-01', im='fixture-im-sales')
PINS = dict(runtime_root='4a93c6b5fd0a7a56ff25e16e18600c0aa1510835539f62e64e0cd985d1b30e7b',
            employee_root='c86f3831d1059d12fe1f2ac235b9bc11d442e6a22a46dee690fe97b8d659aa7a',
            runtime_sha256='46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b',
            employee_sha256='7b9a9d39a907e8924ddca82deb090b2c297abd2bfa4804e27eb10496572071bf',
            route='A-sales/chat', cli_version='0.2.3-alpha.3')
SHA = re.compile('[a-f0-9]{64}')
BINDING = re.compile('docker-local:[a-f0-9]{64}')
VERBS = {'upload-runtime', 'upload-employee', 'apply', 'inspect'}


def require(ok, code):
    if not ok:
        raise ValueError(code)


def peer(conn):
    _, uid, gid = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    return uid, gid


def docker_binding():
    """Fail closed on a non-Docker or changed Desktop mountinfo layout."""
    mounts = {'/etc/hostname': [], '/etc/hosts': [], '/etc/resolv.conf': []}
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        fields = line.split()
        if fields[4] in mounts:
            suffix = fields[4].split('/')[-1]
            match = re.fullmatch(r'/(?:[^/]+/)*docker/containers/([a-f0-9]{64})/' + re.escape(suffix), fields[3])
            require(match and 'ro' in fields[5].split(','), 'DOCKER_MOUNT_IDENTITY')
            mounts[fields[4]].append(match[1])
    require(all(len(ids) == 1 for ids in mounts.values()), 'DOCKER_MOUNT_IDENTITY')
    ids = {ids[0] for ids in mounts.values()}
    require(len(ids) == 1, 'DOCKER_MOUNT_IDENTITY')
    return 'docker-local:' + ids.pop()


def request_header(conn):
    # Do not buffer any of the following ZIP payload: the receiver consumes it from stdin.
    header = bytearray()
    for _ in range(256):
        item = conn.recv(1)
        require(item, 'REQUEST')
        if item == b'\n':
            return json.loads(header)
        header.extend(item)
    raise ValueError('REQUEST')


def handle(conn, binding):
    if peer(conn) != (SERVER_UID, SEAT_GID):
        return
    conn.settimeout(4)
    req = request_header(conn)
    if req == {'verb': 'identity'}:
        require(conn.recv(1) == b'', 'REQUEST')
        result = {'target': TARGET, 'uid': os.getuid(), 'gid': os.getgid()}
    else:
        require(type(req) is dict and set(req) == {'verb', 'digest', 'binding'} and
                isinstance(req['verb'], str) and req['verb'] in VERBS and
                isinstance(req['digest'], str) and SHA.fullmatch(req['digest']) and
                req['binding'] == binding, 'REQUEST')
        verb, digest = req['verb'], req['digest']
        if verb.startswith('upload-'):
            require(PINS[verb[7:] + '_sha256'] == digest, 'UPLOAD_PIN')
        if verb == 'inspect':
            require(conn.recv(1) == b'', 'REQUEST')
        conn.setblocking(True)
        proc = subprocess.run(['/usr/bin/python3', '-I', '-B', '/trusted/receiver.py', verb, digest],
                              stdin=conn, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env={'PATH': '/usr/bin:/bin', 'HOME': '/tmp', 'TMPDIR': '/tmp'}, timeout=150)
        result = json.loads(proc.stdout)
        event = {'verb': verb, 'digest': digest, 'ok': proc.returncode == 0}
        if proc.returncode:
            code = result.get('error')
            event['error'] = code if isinstance(code, str) and re.fullmatch('[A-Z_]{1,48}', code) else 'RECEIVER_ERROR'
            result = {'error': event['error']}
        print(json.dumps(event, sort_keys=True), flush=True)
    conn.settimeout(4)
    conn.sendall(json.dumps({'binding': binding, 'result': result}, sort_keys=True).encode())


def receive():
    os.umask(0o077)
    require((os.getuid(), os.getgid()) == (SEAT_UID, SEAT_GID), 'TARGET_UID')
    require(socket.gethostname() == TARGET['host'] and
            json.loads(Path('/trusted/registration.json').read_bytes()) == TARGET, 'TARGET')
    binding = docker_binding()
    try:
        require(stat.S_ISSOCK(CHANNEL.lstat().st_mode), 'SOCKET_PATH')
        CHANNEL.unlink()
    except FileNotFoundError:
        pass
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(os.fspath(CHANNEL))
        CHANNEL.chmod(0o660)
        listener.listen(8)
        print(json.dumps({'ready': True, 'binding': binding, 'target': TARGET,
                          'uid': os.getuid(), 'gid': os.getgid()}, sort_keys=True), flush=True)
        while True:
            conn, _ = listener.accept()
            with conn:
                try:
                    handle(conn, binding)
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass  # Never render malformed request bytes or app subprocess output.


def ready():
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(1)
        conn.connect(os.fspath(CHANNEL))
        require(peer(conn) == (SEAT_UID, SEAT_GID), 'TARGET_UID')


def exchange(req, body=None):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(170)
        conn.connect(os.fspath(CHANNEL))
        require(peer(conn) == (SEAT_UID, SEAT_GID), 'TARGET_UID')
        conn.sendall(json.dumps(req, separators=(',', ':')).encode() + b'\n')
        if isinstance(body, bytes):
            conn.sendall(body)
        elif body is not None:
            conn.sendfile(body)
        conn.shutdown(socket.SHUT_WR)
        with conn.makefile('rb') as answer:
            data = answer.read(16385)
        require(0 < len(data) <= 16384, 'TARGET_RESPONSE')
        reply = json.loads(data)
        require(type(reply) is dict and set(reply) == {'binding', 'result'} and
                isinstance(reply['binding'], str) and BINDING.fullmatch(reply['binding']) and
                type(reply['result']) is dict, 'TARGET_RESPONSE')
        return reply


if __name__ == '__main__':
    if sys.argv[1:] == ['receive']:
        receive()
    elif sys.argv[1:] == ['ready']:
        ready()
    else:
        sys.exit('usage: transport.py receive|ready')
