"""Container-only, credential-free smoke helpers. Not used in production startup."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import sys
import tempfile

STATE = '/var/lib/weyai-de-worker'
IMAGE = Path('/opt/weyai-de/running')


def prepare():
    sys.path.insert(0, '/trusted')
    from receiver import canon, op

    approved = json.loads(Path('/trusted/approved.json').read_bytes())
    assert approved['deployment'] == 'installed_verified'
    digest, release = approved['digest'], approved['release']
    assert hashlib.sha256(canon(release)).hexdigest() == digest
    for name in ('runtime', 'employee'):
        shutil.copyfile('/trusted/' + name + '.zip', '/seat/' + name + '.zip')
    fd = os.memfd_create('fixture-approval')
    os.write(fd, canon(release))
    os.lseek(fd, 0, os.SEEK_SET)
    os.dup2(fd, 0)
    os.close(fd)
    assert op('apply', digest) == {'applied': digest}
    assert op('inspect', digest)['release'] == digest
    for item in [Path('/seat/current'), *Path('/seat/current').rglob('*')]:
        if item.is_dir():
            item.chmod(0o555)
    print('archived_signed_release_verified')


def wire():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind('/run/imwire/im.sock')
        os.chmod('/run/imwire/im.sock', 0o666)
        listener.listen(8)
        while True:
            child, _ = listener.accept()
            with child:
                child.settimeout(2)
                try:
                    with child.makefile('rb') as source:
                        first = source.readline(1024)
                        if not first:
                            continue
                        while line := source.readline(4096):
                            if line == b'\r\n':
                                break
                    if first.startswith(b'GET /probe '):
                        child.sendall(b'HTTP/1.0 200 OK\r\nContent-Type: text/event-stream\r\n\r\nevent: ready\ndata: {}\n\n')
                    else:
                        child.sendall(b'HTTP/1.0 403 Forbidden\r\nContent-Length: 2\r\n\r\n{}')
                except OSError:
                    continue


def probe():
    assert os.getuid() == 65534 and socket.gethostname() == 'A-test-linux'
    assert {n for _, n in socket.if_nameindex()} == {'lo'}
    assert os.statvfs(IMAGE).f_flag & os.ST_RDONLY
    assert not Path('/run/imwire/im.sock').exists()
    assert stat_permission('/run/wey-boot/boot.json') == 'denied'
    std = runpy.run_path('/opt/weyai-de/service/resident.py')
    body, config = std['installed'](std['sha'](IMAGE / 'release.json'))
    sys.path.insert(0, str(IMAGE / 'app'))
    import engine
    assert Path(engine.__file__) == IMAGE / 'app/engine.py'
    stream = http.client.HTTPConnection('127.0.0.1', 18443, timeout=4)
    stream.request('GET', '/probe')
    response = stream.getresponse()
    assert response.status == 200 and response.read() == b'event: ready\ndata: {}\n\n'
    stream.close()
    for a, b, expected in ((104, 207, '合计311元。'), (315, 409, '合计724元。')):
        with tempfile.TemporaryDirectory(dir=STATE) as home:
            draft, proof = engine.answer(IMAGE / 'active', Path(home), 'http://127.0.0.1:18444/v1',
                                         config['soul'] + '\n' + config['rules'], body['target']['tenant'],
                                         body['target']['employee'], 'isolated-worker-smoke',
                                         f'请汇总两笔合成金额：{a}元和{b}元，只返回合计。')
            assert draft == expected and proof['sdk_exit'] == 0 and proof['finish'] == 'completed'
            assert proof['cli_version'] == '0.2.3-alpha.3' and proof['model_requests'] == 1
    c = http.client.HTTPConnection('127.0.0.1', 18444, timeout=4)
    c.request('GET', '/audit')
    response = c.getresponse()
    assert response.status == 200 and json.load(response) == {'accepted': 2, 'rejected': 0, 'requests': 2}
    c.close()
    print('loopback_relay_sse=ok signed_sdk_exit_0=2 model_accepted=2 boot_path_denied=1')


def stat_permission(path):
    try:
        with open(path, 'rb'):
            return 'unexpected_access'
    except PermissionError:
        return 'denied'


if __name__ == '__main__':
    {'prepare': prepare, 'wire': wire, 'probe': probe}[sys.argv[1]]()
