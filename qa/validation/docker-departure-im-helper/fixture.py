"""Container-only synthetic peer: no real native implementation, stop or storage writes."""
import http.server
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from hashlib import sha256

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ENTRY = ('/usr/bin/python3.12', '-IB', '/helper/retire_im.py')
D = dict(tenant='fixture-tenant', workspace='fixture-workspace', employee='fixture-employee', host='fixture-host',
         instance='fixture-instance', revision=7, digest='a' * 64, computer='fixture-device', room='fixture-room')
IDENT = dict(container_id='b' * 64, image_id='sha256:' + 'c' * 64, generation='d' * 32, resources_sha256='e' * 64)
SNAPSHOT = dict(deployment=D, **IDENT)
OWNER, MANAGER, IMPERSONATOR = 'fixture-owner', 'fixture-manager', 'wrong-member'
TOKENS = {'manage_session': 'A' * 43, 'member_session': 'B' * 43}
PAIR_TOKENS = {'manage_session': 'C' * 43, 'member_session': 'D' * 43}
FORMATS = {'execute': 'de-docker-retire/1', 'status': 'de-docker-retire-status/1'}


def canon(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf8')


def pin(raw):
    return sha256(raw).hexdigest()


def stamp(offset=0):
    return datetime.fromtimestamp(int(time.time()) + offset, tz=timezone.utc).isoformat().replace('+00:00', 'Z')


def frame(key, field, obj):
    return {field: obj, 'signature': key.sign(canon(obj)).hex()}


def make(variant):
    t = {k: v for k, v in D.items() if k not in ('revision', 'digest', 'computer', 'room')}
    scope = dict(target=t, revision=D['revision'], digest=D['digest'])
    controller = Ed25519PrivateKey.generate()
    executor = Ed25519PrivateKey.generate()
    common = dict(im_base='http://127.0.0.1:18443', model_base='http://127.0.0.1:18444/v1',
                  public=controller.public_key().public_bytes_raw().hex())
    approval = dict(scope, **common, owner=OWNER)
    boot = dict(scope, **common, computer=D['computer'], room=D['room'], device_token='E' * 43)
    pairid = '9' * 32
    attempt = dict(scope, request_id=pairid, approval_pin=pin(canon(approval)), owner=OWNER)
    paired = dict(scope, request_id=pairid, owner=OWNER, computer=D['computer'], room=D['room'], format='de-paired/1')
    secrets = PAIR_TOKENS if variant == 'pair-sessions' else TOKENS
    grant = dict(format='de-docker-im-grant/1', grant_id='6' * 32, owner=OWNER, manager=MANAGER, public=common['public'],
                 executor_public=executor.public_key().public_bytes_raw().hex(), engine_id='fixture-engine', relay_id='8' * 64,
                 relay_started_at=stamp(-15), snapshot_sha256=pin(canon(SNAPSHOT)), sessions_sha256=pin(canon(secrets)))
    expires = int(time.time()) + 80
    ticket = dict(format=FORMATS['execute'], snapshot=SNAPSHOT, request_id='7' * 32, grant_id=grant['grant_id'], expires=expires)
    proof = dict(IDENT, format='de-docker-im-stopped/1', snapshot_sha256=grant['snapshot_sha256'],
                 request_id=ticket['request_id'], grant_id=grant['grant_id'], engine_id=grant['engine_id'],
                 relay_id=grant['relay_id'], relay_started_at=grant['relay_started_at'], started_at=stamp(-12),
                 finished_at=stamp(-3), worker_state='exited', native_fence='exclusive-native-writers/1',
                 native_fence_sha256=pin(b'fixture-only|no external socket or writer'), expires=expires)
    if variant == 'running': proof.update(worker_state='running')
    if variant == 'no-fence': proof.update(native_fence='operator-says-so')
    if variant == 'mismatched-worker': proof.update(container_id='0' * 64)
    if variant == 'expired-stop': proof.update(expires=int(time.time()) - 1)
    proof_frame = frame(controller if variant == 'wrong-stop-signer' else executor, 'proof', proof)
    stop = {} if variant == 'missing-stop' else {'stopped.json': proof_frame}
    gdir = {} if variant == 'pair-only' else {'grant.json': grant}
    done = {} if variant == 'pair-incomplete' else {'done.json': dict(receipt=paired, boot_sha256=pin(canon(boot)))}
    if variant == 'boot-drift': boot['room'] = 'other-room'
    state = {'workspace.lock': None, 'workspace.json': dict(format='de-docker-im-workspace/1', workspace=D['workspace'])}
    if variant == 'torn-claim': state[slot() + '.agent_stopped.json'] = None
    dirs = {'boot-data': {'boot.json': boot}, 'pair-grant': {'approval.json': approval, 'sessions.json': PAIR_TOKENS,
                                                          'attempt.json': attempt, **done},
            'retirement-secrets': {'sessions.json': secrets}, 'retirement-grant': gdir,
            'retirement-state': state, 'stopped-proof': stop}
    action = frame(controller, 'ticket', ticket)
    if variant == 'bad-controller-signature': action['signature'] = '0' * 128
    return dict(files=dirs, action=action, status=frame(controller, 'ticket', dict(ticket, format=FORMATS['status'])),
                replay=frame(controller, 'ticket', dict(ticket, request_id='5' * 32)),
                foreign_status=frame(controller, 'ticket', dict(ticket, format=FORMATS['status'], request_id='5' * 32)),
                admission=dict(snapshot=SNAPSHOT), proof_sha256=pin(canon(proof_frame)),
                grant_id=grant['grant_id'], request_id=ticket['request_id'], snapshot_sha256=grant['snapshot_sha256'])


def slot():
    return pin(canon([D['workspace'], D['employee']]))


def emit(value):
    print(canon(value).decode(), flush=True)


def state_read():
    return {p.name: json.loads(p.read_bytes()) if p.stat().st_size else None
            for p in Path('/retirement-state').iterdir() if p.name.startswith(slot() + '.')}


def seed(variant, dirs):
    for name, values in dirs.items():
        p = Path('/fixture-root') / variant / name
        p.mkdir(parents=True, mode=0o700)
        for leaf, obj in values.items():
            with (p / leaf).open('xb') as f:
                f.write(canon(obj) if obj is not None else b'')
                f.flush()
                os.fsync(f.fileno())
        if variant == 'bad-mode' and name == 'retirement-secrets':
            (p / 'sessions.json').chmod(0o644)
        if variant == 'symlink-proof' and name == 'stopped-proof':
            (p / 'stopped.json').unlink()
            (p / 'stopped.json').symlink_to('backing.json')
        fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def run_fixture(variant):
    lock = threading.Lock()
    stop = threading.Event()
    revoked, departed = False, False
    calls = []
    counters = dict(member=0, manager=0)
    ports = {n for _, n in __import__('socket').if_nameindex()}
    assert ports == {'lo'}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def route(self, method):
            nonlocal revoked, departed
            path = self.path
            credential = self.headers.get('Authorization')
            principal = ('manage' if credential == 'Bearer ' + TOKENS['manage_session'] else
                         'member' if credential == 'Bearer ' + TOKENS['member_session'] else 'invalid')
            row = dict(method=method, path=path, role=principal, workspace_ok=self.headers.get('X-Company-Id') == D['workspace'])
            with lock:
                calls.append(row)
                data, status = {}, 200
                if not row['workspace_ok'] or principal == 'invalid':
                    status = 403
                elif method == 'GET' and path == '/api/auth/me':
                    who = MANAGER if principal == 'manage' else OWNER
                    key = 'manager' if principal == 'manage' else 'member'
                    counters[key] += 1
                    if (variant == 'wrong-owner' and principal == 'member' or
                        variant == 'swapped-owner' and principal == 'member' and counters[key] == 2 or
                        variant == 'wrong-manager' and principal == 'manage'):
                        who = IMPERSONATOR
                    data = dict(user=dict(id=who, isAdmin=False), activeCompanyId=D['workspace'],
                                companies=[dict(id=D['workspace'], role='admin' if principal == 'manage' else 'member')])
                elif method == 'GET' and path == '/api/computers' and principal == 'manage':
                    data = [] if revoked and variant != 'device-still-listed' else [
                        dict(id=D['computer'], company_id=D['workspace'], revoked_at=None, kind='vps',
                             status='online', paired_at=stamp(-20), last_seen_at=stamp(-99 if variant == 'stale-device' else -2))]
                elif method == 'GET' and path == '/api/participants' and principal == 'member':
                    data = [dict(id=OWNER, kind='human', computerId=None, departedAt=None),
                            dict(id=D['employee'], kind='agent', computerId=D['computer'],
                                 departedAt=stamp() if departed and variant != 'tombstone-missing' else None)]
                    if variant == 'device-assigned-twice':
                        data += [dict(id='fixture-sibling', kind='agent', computerId=D['computer'], departedAt=None)]
                elif method == 'GET' and path == '/api/conversations' and principal == 'member':
                    data = [] if departed and variant != 'dm-still-visible' else [
                        dict(id=D['room'], kind='direct', members=[D['employee'], 'not-the-owner' if variant == 'wrong-dm' else OWNER])]
                elif method == 'GET' and path == f'/api/conversations/{D["room"]}/messages?limit=100' and principal == 'member':
                    data = [dict(id='message-one', conversationId=D['room'], authorId=OWNER, kind='text',
                                 sequence=1, body='owned fixture message', quotedMessageId=None, quoted=None),
                            dict(id='message-two', conversationId=D['room'], authorId=D['employee'], kind='text',
                                 sequence=2, body='changed' if departed and variant == 'history-changed' else 'fixture reply',
                                 quotedMessageId='message-one', quoted=dict(id='message-one', sequence=1, authorId=OWNER,
                                                                           kind='text', body='owned fixture message'))]
                elif method == 'DELETE' and path == f'/api/computers/{D["computer"]}' and principal == 'manage':
                    row['stages'] = sorted(state_read())
                    revoked = True
                    if variant == 'crash-after-revoke':
                        stop.set()
                        # Hold this response until the harness force-kills only the synthetic helper child.
                        time.sleep(18)
                        return
                    if variant == 'lost-device-response':
                        self.close_connection = True
                        return
                    data = dict(ok=True)
                elif method == 'DELETE' and path == f'/api/agents/{D["employee"]}' and principal == 'manage' and revoked:
                    row['stages'] = sorted(state_read())
                    departed = True
                    data = dict(ok=True, departedAt=stamp())
                    if variant == 'lost-agent-response':
                        self.close_connection = True
                        return
                else:
                    status = 404
            raw = canon(data)
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self): self.route('GET')
        def do_DELETE(self): self.route('DELETE')

    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 18443), Handler)
    workspace_lock = None
    if variant == 'busy':
        workspace_lock = open('/retirement-state/workspace.lock', 'rb')
        fcntl.flock(workspace_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    emit({'ready': True})
    for line in sys.stdin.buffer:
        cmd = json.loads(line)
        if cmd['op'] == 'state':
            emit(dict(calls=calls, records=state_read(), revoked=revoked, departed=departed))
        elif cmd['op'] == 'exit':
            if workspace_lock is not None:
                workspace_lock.close()
            return
        elif cmd['op'] == 'crash':
            proc = subprocess.Popen((*ENTRY, 'execute'), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            proc.stdin.write(canon(cmd['frame'])); proc.stdin.close(); proc.stdin = None
            assert stop.wait(10), 'fixture DELETE not reached'
            proc.send_signal(signal.SIGKILL)
            out, err = proc.communicate(timeout=10)
            emit(dict(exit=proc.returncode, stdout=out.decode(), stderr=err.decode()))
        else:
            raise AssertionError('unknown fixture command')


if __name__ == '__main__':
    os.umask(0o077)
    mode, variant = sys.argv[1:]
    if mode == 'make': emit(make(variant))
    elif mode == 'seed': seed(variant, json.load(sys.stdin))
    elif mode == 'peer': run_fixture(variant)
    else: raise AssertionError('unknown fixture mode')
