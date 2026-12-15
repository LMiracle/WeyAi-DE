"""Quiet container health checks; status is emitted only when explicitly queried."""
import http.client
import json
import os
import socket
import sys


def relay():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as wire:
        wire.settimeout(2)
        wire.connect('/run/imwire/im.sock')
    with socket.create_connection(('127.0.0.1', 18443), timeout=2):
        pass
    conn = http.client.HTTPConnection('127.0.0.1', 18444, timeout=2)
    try:
        conn.request('GET', '/healthz')
        res = conn.getresponse()
        return res.status == 200 and json.loads(res.read(64)) == {'ok': True}
    finally:
        conn.close()


def worker(report=False):
    if os.geteuid() != 65534 or socket.gethostname() != 'A-test-linux':
        return False
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(4)
        sock.connect('/run/weyai-de/employee.sock')
        with sock.makefile('rb') as reader:
            value = json.loads(reader.readline(4096))
    if report:
        print(json.dumps(value, separators=(',', ':')))
    return value.get('im_online') is True


if __name__ == '__main__':
    try:
        cmd, = sys.argv[1:]
        ok = {'relay': relay, 'worker': worker, 'status': lambda: worker(True)}[cmd]()
    except (OSError, ValueError, KeyError, AttributeError, http.client.HTTPException):
        ok = False
    raise SystemExit(0 if ok else 1)
