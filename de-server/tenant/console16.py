"""DE-Server enterprise directory API. No message proxy or chat permission."""
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from bridge16 import DirectoryBridge
from org16 import Org


def send_snapshot(payload):
    request = Request(os.environ['DE_IM_URL'].rstrip('/') + '/sync', json.dumps(payload).encode(),
                      {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + os.environ['DE_INTERNAL_TOKEN']})
    with urlopen(request, timeout=8) as response:
        result = json.load(response)
        if not isinstance(result, dict) or 'error' in result or result.get('ok') is False:
            raise OSError('IM_SYNC_REJECTED')


def serve(address, data, bootstrap, send=send_snapshot, *, password_login=False):
    from login16 import Login
    login=Login(data) if password_login else None
    org = Org(data/'org.sqlite', bootstrap, fleet_path=data/'fleet.sqlite')
    bridge = DirectoryBridge(org)
    from provision16 import Provision
    control = Provision(data)
    lock = threading.Lock()
    revision = 0

    def reconcile_expiry():
        # Never wait for an occupied worker under the console write lock.
        for slot in control.fleet.active_grants():
            try:
                with lock:
                    stamp=revision
                live=control.check(slot,probe=True)
                if live.get('status')!='paused' or live.get('leaseExpired') is not True:continue
                with lock:
                    # Discard stale observations, including a pause/resume round trip.
                    if stamp!=revision or control.fleet.get(slot['tenant'],slot['id'])!=slot:continue
                    control.fleet.change(slot['tenant'],slot['id'],'running','paused')
            except (OSError,ValueError,KeyError):continue

    def sync(tenant):
        try:
            def apply(payload):
                send(payload)
                active = {m['id'] for m in payload['members'] if m['active']}
                control.suspend_revoked(tenant, active)
            bridge.push(tenant, apply)
            return 'synced'
        except (OSError, ValueError, TimeoutError):
            return 'pending'

    def dispatch(token, op, body):
        nonlocal revision
        if op=='setBaseUrl':
            if org.auth(token)['role']!='platform':raise ValueError('FORBIDDEN')
            return control.provider.configure(body)
        if op in ('sync','onboard','retry','inspect','pause','resume','retire','grantModel','revokeModel','rotateKey','switchSkill','installSkill'):
            actor = org.scoped_operator(token, body)
            if op != 'inspect':
                revision += 1
            tenant = actor['tenant']
            args = body
            args.pop('tenantId')
            if op == 'sync':
                if args:
                    raise ValueError('INVALID_REQUEST')
                return dict(sync=sync(tenant))
            if op in ('onboard','retry','resume') and tenant in bridge.pending():
                raise ValueError('SYNC_PENDING')
            # Provision's internal capability only; no tenant principal or token.
            return control.dispatch(dict(actor, role='admin'), op, args, bridge.snapshot(tenant))
        result = org.dispatch(token, op, body)
        tenant = body.get('tenantId')
        if op == 'state':
            actor = dict(org.auth(token), tenant=tenant)
            result['provider'] = control.provider.state()
            if tenant is None:
                return dict(result, actor=actor)
            result['employees'] = control.fleet.list(tenant)
            result['localModels'] = control.models
            result['remoteModels'] = control.remote_models(tenant)
            result['dshWorkspaceModels'] = control.workspace_models(tenant)
            result['pluginCatalog'] = control.catalog
            status = 'pending' if tenant in bridge.pending() else 'synced'
            result['tenants'][0]['sync'] = status
            return dict(result, actor=actor, sync=status)
        revision += 1
        status = sync(tenant or result['id'])
        return result if op == 'createTenant' else dict(result, sync=status)

    def unique_object(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('INVALID_REQUEST')
        return obj

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def log_message(self, *args):
            pass

        def reply(self, code, result):
            data = json.dumps(result).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == '/':
                data = Path(__file__).with_name('admin16.html').read_bytes()
                self.send_response(200)
                self.send_header('Content-Type','text/html; charset=utf-8')
                self.send_header('Cache-Control','no-store')
                self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
                self.send_header('Content-Length',str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path == '/health':
                return self.reply(200, dict(service='DE-Server', version='1.6-dev'))
            self.reply(404, dict(error='NOT_FOUND'))

        def do_POST(self):
            if not re.fullmatch('/api/[A-Za-z]+', self.path):
                return self.reply(404, dict(error='NOT_FOUND'))
            auth = self.headers.get('Authorization','')
            if self.path=='/api/login' and login:
                auth=''
            elif not auth.startswith('Bearer ') or len(self.headers.get_all('Authorization',[])) != 1:
                return self.reply(403, dict(error='FORBIDDEN'))
            try:
                size = int(self.headers.get('Content-Length','0'))
                if not 0 < size <= 65536 or self.headers.get_content_type() != 'application/json':
                    raise ValueError('INVALID_REQUEST')
                body = json.loads(self.rfile.read(size), object_pairs_hook=unique_object)
                if not isinstance(body, dict):
                    raise ValueError('INVALID_REQUEST')
                with lock:
                    op=self.path[5:]
                    result=login.request(op,auth[7:],body) if login else None
                    if result is None:result=dispatch(bootstrap if login else auth[7:],op,body)
                self.reply(200, result)
            except (ValueError, RecursionError) as exc:
                code = str(exc) if re.fullmatch('[A-Z_]+', str(exc)) else 'INVALID_REQUEST'
                self.reply({'FORBIDDEN':403,'LOGIN_FAILED':403,'LOGIN_LIMIT':429,'SESSION_EXPIRED':403,'NOT_FOUND':404,'ACTIVE_EMPLOYEES':409,'STORAGE_ERROR':503}.get(code,400),dict(error=code))

    server = ThreadingHTTPServer(address, Handler)
    def retry():
        with lock:
            for slot in control.pending_models():
                try:control.finish_revoke(slot)
                except (ValueError,OSError,KeyError):pass
            for key in bridge.pending():
                sync(key)
    server.reconcile_expiry = reconcile_expiry
    server.retry = retry
    return server


if __name__ == '__main__':
    os.umask(0o077)
    token = os.environ['DE_BOOTSTRAP_TOKEN']
    if min(len(token),len(os.environ['DE_INTERNAL_TOKEN'])) < 32 or not os.environ['DE_IM_URL']:
        raise SystemExit('INVALID_CONFIG')
    server = serve(('0.0.0.0',8080),Path('/data'),token,password_login=True)
    def reconcile():
        import time
        while True:
            server.retry()
            time.sleep(15)
    def leases():
        import time,logging
        while True:
            try:server.reconcile_expiry()
            except Exception:logging.warning('LEASE_RECONCILE_FAILED')
            time.sleep(10)
    threading.Thread(target=leases,daemon=True).start()
    threading.Thread(target=reconcile,daemon=True).start()
    import signal
    def stop(signum,frame):
        threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,stop)
    server.daemon_threads=False
    with server:server.serve_forever(poll_interval=.2)
