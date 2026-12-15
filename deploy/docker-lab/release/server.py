"""Wire the product DE-Server release HTTP endpoint to its isolated Compose seat."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import tempfile

# Isolated interpreter: add only this lab, the mounted product and pinned wheel paths.
sys.path[:0] = ['/lab', '/product', '/lab-python']
from transport import BINDING, PINS, SERVER_UID, SEAT_GID, SEAT_UID, TARGET, exchange
from ledger import Ledger, Principal, Refused, canon, key, need
from catalog import Inputs, candidate, file_hash
from control import Control
from admin_web import admin_api

STATE = Path('/state')
TOKENS = STATE / 'operators.json'
PORT = STATE / 'http.port'
DB = STATE / 'release.sqlite'
T05 = 'd5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44'
ROLES = {r: Principal('A', 'docker-lab-' + r + '-A', r) for r in ('publisher', 'deployer', 'viewer')}
F = Inputs(Path('/catalog/runtime.zip'), Path('/catalog/employee.zip'), Path('/trusted/runtime.der'),
           Path('/trusted/employee.der'), Path('/catalog/t05.sqlite'))
ENDPOINT = '/v1/employees/A-sales/release'

# hashlib.file_digest shipped in 3.11. The pinned Oracle Linux base has 3.9;
# the same catalog still owns the hash algorithm, pinned SHA and signature checks.
if not hasattr(hashlib, 'file_digest'):
    def file_digest(stream, name):
        h = hashlib.new(name)
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
        return h
    hashlib.file_digest = file_digest


class Seat:
    def __init__(self):
        self.binding = self.identify()

    @staticmethod
    def identify():
        reply = exchange({'verb': 'identity'})
        need(reply['result'] == {'target': TARGET, 'uid': SEAT_UID, 'gid': SEAT_GID}, 'LOCAL_TARGET')
        need(BINDING.fullmatch(reply['binding']), 'LOCAL_BINDING')
        return reply['binding']

    def identity(self):
        need(self.identify() == self.binding, 'LOCAL_TARGET_DRIFT')
        return self.binding

    def receiver(self, verb, digest, body=None):
        reply = exchange({'verb': verb, 'digest': digest, 'binding': self.binding}, body)
        need(reply['binding'] == self.binding, 'LOCAL_TARGET_DRIFT')
        result = reply['result']
        err = result.get('error')
        if err is not None:
            safe = err if isinstance(err, str) and re.fullmatch('[A-Z_]{1,48}', err) else 'RECEIVER_ERROR'
            raise Refused('TARGET_' + safe)
        return result

    def install(self, body, digest):
        need(body['binding'] == self.identity(), 'LOCAL_TARGET_DRIFT')
        for kind, path in (('runtime', F.runtime), ('employee', F.employee)):
            pin = body[kind + '_sha256']
            with path.open('rb') as stream:
                size = os.fstat(stream.fileno()).st_size
                result = self.receiver('upload-' + kind, pin, stream)
            need(result == {'bytes': size, 'sha256': pin}, 'TRANSFER_RECEIPT')
        need(self.receiver('apply', digest, canon(body).encode()) == {'applied': digest}, 'APPLY_RECEIPT')

    def inspect_release(self, digest):
        facts = self.receiver('inspect', digest)
        facts['binding'] = self.identity()
        return facts


def atomic(path, value):
    with tempfile.NamedTemporaryFile(dir=STATE, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def operators(create=False):
    if create and not TOKENS.exists():
        need(not DB.exists(), 'MISSING_OPERATOR_STORE')
        atomic(TOKENS, canon({name: secrets.token_urlsafe(32) for name in ROLES}).encode())
    s = TOKENS.lstat()
    need(stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o600 and s.st_uid == SERVER_UID, 'OPERATOR_STORE')
    data = json.loads(TOKENS.read_bytes())
    need(set(data) == set(ROLES) and len(set(data.values())) == len(ROLES) and
         all(isinstance(v, str) and re.fullmatch('[A-Za-z0-9_-]{43}', v) for v in data.values()), 'OPERATOR_STORE')
    return data


def serve():
    target = Seat()
    registration = dict(target=TARGET, binding=target.binding, **PINS)

    def source():
        need(json.loads(Path('/trusted/registration.json').read_bytes()) == TARGET, 'REGISTERED_TARGET')
        need(file_hash(F.configuration_db) == T05, 'T05_SNAPSHOT')
        return candidate(F, registration)

    by_token = {token: ROLES[role] for role, token in operators(create=True).items()}
    body = source()
    ledger = Ledger(DB)
    ledger.enroll(TARGET, target.binding)
    ledger.stage(body)
    with admin_api(Control(ledger, source, target), by_token.get, F.configuration_db) as http:
        atomic(PORT, str(http.server_port).encode())
        print(json.dumps({'ready': True, 'digest': key(body), 'target': TARGET,
                          'binding': target.binding, 'http_interface': 'container-loopback-only'}, sort_keys=True), flush=True)
        http.serve_forever()


def api(role, operation, digest=None, timeout=200):
    conn = http.client.HTTPConnection('127.0.0.1', int(PORT.read_text()), timeout=timeout)
    headers = {}
    if role is not None:
        headers['Authorization'] = 'Bearer ' + operators()[role]
    write = operation in ('approve', 'deploy')
    if write:
        headers['Content-Type'] = 'application/json'
    try:
        conn.request('POST' if write else 'GET', ENDPOINT + ('/' + operation if write else ''),
                     json.dumps({'digest': digest}) if write else None, headers)
        response = conn.getresponse()
        raw = response.read(16385)
        need(len(raw) <= 16384, 'HTTP_RESPONSE')
        return response.status, json.loads(raw)
    finally:
        conn.close()


def public(view):
    body = view['release']
    need(key(body) == view['digest'] and body['target'] == TARGET, 'HTTP_RELEASE')
    result = {name: view[name] for name in ('digest', 'approved_by', 'deployment')}
    result.update({name: body[name] for name in ('binding', 'target', 'config_revision', 'config_approval',
                  'runtime_sha256', 'employee_sha256', 'runtime_manifest', 'employee_manifest', 'cli_version')})
    if view['last_receipt'] is not None:
        result['im_online'] = view['last_receipt']['im_online']
    return result


def expect(role, operation, expected, digest=None, error=None):
    status, result = api(role, operation, digest)
    if (status != expected or (error is not None and result != {'error': error})):
        code = result.get('error')
        safe_code = code if isinstance(code, str) and re.fullmatch('[A-Z_]{1,64}', code) else 'UNEXPECTED'
        raise Refused(f'HTTP_{status}_{safe_code}')
    return {'role': role, 'operation': operation, 'status': status, 'error': error}


def cli(args):
    if args == ['health']:
        need(api(None, 'review', timeout=1) == (401, {'error': 'UNAUTHENTICATED'}), 'HTTP_HEALTH')
        return None
    if args == ['journal']:
        with sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True) as db:
            return {'journal': [dict(event=e, actor=a, digest=d) for e, a, d in db.execute(
                'SELECT event,actor,digest FROM journal ORDER BY id')]}
    if args in (['status'], ['preflight']):
        status, data = api('viewer', 'review')
        need(status == 200, 'HTTP_REVIEW')
        info = public(data)
        if args == ['status']:
            return info
        need(info['approved_by'] is None and info['deployment'] is None, 'NOT_FRESH')
        info['http'] = [expect(None, 'review', 401, error='UNAUTHENTICATED'),
                        {'role': 'viewer', 'operation': 'review', 'status': 200, 'error': None},
                        expect('viewer', 'approve', 403, info['digest'], 'FORBIDDEN'),
                        expect('publisher', 'approve', 409, '0' * 64, 'STALE'),
                        expect('deployer', 'deploy', 409, info['digest'], 'NOT_APPROVED')]
        return info
    if len(args) == 2 and args[0] in ('approve', 'deploy') and re.fullmatch('[a-f0-9]{64}', args[1]):
        operation, digest = args
        role = 'publisher' if operation == 'approve' else 'deployer'
        status, view = api(role, operation, digest)
        if status != 200:
            code = view.get('error')
            need(isinstance(code, str) and re.fullmatch('[A-Z_]{1,64}', code), 'HTTP_FAILURE')
            raise Refused(f'HTTP_{status}_{code}')
        info = public(view)
        need(info['digest'] == digest, 'HTTP_RELEASE')
        return dict(info, http={'role': role, 'operation': operation, 'status': status})
    raise Refused('USAGE: health | status | journal | preflight | approve DIGEST | deploy DIGEST')


if __name__ == '__main__':
    os.umask(0o077)
    need((os.getuid(), os.getgid()) == (SERVER_UID, SEAT_GID), 'SERVER_UID')
    try:
        if sys.argv[1:] == ['serve']:
            serve()
        else:
            output = cli(sys.argv[1:])
            if output is not None:
                print(json.dumps(output, sort_keys=True))
    except Refused as e:
        sys.exit(str(e))
