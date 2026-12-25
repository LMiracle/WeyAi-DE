"""DE-Server enterprise directory API. No message proxy or chat permission."""
import hmac
import json
import kb_directory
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
    kb_token = kb_directory.service_token(bootstrap)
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
    retention=None
    schedules=None
    batches=None
    checks=None
    governance=None
    deployment=None
    tasks=None
    if os.getenv('DE_NODE_IMAGE'):
        from nodetasks20 import Tasks
        from placement20 import Placement
        if not os.getenv('DE_NODE_TASK_KEY_FILE') or not os.getenv('DE_SERVER_TLS_CERT'):
            raise ValueError('NODE_CONFIG')
        tasks=Tasks(org)
        def identity_check(packet):
            from provision16 import post
            try:return post(os.environ['DE_IM_URL'],'restoreIdentity',packet,timeout=5).get('active') is True
            except ValueError as exc:
                if str(exc)=='FORBIDDEN':return False
                raise ValueError('IM_CHECK_UNAVAILABLE') from None
        tasks.identity_check=identity_check
        deployment=Placement(control.fleet,tasks,os.environ['DE_NODE_IMAGE'])
        def eligible(n,prepare=False):
            r=n['report']
            return n['status']=='online' and servers.admitted(n['nodeId'],prepare=prepare) and r.get('dockerStatus')=='running' and r['memoryAvailable']>=536870912 and r['diskAvailable']>=1073741824
        def choose(tenant,requested=None,*,prepare=False):
            pool=nodes.available(tenant)
            if requested is not None:pool=[n for n in pool if n['nodeId']==requested]
            if not pool:raise ValueError('NODE_UNASSIGNED')
            if not any(n['status']=='online' for n in pool):raise ValueError('NODE_OFFLINE')
            if not any(n['status']=='online' and n['report'].get('dockerStatus')=='running' for n in pool):raise ValueError('NODE_ENGINE_OFFLINE')
            candidates=[n for n in pool if eligible(n,prepare)]
            if not candidates:raise ValueError('NO_CAPACITY')
            return max(candidates,key=lambda n:(n['report']['memoryAvailable'],n['report']['diskAvailable']))['nodeId']
        def allocate(tenant,node):
            choose(tenant,node)
            return deployment.image
        def recipient_for(tenant,node):
            from provider16 import recipient
            with org._tx() as db:
                r=db.execute('SELECT tenant FROM nodes20 WHERE id=? AND revoked=0',(node,)).fetchone()
                if not r:raise ValueError('NODE_OFFLINE')
                own=r['tenant']==tenant
            if not own:
                key=nodes.recipient(tenant,node)
                if key:return key
            return recipient(node,None if own else tenant)
        control.provider.recipient_resolver=recipient_for
        control.allocate_node=allocate
        control.submit_node=deployment.submit
        control.revoke_node=deployment.revoke
        from governance24 import Governance
        governance=Governance(deployment,control.provider)
        from upgrade20 import UpgradeChecks
        checks=UpgradeChecks(deployment,os.getenv('DE_WORKER_CATALOG') or '{}')
        def can_upgrade(t,slot):
            return t not in bridge.pending() and any(m['id']==slot['owner'] and m['active'] for m in bridge.snapshot(t)['members'])
        checks.authorized=can_upgrade
        from batch52 import Batches
        def available52(t,e):
            return not ((migrations and migrations.busy(t,e)) or (governance and governance.busy(t,e)))
        batches=Batches(checks,available52)
        from schedule53 import Schedules
        schedules=Schedules(checks,available52)
        from retention53 import Retention
        retention=Retention(checks)
        from migration23 import Migrations
        def prepare_target(t,node):
            choose(t,node,prepare=True)
            return deployment.image
        migrations=Migrations(deployment,prepare_target)
        migrations.ready_target=allocate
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
        migrations.allow_rebind=bool(migrations.rotate and os.getenv('DE_RC6_REBIND')=='isolated-test')
        migrations.require_image=True
        migrations.grant_probe=control.provider.migration_packet
        migrations.copy_enabled=bool(migrations.rotate or os.getenv('DE_MIGRATION_MODE')=='isolated-copy-test')
        migrations.freeze_enabled=migrations.copy_enabled or os.getenv('DE_MIGRATION_MODE')=='isolated-freeze-test'
    migration_qa=bool(migrations and (migrations.freeze_enabled or os.getenv('DE_MIGRATION_MODE')=='isolated-pause-test'))

    def collect_receipts():
        if deployment is None:return
        try:deployment.reconcile()
        finally:
            if checks:checks.reconcile()
            if governance:governance.reconcile()
            if migrations:migrations.reconcile()
            if batches:batches.advance()
    lock = threading.Lock()
    revision = 0

    observed = {}

    def reconcile_expiry():
        from provision16 import post
        # Never wait for an occupied worker under the console write lock.
        if deployment:
            with lock:
                collect_receipts()
                if schedules:schedules.tick()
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

    from servers44 import Servers
    servers=Servers(org,nodes,control.fleet,deployment)
    from repository21 import Repository,Bindings
    repository=Repository();bindings=Bindings(org)
    def repo_scope(principal,body):
        tenant=org.scoped_operator(principal,body)['tenant']
        with org._tx() as db:
            rows=db.execute("SELECT DISTINCT w.orgKey,w.userKey FROM im_wey w JOIN org16_people p ON p.id=w.person WHERE p.org=? AND p.enabled=1",(tenant,)).fetchall()
        if len({row[0] for row in rows})!=1:raise ValueError('REPO_ORG')
        return tenant,rows[0][0],frozenset(row[1] for row in rows)

    def repo_call(principal,session,op,body):
        with lock:
            if login:login.request(op,session,body)
            pinned=[]
            if op=='repositoryApply':
                if not governance or set(body)!={'tenantId','id','revision','repository'} or type(body['id']) is not str:raise ValueError('INVALID_REQUEST')
                t=org.scoped_operator(principal,body)['tenant'];e=body['id']
                slot=control.fleet.get(t,e);refs=body['repository']
                pinned=governance._refs(slot['profile'].get('repository',[]))+(governance.public(t,e).get('repoPrevious') or [])
                if refs==[]:return dispatch(principal,op,dict(body),[])
            elif op=='retry':
                t=org.scoped_operator(principal,body)['tenant']
                if set(body)!={'tenantId','id'} or type(body['id']) is not str:raise ValueError('INVALID_REQUEST')
                stored=control.fleet.get(t,body['id'])['profile'].get('repository')
                if not stored:return dispatch(principal,op,dict(body))
                refs=[{k:r[k] for k in ('kind','name','version','sha256')} for r in stored]
            else:refs=body.get('repository')
            t=org.scoped_operator(principal,body)['tenant']
            rev,bound=bindings.read(t)
            if op=='repositoryDisconnect':
                if set(body)!={'tenantId','revision'}:raise ValueError('INVALID_REQUEST')
                return dict(tenantId=t,enabled=False,revision=bindings.save(t,body['revision'],None))
            if op=='repositoryStatus' and not bound:return dict(tenantId=t,enabled=False,revision=rev)
            t,organization,users=repo_scope(principal,body)
            if op=='repositoryConnect':
                if set(body)!={'tenantId','revision'} or type(body['revision']) is not int:raise ValueError('INVALID_REQUEST')
                if rev!=body['revision']:raise ValueError('STALE')
            elif bound!=organization:raise ValueError('REPO_DISABLED')
        try:
            if op in ('repositoryConnect','repositoryStatus'):
                _,uid=repository.identity(t,organization,users)
            elif op=='repositoryCatalog':
                result=repository.catalog(t,organization,users,{k:v for k,v in body.items() if k!='tenantId'})
            else:
                resolved=repository.resolve(t,organization,users,refs,pinned=pinned)
        except (TypeError,KeyError,AttributeError,IndexError,OverflowError):raise ValueError('REPO_INVALID') from None
        with lock:
            if login:login.request(op,session,body)
            if repo_scope(principal,body)!=(t,organization,users):raise ValueError('STALE')
            if bindings.read(t)!=(rev,bound):raise ValueError('STALE')
            if op in ('repositoryConnect','repositoryStatus'):
                if op=='repositoryConnect':rev=bindings.save(t,rev,organization)
                return dict(tenantId=t,enabled=True,orgId=organization,userId=uid,revision=rev)
            if op=='repositoryCatalog':return result
            if op=='retry':
                if control.fleet.get(t,body['id'])['profile'].get('repository')!=resolved:raise ValueError('REPO_STALE')
                return dispatch(principal,op,dict(body))
            if op=='repositoryPreview':
                return dict(tenantId=t,items=[{k:v for k,v in item.items() if k!='document'} for item in resolved])
            return dispatch(principal,op,dict(body),resolved)

    def dispatch(token, op, body, resolved=None):
        nonlocal revision
        if op=='serviceScope':
            from provision16 import post
            tenant=org.scoped_operator(token,body)['tenant']
            if set(body) not in ({'tenantId','id'},{'tenantId','id','rules','revision'}) or type(body['id']) is not str:raise ValueError('INVALID_REQUEST')
            employee=body['id'];slot=control.fleet.get(tenant,employee)
            if 'rules' in body and ((checks and checks.busy(tenant,employee)) or (migrations and migrations.busy(tenant,employee))):raise ValueError('NODE_BUSY')
            if not slot or slot['status'] not in ('running','paused'):raise ValueError('NOT_READY')
            directory=org.dispatch(token,'state',{'tenantId':tenant})
            deps={d['id'] for d in directory['departments'] if d['active']};people={m['id'] for m in directory['members'] if m['active']}
            packet=dict(tenant=tenant,employee=employee)
            if 'rules' in body:
                rules=body['rules']
                if type(rules) is not dict or set(rules)!={'all','departments','members','groups'} or type(rules['all']) is not bool or type(body['revision']) is not int:raise ValueError('INVALID_REQUEST')
                for key in ('departments','members','groups'):
                    ids=rules[key]
                    if type(ids) is not list or not all(type(v) is str for v in ids) or len(set(ids))!=len(ids):raise ValueError('INVALID_REQUEST')
                if not set(rules['members'])<=people or not set(rules['departments'])<=deps:raise ValueError('FORBIDDEN')
                if tenant in bridge.pending():raise ValueError('SYNC_PENDING')
                packet.update(rules=rules,revision=body['revision'],validDepartments=sorted(deps),departmentMap={m['id']:m['department'] for m in directory['members'] if m['active']})
            result=post(os.environ['DE_IM_URL'],'serviceScope',packet,timeout=12)
            if 'rules' in body and result.get('rules')!=body['rules']:raise ValueError('STALE')
            return result
        if op in ('nodeInstall','nodeInstallList','nodeInstallRetry'):
            if not installations:raise ValueError('INSTALL_DISABLED')
            return installations.admin(token,op,body)
        if checks and op not in ('snapshotUpgrade','checkUpgrade') and isinstance(body.get('id'),str) and op in ('migrationPreflight','nodeMigrate','repositoryProbe','repositoryApply','replaceKey','archiveEmployee','kbPolicy','retryKnowledge','pause','resume','retire','grantModel','revokeModel','retry'):
            scope=org.scoped_operator(token,body)['tenant']
            if checks.busy(scope,body['id']):raise ValueError('NODE_BUSY')
            if op=='resume':
                current=checks.p.state(scope,body['id'])
                if current and current['operation']=='restoreSwitch':checks.verify_im(scope,body['id'],current,control.fleet.get(scope,body['id']))
        if op in ('migrationPreflight','nodeMigrate','nodeAbortMigration'):
            if not migration_qa or not migrations:raise ValueError('MIGRATION_DISABLED')
            tenant=org.scoped_operator(token,body)['tenant']
            if tenant in bridge.pending():raise ValueError('SYNC_PENDING')
            if not isinstance(body.get('id'),str):raise ValueError('INVALID_REQUEST')
            slot=control.fleet.get(tenant,body['id'])
            if not any(m['id']==slot['owner'] and m['active'] for m in bridge.snapshot(tenant)['members']):raise ValueError('FORBIDDEN')
            if op=='migrationPreflight':return migrations.preflight(tenant,body)
            revision+=1
            if op=='nodeAbortMigration':return migrations.abort(tenant,body)
            return migrations.begin(tenant,body)
        if op=='clientProfile':
            from profile20 import issue
            return issue(org,token,body)
        if op=='nodeAccess':
            t=org.scoped_operator(token,body)['tenant']
            if body.get('enabled') is True and not servers.admitted(body.get('nodeId')):raise ValueError('HOST_NOT_READY')
            if not deployment:raise ValueError('NODE_DISABLED')
            if body.get('enabled') is True and not body.get('prepare'):
                recipient_for(t,body.get('nodeId'))
            elif any(e.get('nodeId')==body.get('nodeId') and e['status']!='retired' for e in control.fleet.list(t)):
                raise ValueError('ACTIVE_EMPLOYEES')
            result=nodes.admin(token,op,body);revision+=1;return result
        if op in ('nodeInvite','nodeList','nodeRevoke'):
            if deployment and op=='nodeRevoke':
                with org._tx() as db:
                    org._operator(db,token,body)
                    tenants=[r[0] for r in db.execute('SELECT org FROM tenants WHERE enabled=1')]
                for tenant in tenants:
                    if migrations and migrations.reserved(tenant,body.get('nodeId')):raise ValueError('NODE_BUSY')
                    if any(e.get('nodeId')==body.get('nodeId') and e['status']!='retired' for e in control.fleet.list(tenant)):
                        raise ValueError('ACTIVE_EMPLOYEES')
            result=nodes.admin(token,op,body)
            if op=='nodeList' and installations and 'tenantId' in body:result['installEnabled']=True
            return result
        if op=='setBaseUrl':
            if org.auth(token)['role']!='platform':raise ValueError('FORBIDDEN')
            return control.provider.configure(body)
        if op in ('retentionSave','retentionPreview'):
            tenant=org.scoped_operator(token,body)['tenant']
            if not retention:raise ValueError('INVALID_REQUEST')
            return retention.save(tenant,body) if op=='retentionSave' else retention.preview(tenant,body)
        if op=='backupSchedule':
            tenant=org.scoped_operator(token,body)['tenant']
            if not schedules:raise ValueError('INVALID_REQUEST')
            return schedules.save(tenant,body)
        if op=='snapshotVerify':
            tenant=org.scoped_operator(token,body)['tenant']
            if not deployment or not tasks or set(body)!={'tenantId','id','snapshot','requestId'} or not all(type(v) is str for v in body.values()):raise ValueError('INVALID_REQUEST')
            import re as regex53
            if not regex53.fullmatch('[0-9a-f]{32}',body['requestId']):raise ValueError('INVALID_REQUEST')
            e=body['id'];place=deployment.state(tenant,e);slot=control.fleet.get(tenant,e)
            if not place or place['stage'] not in ('running','paused') or place['stage']!=slot['status']:raise ValueError('NODE_BUSY')
            if (checks and checks.busy(tenant,e)) or (migrations and migrations.busy(tenant,e)):raise ValueError('NODE_BUSY')
            return tasks.enqueue(tenant,place['node'],e,place['assignment'],slot['profile']['imageId'],op,dict(snapshot=body['snapshot']),'verify53:'+body['requestId'])
        if op in ('batchUpgrade','batchControl','batchRetry'):
            tenant=org.scoped_operator(token,body)['tenant']
            key=body.get('requestId')
            if not batches or type(key) is not str:raise ValueError('INVALID_REQUEST')
            if op=='batchUpgrade' and set(body)=={'tenantId','requestId','version','ids'}:
                batches.create(tenant,key,body['version'],body['ids'])
            elif op=='batchRetry' and set(body)=={'tenantId','requestId','parent'}:
                batches.retry(tenant,body['parent'],key)
            elif op=='batchControl' and set(body)=={'tenantId','requestId','action'}:
                batches.control(tenant,key,body['action'])
            else:raise ValueError('INVALID_REQUEST')
            revision+=1
            batches.advance()
            return dict(requestId=key)
        if op in ('restoreInspect','restoreSwitch','restoreMerge','restoreAudit','restoreStage','restoreProtect','manualBackup','verifySource','autoUpgrade','checkUpgrade','snapshotUpgrade','applyUpgrade'):
            tenant=org.scoped_operator(token,body)['tenant'];e=body.get('id')
            if not checks or type(e) is not str:raise ValueError('INVALID_REQUEST')
            if (migrations and migrations.busy(tenant,e)) or (governance and governance.busy(tenant,e)):raise ValueError('NODE_BUSY')
            revision+=1
            if op=='verifySource':return checks.verify_source(tenant,body)
            if op=='restoreInspect':return checks.inspect_switch(tenant,body)
            if op=='restoreSwitch':return checks.stage_history(tenant,body,switch=True)
            if op=='restoreMerge':return checks.stage_history(tenant,body,merge=True)
            if op=='restoreAudit':return checks.audit_history(tenant,body)
            if op=='restoreStage':return checks.stage_history(tenant,body)
            if op=='restoreProtect':return checks.protect(tenant,body)
            if op=='manualBackup':return checks.backup(tenant,body)
            if op=='autoUpgrade':return checks.start(tenant,body)
            if not (op=='applyUpgrade' and body.get('recover') is True):
                place=checks.p.state(tenant,e)
                if not place:raise ValueError('NOT_FOUND')
                with control.fleet.transaction() as db:
                    if checks.node_busy(db,place['node']):raise ValueError('NODE_BUSY')
            if checks.active(tenant,e) and not (op=='applyUpgrade' and body.get('recover') is True):raise ValueError('NODE_BUSY')
            if op=='applyUpgrade':
                if body.get('recover') is True and set(body)=={'id','tenantId','snapshot','recover'} and type(body['snapshot']) is str:
                    return checks.recover(tenant,e,body['snapshot'])
                return checks.apply(tenant,body)
            if checks.busy(tenant,e) and op!='snapshotUpgrade':raise ValueError('NODE_BUSY')
            if op=='snapshotUpgrade':return checks.snapshot(tenant,body)
            if checks.busy(tenant,e):raise ValueError('NODE_BUSY')
            return checks.begin(tenant,body)
        if op in ('repositoryProbe','repositoryApply','replaceKey','archiveEmployee','kbPolicy','retryKnowledge'):
            tenant=org.scoped_operator(token,body)['tenant']
            if not governance or not isinstance(body.get('id'),str):raise ValueError('INVALID_REQUEST')
            if migrations and migrations.busy(tenant,body['id']):raise ValueError('NODE_BUSY')
            if op=='repositoryProbe':
                if set(body) not in ({'tenantId','id','revision'},{'tenantId','id','revision','taskId'}):raise ValueError('INVALID_REQUEST')
                return governance.probe(tenant,body['id'],body['revision'],body.get('taskId'))
            if op=='repositoryApply':
                revision+=1
                return governance.capabilities(tenant,body['id'],body['revision'],resolved)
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
            if op=='onboard' and deployment and not control.fleet.slots:
                args['nodeId']=choose(tenant,args.get('nodeId'))
                if 'requestId' not in args:args['requestId']=os.urandom(16).hex()
            if op == 'sync':
                if args:
                    raise ValueError('INVALID_REQUEST')
                return dict(sync=sync(tenant))
            if op in ('onboard','retry','resume','grantModel') and tenant in bridge.pending():
                raise ValueError('SYNC_PENDING')
            # Provision's internal capability only; no tenant principal or token.
            if resolved is not None:
                args.pop('repository')
                return control.dispatch(dict(actor, role='admin'),op,args,bridge.snapshot(tenant),repository=resolved)
            return control.dispatch(dict(actor, role='admin'), op, args, bridge.snapshot(tenant))
        result = org.dispatch(token, op, body)
        tenant = body.get('tenantId')
        if op == 'state':
            actor = dict(org.auth(token), tenant=tenant)
            result['provider'] = control.provider.state()
            if tenant is None:
                if deployment:result['serverPool']=nodes.pool(token)
                result['clientProfiles']=bool(os.getenv('DE_PROFILE_SIGNER') and os.getenv('DE_PROFILE_ORIGINS'))
                return dict(result, actor=actor)
            if deployment:
                if checks and checks.catalog:result['versionCatalog']=checks.catalog
                if batches:
                    result['batch52']=batches.latest(tenant)
                    result['batchHistory']=batches.history(tenant)
                inventory=nodes.available(tenant)
                result['dynamicOnly']=not control.fleet.slots
                result['assignedNodes']=len(inventory)
                result['migrationEnabled']=migration_qa
                result['externalGrantPreview']=migration_qa
                if migration_qa:result['migrationNodes']=[dict(id=n['nodeId'],name=n['name']) for n in inventory if n['report'].get('migrationImage') and eligible(n,True)]
                result['deploymentNodes']=[dict(id=n['nodeId'],name=n['name']) for n in inventory
                    if eligible(n)]
            result['employees'] = control.fleet.list(tenant)
            for employee in result['employees']:
                if employee.get('nodeId'):
                    if migrations:employee['migration']=migrations.state(tenant,employee['id'])
                    place=deployment.state(tenant,employee['id']) if deployment else None
                    status=next((n['status'] for n in inventory if n['nodeId']==employee['nodeId']),'offline') if deployment else 'offline'
                    employee['runtimeStatus']='unknown' if status!='online' else (place['stage'] if place else 'pending')
                    if governance:employee.update(governance.public(tenant,employee['id']))
                    if tasks and place:employee['snapshots53']=tasks.snapshot_history(tenant,employee['id'])
                    if checks and place:employee.update(checks.public(tenant,employee['id'],place))
                    if retention and place:employee['retention53']=retention.get(tenant,employee['id'])
                    if schedules and place:schedules.annotate(tenant,employee)
                    if place:employee.update(taskId=place['task'],taskError=place['error'],taskStage=place['stage'])
                elif employee['status']=='running':
                    employee['runtimeStatus']=observed.get((tenant,employee['id']),'unknown')
            result['localModels'] = control.models
            result['remoteModels'] = control.remote_models(tenant)
            result['dshWorkspaceModels'] = control.workspace_models(tenant)
            result['pluginCatalog'] = control.catalog
            repo_rev,repo_org=bindings.read(tenant)
            result['repositoryBinding']=dict(revision=repo_rev,enabled=bool(repo_org),orgId=repo_org)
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
            if self.path in ('/','/servers','/servers/'):
                data = Path(__file__).with_name('admin16.html' if self.path=='/' else 'servers44.html').read_bytes()
                self.send_response(200)
                self.send_header('Content-Type','text/html; charset=utf-8')
                self.send_header('Cache-Control','no-store')
                self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
                self.send_header('Content-Length',str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path == '/health':
                return self.reply(200, dict(service='DE-Server', version='2.1.0-rc.1',snapshotSchema=1))
            self.reply(404, dict(error='NOT_FOUND'))

        def do_POST(self):
            kb = self.path == '/internal/kb/digital-employees'
            if kb and not kb_token:
                return self.reply(404, dict(error='NOT_FOUND'))
            node=self.path in ('/node/register','/node/recover','/node/report','/node/poll','/node/receipt','/node/chunk','/node/image')
            if (node or self.path.startswith('/api/server') or self.path.startswith('/api/nodeInstall') or self.path in ('/api/retentionSave','/api/retentionPreview','/api/restoreInspect','/api/restoreSwitch','/api/restoreMerge','/api/restoreAudit','/api/restoreStage','/api/restoreProtect','/api/backupSchedule','/api/manualBackup','/api/snapshotVerify','/api/batchRetry','/api/batchUpgrade','/api/batchControl','/api/verifySource','/api/autoUpgrade','/api/nodeAccess','/api/applyUpgrade','/api/snapshotUpgrade','/api/checkUpgrade','/api/repositoryProbe','/api/repositoryApply','/api/retryKnowledge','/api/kbPolicy','/api/replaceKey','/api/archiveEmployee','/api/migrationPreflight','/api/nodeMigrate','/api/nodeAbortMigration','/api/nodeInvite','/api/nodeRevoke','/api/nodeList','/api/nodeProbe','/api/clientProfile')) and not isinstance(self.connection,ssl.SSLSocket):
                return self.reply(403,dict(error='NODE_TLS_REQUIRED'))
            if not kb and not node and not re.fullmatch('/api/[A-Za-z]+', self.path):
                return self.reply(404, dict(error='NOT_FOUND'))
            auth = self.headers.get('Authorization','')
            if node or (self.path=='/api/login' and login):
                auth=''
            elif not auth.startswith('Bearer ') or len(self.headers.get_all('Authorization',[])) != 1:
                return self.reply(403, dict(error='FORBIDDEN'))
            if kb and (not isinstance(self.connection, ssl.SSLSocket) or not auth.isascii()
                       or not hmac.compare_digest(auth[7:], kb_token)):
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
                if kb:
                    with lock:
                        result = kb_directory.lookup(org, body)
                    return self.reply(200, result)
                if node:
                    signatures=self.headers.get_all('X-Node-Signature',[])
                    if len(signatures)>1:raise ValueError('INVALID_REQUEST')
                    handler=tasks if self.path in ('/node/poll','/node/receipt','/node/chunk','/node/image') else nodes
                    if handler is None:return self.reply(404,dict(error='NOT_FOUND'))
                    result=handler.receive(self.path,body,raw,signatures[0] if signatures else None)
                    if self.path=='/node/receipt':
                        with lock:collect_receipts()
                    return self.reply(200,result)
                op=self.path[5:]
                if (op=='retry' and login) or op in ('repositoryApply','repositoryCatalog','repositoryPreview','repositoryConnect','repositoryDisconnect','repositoryStatus') or (op=='onboard' and 'repository' in body):
                    if not login:raise ValueError('FORBIDDEN')
                    return self.reply(200,repo_call(bootstrap,auth[7:],op,body))
                with lock:
                    result=login.request(op,auth[7:],body) if login else None
                    principal=bootstrap if login else auth[7:]
                    if op in ('serverTest','serverDeploy','serverOverview'):
                        if org.auth(principal)['role']!='platform':raise ValueError('FORBIDDEN')
                    elif op=='nodeProbe':
                        if set(body)!={'tenantId','target'}:raise ValueError('INVALID_REQUEST')
                        tenant=org.scoped_operator(principal,body)['tenant']
                    elif result is None:result=dispatch(principal,op,body)
                if op in ('serverTest','serverDeploy','serverOverview'):
                    result=servers.overview(principal) if op=='serverOverview' else servers.request(principal,op,body)
                    with lock:
                        if login:login.request(op,auth[7:],{})
                elif op=='nodeProbe':
                    from preflight20 import probe
                    result=probe(tenant,body['target'])
                    with lock:
                        if login:login.request(op,auth[7:],body)
                        org.scoped_operator(principal,body)
                self.reply(200, result)
            except (ValueError, RecursionError) as exc:
                code = str(exc) if re.fullmatch('[A-Z_]+', str(exc)) else 'INVALID_REQUEST'
                conflict={'ASSIGNMENT_CONFLICT','REQUEST_CONFLICT','RECEIPT_CONFLICT','STALE_REPORT','NODE_EXISTS','NODE_BUSY','ACTIVE_EMPLOYEES','NO_CAPACITY'}
                self.reply(409 if code in conflict else {'REPO_NETWORK':503,'REPO_AUTH':403,'REPO_ORG':403,'NODE_OFFLINE':503,'FORBIDDEN':403,'LOGIN_FAILED':403,'LOGIN_LIMIT':429,'SESSION_EXPIRED':403,'NOT_FOUND':404,'STORAGE_ERROR':503}.get(code,400),dict(error=code))

    def publish_presence():
        if not deployment:return
        from provision16 import post
        import logging
        with org._tx() as db:
            tenants=[row[0] for row in db.execute('SELECT org FROM tenants WHERE enabled=1')]
        for tenant in tenants:
            try:
                online={n['nodeId'] for n in nodes.available(tenant) if n['status']=='online' and n['report'].get('dockerStatus')=='running'}
                items=[]
                for e in control.fleet.list(tenant):
                    if not e.get('nodeId') or e['status']=='retired':continue
                    place=deployment.state(tenant,e['id']) or {}
                    stage=place.get('stage','unknown')
                    state='offline' if e['nodeId'] not in online else stage if stage in ('paused','pending','running') else 'unknown'
                    if state=='running' and e['status']!='running':state='unknown'
                    items.append(dict(id=e['id'],state=state))
                for i in range(0,len(items),1000):post(os.environ['DE_IM_URL'],'employeePresence',dict(tenant=tenant,items=items[i:i+1000]),timeout=3)
            except (ValueError,OSError,KeyError):logging.warning('PRESENCE_SYNC_FAILED')

    def retry():
        with lock:
            for slot in control.pending_models():
                try:control.finish_revoke(slot)
                except (ValueError,OSError,KeyError):pass
            for key in bridge.pending():
                sync(key)
        publish_presence()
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