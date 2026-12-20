"""DE-Server enterprise directory API. No message proxy or chat permission."""
import json
import os
import re
import threading
import ssl
from nodes20 import Registry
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
    nodes = Registry(org)
    installations=None
    if os.getenv('DE_NODE_INSTALL')=='1':
        from nodeinstall20 import Installations
        installations=Installations(org)
    from provision16 import Provision
    control = Provision(data)
    migrations=None
    governance=None
    deployment=None
    tasks=None
    if os.getenv('DE_NODE_IMAGE'):
        from nodetasks20 import Tasks
        from placement20 import Placement
        if not os.getenv('DE_NODE_TASK_KEY_FILE') or not os.getenv('DE_SERVER_TLS_CERT'):
            raise ValueError('NODE_CONFIG')
        tasks=Tasks(org)
        deployment=Placement(control.fleet,tasks,os.environ['DE_NODE_IMAGE'])
        def allocate(tenant,node):
            from nodes20 import now,OFFLINE_AFTER
            with org._tx() as db:
                row=db.execute('SELECT seen,report FROM nodes20 WHERE tenant=? AND id=? AND revoked=0',(tenant,node)).fetchone()
                if not row or not row['seen'] or now()-row['seen']>=OFFLINE_AFTER:raise ValueError('NODE_OFFLINE')
                report=json.loads(row['report'])
                if report['dockerStatus']!='running' or report['memoryAvailable']<536870912 or report['diskAvailable']<1073741824:
                    raise ValueError('NO_CAPACITY')
                return deployment.image
        control.allocate_node=allocate
        control.submit_node=deployment.submit
        control.revoke_node=deployment.revoke
        from governance24 import Governance
        governance=Governance(deployment,control.provider)
        from migration23 import Migrations
        migrations=Migrations(deployment,allocate)
    # No live migration entry until the copy/activation phases are available.
    if migrations:
        if os.getenv('DE_MIGRATION_MODE')=='isolated-cutover-test':
            transfer_key=os.environ['DE_TRANSFER_KEY']
            if len(transfer_key)<32 or transfer_key==os.environ['DE_INTERNAL_TOKEN']:raise ValueError('TRANSFER_CONFIG')
            def rotate(packet):
                req=Request(os.environ['DE_IM_URL'].rstrip('/')+'/transfer-runtime',json.dumps(packet).encode(),
                    {'Content-Type':'application/json','Authorization':'Bearer '+transfer_key})
                with urlopen(req,timeout=8) as reply:return json.load(reply)
            migrations.rotate=rotate
        migrations.copy_enabled=bool(migrations.rotate or os.getenv('DE_MIGRATION_MODE')=='isolated-copy-test')
        migrations.freeze_enabled=migrations.copy_enabled or os.getenv('DE_MIGRATION_MODE')=='isolated-freeze-test'
    migration_qa=bool(migrations and (migrations.freeze_enabled or os.getenv('DE_MIGRATION_MODE')=='isolated-pause-test'))

    def collect_receipts():
        if deployment is None:return
        try:deployment.reconcile()
        finally:
            if governance:governance.reconcile()
            if migrations:migrations.reconcile()
    lock = threading.Lock()
    revision = 0

    observed = {}

    def reconcile_expiry():
        from provision16 import post
        # Never wait for an occupied worker under the console write lock.
        if deployment:
            with lock:collect_receipts()
        for slot in control.fleet.active_grants():
            if slot['profile'].get('nodeId'):continue
            try:
                with lock:
                    stamp=revision
                live=control.check(slot,probe=True)
                with lock:
                    # Discard stale observations, including a pause/resume round trip.
                    if stamp!=revision or control.fleet.get(slot['tenant'],slot['id'])!=slot:continue
                    t,key=slot['tenant'],slot['id']
                    observed[t,key]='reconnecting' if live.get('reconnecting') else live['status']
                    if live['status']=='paused' and live.get('leaseExpired'):
                        control.fleet.change(t,key,'running','paused')
                    elif not live.get('resident') and live.get('runtimeRefreshDue') and not live.get('leaseExpired'):
                        if not any(m['id']==slot['owner'] and m['active'] for m in bridge.snapshot(t)['members']):continue
                        profile=slot['profile']
                        binding=post(os.environ['DE_IM_URL'],'enroll',dict(tenant=t,employee=key,
                                     owner=slot['owner'],name=profile['name'],role=profile['role']),timeout=5)
                        refreshed=post(slot['url'],'refreshRuntime',dict(binding,tenant=t,employee=key,owner=slot['owner']),timeout=5)
                        if refreshed.get('employee')!=key or refreshed.get('status')!='running':raise ValueError('STATE_MISMATCH')
                        observed[t,key]='running'
            except (OSError,ValueError,KeyError):
                with lock:
                    if stamp==revision:observed[slot['tenant'],slot['id']]='unknown'
                continue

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
        if op in ('nodeInstall','nodeInstallList','nodeInstallRetry'):
            if not installations:raise ValueError('INSTALL_DISABLED')
            return installations.admin(token,op,body)
        if op in ('nodeMigrate','nodeAbortMigration'):
            if not migration_qa or not migrations:raise ValueError('MIGRATION_DISABLED')
            tenant=org.scoped_operator(token,body)['tenant']
            if tenant in bridge.pending():raise ValueError('SYNC_PENDING')
            if not isinstance(body.get('id'),str):raise ValueError('INVALID_REQUEST')
            slot=control.fleet.get(tenant,body['id'])
            if not any(m['id']==slot['owner'] and m['active'] for m in bridge.snapshot(tenant)['members']):raise ValueError('FORBIDDEN')
            revision+=1
            if op=='nodeAbortMigration':return migrations.abort(tenant,body)
            return migrations.begin(tenant,body)
        if op=='clientProfile':
            from profile20 import issue
            return issue(org,token,body)
        if op in ('nodeInvite','nodeList','nodeRevoke'):
            if deployment and op=='nodeRevoke':
                tenant=org.scoped_operator(token,body)['tenant']
                if migrations and migrations.reserved(tenant,body.get('nodeId')):raise ValueError('NODE_BUSY')
                if any(e.get('nodeId')==body.get('nodeId') and e['status']!='retired' for e in control.fleet.list(tenant)):
                    raise ValueError('ACTIVE_EMPLOYEES')
            result=nodes.admin(token,op,body)
            if op=='nodeList' and installations:result['installEnabled']=True
            return result
        if op=='setBaseUrl':
            if org.auth(token)['role']!='platform':raise ValueError('FORBIDDEN')
            return control.provider.configure(body)
        if op in ('replaceKey','archiveEmployee','kbPolicy','retryKnowledge'):
            tenant=org.scoped_operator(token,body)['tenant']
            if not governance or not isinstance(body.get('id'),str):raise ValueError('INVALID_REQUEST')
            if migrations and migrations.busy(tenant,body['id']):raise ValueError('NODE_BUSY')
            if op in ('kbPolicy','retryKnowledge'):
                slot=control.fleet.get(tenant,body['id']);upstream=None
                if body.get('libraries') or op=='retryKnowledge':
                    if tenant in bridge.pending():raise ValueError('SYNC_PENDING')
                    with org._tx() as db:
                        link=db.execute('SELECT w.orgKey FROM im_wey w JOIN org16_people p ON p.id=w.person WHERE p.org=? AND p.id=? AND p.enabled=1',(tenant,slot['owner'])).fetchone()
                    if not link and op=='kbPolicy':raise ValueError('ACCOUNT_NOT_BOUND')
                    upstream=link['orgKey'] if link else None
                revision+=1
                method=governance.retry_knowledge if op=='retryKnowledge' else governance.knowledge
                return method(tenant,{k:v for k,v in body.items() if k!='tenantId'},upstream)
            if op=='replaceKey':
                slot=control.fleet.get(tenant,body['id'])
                if tenant in bridge.pending() or not any(x['active'] and x['id']==slot['owner'] for x in bridge.snapshot(tenant)['members']):raise ValueError('FORBIDDEN')
            revision+=1
            return governance.begin(tenant,op,{k:v for k,v in body.items() if k!='tenantId'})
        if op in ('sync','onboard','retry','inspect','pause','resume','retire','grantModel','revokeModel','rotateKey','switchSkill','installSkill'):
            actor = org.scoped_operator(token, body)
            if op != 'inspect':
                revision += 1
            tenant = actor['tenant']
            if migrations and isinstance(body.get('id'),str) and migrations.busy(tenant,body['id']):raise ValueError('NODE_BUSY')
            if governance and isinstance(body.get('id'),str) and governance.busy(tenant,body['id']):raise ValueError('NODE_BUSY')
            args = body
            args.pop('tenantId')
            if op == 'sync':
                if args:
                    raise ValueError('INVALID_REQUEST')
                return dict(sync=sync(tenant))
            if op in ('onboard','retry','resume','grantModel') and tenant in bridge.pending():
                raise ValueError('SYNC_PENDING')
            # Provision's internal capability only; no tenant principal or token.
            return control.dispatch(dict(actor, role='admin'), op, args, bridge.snapshot(tenant))
        result = org.dispatch(token, op, body)
        tenant = body.get('tenantId')
        if op == 'state':
            actor = dict(org.auth(token), tenant=tenant)
            result['provider'] = control.provider.state()
            if tenant is None:
                result['clientProfiles']=bool(os.getenv('DE_PROFILE_SIGNER') and os.getenv('DE_PROFILE_ORIGINS'))
                return dict(result, actor=actor)
            if deployment:
                inventory=nodes.admin(token,'nodeList',dict(tenantId=tenant))['nodes']
                result['migrationEnabled']=migration_qa
                result['deploymentNodes']=[dict(id=n['nodeId'],name=n['name']) for n in inventory
                    if n['status']=='online' and n['report']['dockerStatus']=='running']
            result['employees'] = control.fleet.list(tenant)
            for employee in result['employees']:
                if employee.get('nodeId'):
                    if migrations:employee['migration']=migrations.state(tenant,employee['id'])
                    place=deployment.state(tenant,employee['id']) if deployment else None
                    status=next((n['status'] for n in inventory if n['nodeId']==employee['nodeId']),'offline') if deployment else 'offline'
                    employee['runtimeStatus']='unknown' if status!='online' else (place['stage'] if place else 'pending')
                    if governance:employee.update(governance.public(tenant,employee['id']))
                    if place:employee.update(taskId=place['task'],taskError=place['error'],taskStage=place['stage'])
                elif employee['status']=='running':
                    employee['runtimeStatus']=observed.get((tenant,employee['id']),'unknown')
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
                return self.reply(200, dict(service='DE-Server', version='2.0.0-beta.3',snapshotSchema=1))
            self.reply(404, dict(error='NOT_FOUND'))

        def do_POST(self):
            node=self.path in ('/node/register','/node/recover','/node/report','/node/poll','/node/receipt','/node/chunk')
            if (node or self.path.startswith('/api/nodeInstall') or self.path in ('/api/retryKnowledge','/api/kbPolicy','/api/replaceKey','/api/archiveEmployee','/api/nodeMigrate','/api/nodeAbortMigration','/api/nodeInvite','/api/nodeRevoke','/api/nodeList','/api/nodeProbe','/api/clientProfile')) and not isinstance(self.connection,ssl.SSLSocket):
                return self.reply(403,dict(error='NODE_TLS_REQUIRED'))
            if not node and not re.fullmatch('/api/[A-Za-z]+', self.path):
                return self.reply(404, dict(error='NOT_FOUND'))
            auth = self.headers.get('Authorization','')
            if node or (self.path=='/api/login' and login):
                auth=''
            elif not auth.startswith('Bearer ') or len(self.headers.get_all('Authorization',[])) != 1:
                return self.reply(403, dict(error='FORBIDDEN'))
            try:
                size = int(self.headers.get('Content-Length','0'))
                if not 0 < size <= 65536 or self.headers.get_content_type() != 'application/json':
                    raise ValueError('INVALID_REQUEST')
                if 'Transfer-Encoding' in self.headers or len(self.headers.get_all('Content-Length',[]))!=1:raise ValueError('INVALID_REQUEST')
                raw=self.rfile.read(size)
                body=json.loads(raw, object_pairs_hook=unique_object)
                if not isinstance(body, dict):
                    raise ValueError('INVALID_REQUEST')
                if node:
                    signatures=self.headers.get_all('X-Node-Signature',[])
                    if len(signatures)>1:raise ValueError('INVALID_REQUEST')
                    handler=tasks if self.path in ('/node/poll','/node/receipt','/node/chunk') else nodes
                    if handler is None:return self.reply(404,dict(error='NOT_FOUND'))
                    result=handler.receive(self.path,body,raw,signatures[0] if signatures else None)
                    if self.path=='/node/receipt':
                        with lock:collect_receipts()
                    return self.reply(200,result)
                with lock:
                    op=self.path[5:]
                    result=login.request(op,auth[7:],body) if login else None
                    principal=bootstrap if login else auth[7:]
                    if op=='nodeProbe':
                        if set(body)!={'tenantId','target'}:raise ValueError('INVALID_REQUEST')
                        tenant=org.scoped_operator(principal,body)['tenant']
                    elif result is None:result=dispatch(principal,op,body)
                if op=='nodeProbe':
                    from preflight20 import probe
                    result=probe(tenant,body['target'])
                    with lock:
                        if login:login.request(op,auth[7:],body)
                        org.scoped_operator(principal,body)
                self.reply(200, result)
            except (ValueError, RecursionError) as exc:
                code = str(exc) if re.fullmatch('[A-Z_]+', str(exc)) else 'INVALID_REQUEST'
                conflict={'ASSIGNMENT_CONFLICT','REQUEST_CONFLICT','RECEIPT_CONFLICT','STALE_REPORT','NODE_EXISTS','NODE_BUSY','ACTIVE_EMPLOYEES','NO_CAPACITY'}
                self.reply(409 if code in conflict else {'NODE_OFFLINE':503,'FORBIDDEN':403,'LOGIN_FAILED':403,'LOGIN_LIMIT':429,'SESSION_EXPIRED':403,'NOT_FOUND':404,'STORAGE_ERROR':503}.get(code,400),dict(error=code))

    def retry():
        with lock:
            for slot in control.pending_models():
                try:control.finish_revoke(slot)
                except (ValueError,OSError,KeyError):pass
            for key in bridge.pending():
                sync(key)
    class ConsoleServer(ThreadingHTTPServer):
        def __init__(self):
            super().__init__(address, Handler)
            self.installations = installations
            self.reconcile_expiry = reconcile_expiry
            self.retry = retry
    return ConsoleServer()


if __name__ == '__main__':
    os.umask(0o077)
    token = os.environ['DE_BOOTSTRAP_TOKEN']
    if min(len(token),len(os.environ['DE_INTERNAL_TOKEN'])) < 32 or not os.environ['DE_IM_URL']:
        raise SystemExit('INVALID_CONFIG')
    server = serve(('0.0.0.0',8080),Path('/data'),token,password_login=True)
    if os.getenv('DE_SERVER_TLS_CERT') or os.getenv('DE_SERVER_TLS_KEY'):
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version=ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(os.environ['DE_SERVER_TLS_CERT'],os.environ['DE_SERVER_TLS_KEY'])
        server.socket=context.wrap_socket(server.socket,server_side=True)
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
    if server.installations:
        if not all(os.getenv(k) for k in ('DE_SERVER_TLS_CERT','DE_NODE_INSTALL_CA','DE_NODE_PUBLIC_ORIGIN','DE_NODE_TARGETS')):
            raise SystemExit('INSTALL_CONFIG_REQUIRED')
        def install_loop():
            import time,logging
            while True:
                try:server.installations.tick()
                except Exception:logging.error('INSTALL_QUEUE_ERROR')
                time.sleep(1)
        threading.Thread(target=install_loop,daemon=True).start()
    threading.Thread(target=leases,daemon=True).start()
    threading.Thread(target=reconcile,daemon=True).start()
    import signal
    def stop(signum,frame):
        threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,stop)
    server.daemon_threads=False
    with server:server.serve_forever(poll_interval=.2)
