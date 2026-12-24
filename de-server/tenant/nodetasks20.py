"""Durable FIFO per node. Only signed receipts settle a delivered command."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess

if __package__:
    from . import nodes20
else:
    import nodes20

check = nodes20.check
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
_POLL = {'tenantId', 'nodeId', 'seq'}
_RECEIPT = _POLL | {'taskId', 'employeeId', 'assignmentId', 'containerId', 'status', 'errorCode'}

# Binary stdin: key, fixed-size hash of immutable routing metadata, payload.
# Never emit unauthenticated plaintext, including on an invalid GCM tag.
_CRYPTO = """
const crypto = require('node:crypto'), buf = require('node:fs').readFileSync(0);
const key = buf.subarray(0,32), aad = buf.subarray(32,64), data = buf.subarray(64);
if (process.argv[1] === 'seal') {
  const iv = crypto.randomBytes(12), c = crypto.createCipheriv('aes-256-gcm', key, iv);
  c.setAAD(aad);
  const ciphertext = Buffer.concat([c.update(data), c.final()]);
  process.stdout.write(Buffer.concat([iv, c.getAuthTag(), ciphertext]));
} else {
  const c = crypto.createDecipheriv('aes-256-gcm', key, data.subarray(0,12));
  c.setAAD(aad);
  c.setAuthTag(data.subarray(12,28));
  process.stdout.write(Buffer.concat([c.update(data.subarray(28)), c.final()]));
}
"""


def _key():
    try:
        with open(os.environ['DE_NODE_TASK_KEY_FILE'], 'rb') as f:
            key = f.read(33)
    except (OSError, KeyError, ValueError):
        raise ValueError('STORAGE_ERROR') from None
    check(len(key) == 32, 'STORAGE_ERROR')
    return key


def _json(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        raise ValueError('INVALID_REQUEST') from None


def _crypt(mode, key, identity, data):
    aad = hashlib.sha256(_json(identity)).digest()
    try:
        out = subprocess.run([shutil.which('node') or '/usr/bin/node', '-e', _CRYPTO, mode],
                             input=key+aad+data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=4, check=True)
    except (OSError, subprocess.SubprocessError):
        raise ValueError('STORAGE_ERROR') from None
    return out.stdout


def _node(db, tenant, node):
    row = db.execute('''SELECT n.public_key,n.seen FROM nodes20 n
                        WHERE n.tenant=? AND n.id=? AND n.revoked=0''',
                     (tenant, node)).fetchone()
    check(row and row['public_key'], 'FORBIDDEN')
    return row


def _execution_node(db,tenant,node):
    record=db.execute('SELECT tenant,report FROM nodes20 WHERE id=?',(node,)).fetchone()
    check(record,'FORBIDDEN')
    if tenant==record['tenant']:
        check(db.execute('SELECT 1 FROM node_default42 d JOIN tenants t ON d.tenant=t.org WHERE d.node=? AND d.tenant=? AND d.enabled=1 AND t.enabled=1',(node,tenant)).fetchone(),'FORBIDDEN')
    else:
        check(json.loads(record['report'] or '{}').get('version') in ('2.0.0-rc.4.2','2.1.0-rc.1') and db.execute(
            'SELECT 1 FROM node_access42 g JOIN tenants t ON t.org=g.tenant AND t.enabled=1 WHERE g.node=? AND g.tenant=?',
            (node,tenant)).fetchone(),'FORBIDDEN')
    return _node(db,record['tenant'],node)

from typing import Callable, Optional

class Tasks:
    identity_check: Optional[Callable[[dict],bool]]=None
    def __init__(self, org):
        self.org = org
        with org._tx(True) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS node_assignments20(
                tenant TEXT NOT NULL REFERENCES tenants(org), node TEXT NOT NULL REFERENCES nodes20(id),
                employee TEXT NOT NULL, assignment TEXT NOT NULL, image TEXT NOT NULL,
                PRIMARY KEY(tenant,employee), UNIQUE(tenant,assignment))''')
            db.execute('''CREATE TABLE IF NOT EXISTS nodetasks20(
                id TEXT PRIMARY KEY, tenant TEXT NOT NULL, node TEXT NOT NULL, employee TEXT NOT NULL,
                assignment TEXT NOT NULL, image TEXT NOT NULL, op TEXT NOT NULL, request_id TEXT NOT NULL,
                fingerprint BLOB NOT NULL, sealed BLOB, delivered INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending', container TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '', UNIQUE(tenant,request_id),
                FOREIGN KEY(tenant,employee) REFERENCES node_assignments20(tenant,employee))''')
            db.execute("""CREATE TABLE IF NOT EXISTS snapshot_receipts53(
                task TEXT PRIMARY KEY REFERENCES nodetasks20(id),tenant TEXT NOT NULL,employee TEXT NOT NULL,
                source TEXT NOT NULL,target TEXT NOT NULL,received INTEGER NOT NULL)""")
            db.execute('CREATE TABLE IF NOT EXISTS snapshot_checks53(task TEXT PRIMARY KEY REFERENCES nodetasks20(id),snapshot TEXT REFERENCES snapshot_receipts53(task),checked INTEGER)')
            db.execute('CREATE INDEX IF NOT EXISTS checks_by_snapshot53 ON snapshot_checks53(snapshot)')
            db.execute('CREATE INDEX IF NOT EXISTS snapshots_by_employee53 ON snapshot_receipts53(tenant,employee,received)')
            db.execute("""CREATE INDEX IF NOT EXISTS pending20 ON nodetasks20(tenant,node)
                          WHERE status='pending'""")

            db.execute("""CREATE TABLE IF NOT EXISTS copy_chunks23(tenant TEXT,migration TEXT,part INTEGER,payload BLOB,final INTEGER,PRIMARY KEY(tenant,migration,part))""")

            if 'runtime_epoch' not in {x['name'] for x in db.execute('PRAGMA table_info(nodetasks20)')}:
                db.execute("ALTER TABLE nodetasks20 ADD COLUMN runtime_epoch TEXT NOT NULL DEFAULT ''")

            db.execute("""CREATE TABLE IF NOT EXISTS copy_progress23(
                task TEXT PRIMARY KEY REFERENCES nodetasks20(id),highest INTEGER NOT NULL,advanced INTEGER NOT NULL)""")

    def prepare_recipient(self,r,image,grant,*,migration=None):
        t,e,node=r['tenant'],r['employee'],r['target']
        with self.org._tx(True) as db:
            current=_execution_node(db,t,node)
            report=json.loads(db.execute('SELECT report FROM nodes20 WHERE id=?',(node,)).fetchone()[0] or '{}')
            check(report.get('grantProbe') is True,'NODE_UPGRADE_REQUIRED')
            check(current['seen'] and 0<=nodes20.now()-current['seen']<nodes20.OFFLINE_AFTER,'NODE_OFFLINE')
            check(db.execute('SELECT 1 FROM node_assignments20 WHERE tenant=? AND employee=? AND node=? AND assignment=? AND image=?',
                (t,e,r['source'],r['assignment'],image)).fetchone(),'ASSIGNMENT_MISMATCH')
            if migration:
                existing=db.execute("SELECT id,node,assignment,employee,image,op FROM nodetasks20 WHERE tenant=? AND request_id=?",(t,'verify-move:'+migration)).fetchone()
                if existing:
                    check(tuple(existing)[1:]==(node,r['assignment'],e,image,'grantProbe'),'REQUEST_CONFLICT')
                    return existing['id']
            check(not db.execute("SELECT 1 FROM nodetasks20 WHERE tenant=? AND employee=? AND op='grantProbe' AND status='pending'",(t,e)).fetchone(),'NODE_BUSY')
            tid=secrets.token_hex(16);key=_key()
            identity=(tid,t,node,e,r['assignment'],image,'grantProbe','verify-move:'+migration if migration else 'verify:'+tid)
            db.execute("""INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint,sealed)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",(*identity,hmac.digest(key,_json(identity),'sha256'),_crypt('seal',key,identity,_json(grant))))
            return tid

    def recipient_result(self,t,e,node,assignment,tid):
        with self.org._tx() as db:
            _execution_node(db,t,node)
            row=db.execute("SELECT status,error FROM nodetasks20 WHERE tenant=? AND employee=? AND node=? AND assignment=? AND id=? AND op='grantProbe'",(t,e,node,assignment,tid)).fetchone()
            check(row,'NOT_FOUND')
            return dict(status=row['status'],error=row['error'],canMove=False)

    def prepare_migration_image(self,r,image):
        t,e,node=r['tenant'],r['employee'],r['target'];request='prepare-image:'+r['id']
        with self.org._tx(True) as db:
            current=_execution_node(db,t,node)
            report=json.loads(db.execute('SELECT report FROM nodes20 WHERE id=?',(node,)).fetchone()[0] or '{}')
            check(report.get('migrationImage') is True,'NODE_UPGRADE_REQUIRED')
            check(current['seen'] and 0<=nodes20.now()-current['seen']<nodes20.OFFLINE_AFTER,'NODE_OFFLINE')
            check(db.execute('SELECT 1 FROM node_assignments20 WHERE tenant=? AND employee=? AND node=? AND assignment=? AND image=?',
                (t,e,r['source'],r['assignment'],image)).fetchone(),'ASSIGNMENT_MISMATCH')
            row=db.execute('SELECT * FROM nodetasks20 WHERE tenant=? AND request_id=?',(t,request)).fetchone()
            if row:
                check((row['node'],row['op'],row['employee'],row['image'],row['assignment'])==(node,'migrationImage',e,image,r['assignment']),'REQUEST_CONFLICT')
                return row['id']
            tid=secrets.token_hex(16);identity=(t,node,e,r['assignment'],image,'migrationImage',request)
            db.execute('INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint) VALUES(?,?,?,?,?,?,?,?,?)',
                       (tid,*identity,hashlib.sha256(_json(identity)).digest()))
            return tid

    def copy_progress(self,t,e,mid):
        # High-water marks are zero-based. A repeated request must not advance progress.
        with self.org._tx() as db:
            rows=db.execute("""SELECT q.op,q.status,p.advanced,p.highest FROM nodetasks20 q LEFT JOIN copy_progress23 p ON p.task=q.id
                WHERE q.tenant=? AND q.employee=? AND q.request_id IN (?,?)""",(t,e,'export:'+mid,'import:'+mid)).fetchall()
        counts={r['op']:r['highest']+1 for r in rows if r['highest'] is not None}
        downloading=any(r['op']=='export' and r['status']=='exported' for r in rows)
        received=counts.get('export',0)
        return dict(phase='download' if downloading else 'upload',received=received,
                    servedThrough=counts.get('import',0),total=received if downloading else None),max((r['advanced'] or 0 for r in rows),default=0)

    def issued_epoch(self,r,image):
        with self.org._tx() as db:
            row=db.execute("""SELECT runtime_epoch FROM nodetasks20 WHERE tenant=? AND request_id=? AND employee=?
                AND node=? AND assignment=? AND image=? AND op='takeover'""",
                (r['tenant'],'takeover:'+r['id'],r['employee'],r['target'],r['assignment'],image)).fetchone()
            return row['runtime_epoch'] if row else ''

    def takeover(self,r,image,packet):
        t,e,mid,dst=r['tenant'],r['employee'],r['id'],r['target']
        with self.org._tx(True) as db:
            _node(db,t,dst)
            imported=db.execute("""SELECT container FROM nodetasks20 WHERE tenant=? AND request_id=? AND status='verified'
                AND employee=? AND node=? AND assignment=? AND image=?""",(t,'import:'+mid,e,dst,r['assignment'],image)).fetchone()
            check(imported,'STATE_MISMATCH')
            job=db.execute('SELECT * FROM nodetasks20 WHERE tenant=? AND request_id=?',(t,'takeover:'+mid)).fetchone()
            if not job:
                check(packet and packet.get('assignment'),'STATE_MISMATCH')
                check(db.execute('SELECT 1 FROM node_assignments20 WHERE tenant=? AND employee=? AND node=? AND assignment=? AND image=?',
                    (t,e,r['source'],r['assignment'],image)).fetchone(),'STATE_MISMATCH')
                identity=(secrets.token_hex(16),t,dst,e,r['assignment'],image,'takeover','takeover:'+mid)
                payload=_json(dict(containerId=imported['container'],packet=packet));key=_key()
                db.execute("""INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint,sealed)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",(*identity,hmac.digest(key,_json(identity),'sha256'),_crypt('seal',key,identity,payload)))
                db.execute('UPDATE nodetasks20 SET runtime_epoch=? WHERE id=?',(packet['assignment'],identity[0]))
                return None
            check(job['op']=='takeover' and (job['employee'],job['node'],job['assignment'],job['image'])==(e,dst,r['assignment'],image),'STATE_MISMATCH')
            if packet:
                # Backfill only a legacy task after idempotent IM confirmation.
                check(not job['runtime_epoch'] or job['runtime_epoch']==packet['assignment'],'STATE_MISMATCH')
                db.execute('UPDATE nodetasks20 SET runtime_epoch=? WHERE id=?',(packet['assignment'],job['id']))
            if job['status']=='pending':return None
            check(job['status']=='running' and job['container']==imported['container'] and job['node']==dst,'TAKEOVER_FAILED')
            # Idempotent if Fleet has not committed yet after a server restart.
            check(db.execute('UPDATE node_assignments20 SET node=? WHERE tenant=? AND employee=? AND assignment=? AND node IN (?,?)',
                (dst,t,e,r['assignment'],r['source'],dst)).rowcount==1,'STATE_MISMATCH')
            return job

    def restore_migration_source(self,r,image):
        t,e,mid,node=r['tenant'],r['employee'],r['id'],r['source']
        with self.org._tx(True) as db:
            _node(db,t,node)
            old=db.execute('SELECT * FROM nodetasks20 WHERE tenant=? AND request_id=?',(t,'restore:'+mid)).fetchone()
            if old:return old
            # Serialize cancellation against poll, before the target can ever receive the archive key.
            check(db.execute("""SELECT 1 FROM nodetasks20 WHERE tenant=? AND employee=? AND node=? AND assignment=? AND image=?
                AND request_id=? AND op='freeze' AND status='stopped' AND container=?""",
                (t,e,node,r['assignment'],image,'migration-freeze:'+mid,r['container'])).fetchone(),'STATE_MISMATCH')
            check(not db.execute('SELECT 1 FROM nodetasks20 WHERE tenant=? AND request_id=?',(t,'takeover:'+mid)).fetchone(),'TOO_LATE')
            imp=db.execute('SELECT * FROM nodetasks20 WHERE tenant=? AND request_id=?',(t,'import:'+mid)).fetchone()
            if imp and imp['delivered']:
                rejected=(imp['status']=='failed' and imp['error']=='TARGET_GRANT_INVALID' and
                          bool(imp['container']) and 'binding' in r.keys() and bool(r['binding']))
                check(r['stage'] in ('copying','isolating') and (rejected or imp['status'] in ('pending','cancelled')) and
                      (imp['op'],imp['node'],imp['employee'],imp['assignment'],imp['image'])==('import',r['target'],e,r['assignment'],image),'TOO_LATE')
                fence=db.execute('SELECT * FROM nodetasks20 WHERE tenant=? AND request_id=?',(t,'isolate:'+mid)).fetchone()
                if not fence:
                    _node(db,t,r['target'])
                    check(rejected or imp['status']=='pending','STATE_MISMATCH')
                    # Cancel further downloads atomically with the isolation request. The node's
                    # exclusive session lock serializes the inspection after any in-flight import.
                    db.execute("UPDATE nodetasks20 SET status='cancelled',sealed=NULL WHERE id=? AND status='pending'",(imp['id'],))
                    db.execute('DELETE FROM copy_chunks23 WHERE tenant=? AND migration=?',(t,mid))
                    identity=(secrets.token_hex(16),t,r['target'],e,r['assignment'],image,'isolate','isolate:'+mid)
                    key=_key();payload=_json(dict(importId=imp['id'],migrationId=mid))
                    db.execute("""INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint,sealed)
                        VALUES(?,?,?,?,?,?,?,?,?,?)""",(*identity,hmac.digest(key,_json(identity),'sha256'),_crypt('seal',key,identity,payload)))
                    return None
                check((fence['node'],fence['employee'],fence['assignment'],fence['image'],fence['op'])==
                      (r['target'],e,r['assignment'],image,'isolate'),'STATE_MISMATCH')
                if fence['status']=='pending':return None
                if fence['status']!='isolated' or fence['error'] or (rejected and fence['container']!=imp['container']):return fence
            elif imp:check(imp['status'] in ('blocked','pending'),'TOO_LATE')
            db.execute("UPDATE nodetasks20 SET status='cancelled',sealed=NULL WHERE tenant=? AND request_id IN (?,?) AND status IN ('pending','blocked')",
                (t,'export:'+mid,'import:'+mid))
            db.execute('DELETE FROM copy_chunks23 WHERE tenant=? AND migration=?',(t,mid))
            identity=(secrets.token_hex(16),t,node,e,r['assignment'],image,'restore','restore:'+mid)
            payload=_json(dict(containerId=r['container'],migrationId=mid));key=_key()
            db.execute("""INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint,sealed)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",(*identity,hmac.digest(key,_json(identity),'sha256'),_crypt('seal',key,identity,payload)))
            return db.execute('SELECT * FROM nodetasks20 WHERE id=?',(identity[0],)).fetchone()

    def copy_stage(self,r,image):
        t,e,mid=r['tenant'],r['employee'],r['id']
        src,dst=r['source'],r['target']
        with self.org._tx(True) as db:
            if db.execute('SELECT 1 FROM nodetasks20 WHERE tenant=? AND request_id=?',(t,'restore:'+mid)).fetchone():return 'restoring'
            if db.execute('SELECT 1 FROM nodetasks20 WHERE tenant=? AND request_id=?',(t,'isolate:'+mid)).fetchone():return 'isolating'
            check(src!=dst,'FORBIDDEN')
            for node in (src,dst):_node(db,t,node)
            old=db.execute("SELECT status,error FROM nodetasks20 WHERE tenant=? AND request_id=?",(t,'import:'+mid)).fetchone()
            if old:
                if old['status']=='failed' and old['error']=='TARGET_GRANT_INVALID' and 'binding' in r.keys() and r['binding']:return 'grantRejected'
                return {'verified':'verified','failed':'unknown'}.get(old['status'],'copying')
            check(db.execute("""SELECT 1 FROM nodetasks20 WHERE tenant=? AND employee=? AND node=? AND assignment=?
                AND image=? AND request_id=? AND status='stopped' AND container=? AND op='freeze'""",
                (t,e,src,r['assignment'],image,'migration-freeze:'+mid,r['container'])).fetchone(),'STATE_MISMATCH')
            key=_key();secret=secrets.token_hex(32)
            for op,node,status in [('export',src,'pending'),('import',dst,'blocked')]:
                task=secrets.token_hex(16);identity=(task,t,node,e,r['assignment'],image,op,op+':'+mid)
                extra=json.loads(r['binding']) if op=='import' and 'binding' in r.keys() and r['binding'] else {}
                payload=_json(dict(source=src,target=dst,migrationId=mid,containerId=r['container'],key=secret,**extra))
                db.execute("""INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint,sealed,status)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",(*identity,hmac.digest(key,_json(identity),'sha256'),_crypt('seal',key,identity,payload),status))
            return 'copying'

    @staticmethod
    def _chunk(db,t,node,b):
        row=db.execute("SELECT op,request_id FROM nodetasks20 WHERE tenant=? AND node=? AND id=? AND status='pending' AND delivered=1",(t,node,b['taskId'])).fetchone()
        check(row and row['op'] in ('export','import'),'FORBIDDEN')
        mid=row['request_id'].split(':')[1];i=b['index']
        check(type(i) is int and 0<=i<3100 and type(b['last']) is bool)
        if row['op']=='export':
            data=base64.b64decode(b['data'],validate=True)
            check(0<len(data)<=45000 and (b['last'] or len(data)==45000))
            prior=db.execute('SELECT payload,final FROM copy_chunks23 WHERE tenant=? AND migration=? AND part=?',(t,mid,i)).fetchone()
            if prior and prior['payload']==data and bool(prior['final'])==b['last']:
                return dict(ok=True,index=i,last=b['last'],data='')
            if i==0:db.execute('DELETE FROM copy_chunks23 WHERE tenant=? AND migration=?',(t,mid))
            else:check(not prior and db.execute('SELECT 1 FROM copy_chunks23 WHERE tenant=? AND migration=? AND part=? AND final=0',(t,mid,i-1)).fetchone(),'STATE_MISMATCH')
            db.execute('INSERT INTO copy_chunks23 VALUES(?,?,?,?,?)',(t,mid,i,data,b['last']))
            return dict(ok=True,index=i,last=b['last'],data='')
        check(not b['data'] and not b['last'])
        part=db.execute('SELECT payload,final FROM copy_chunks23 WHERE tenant=? AND migration=? AND part=?',(t,mid,i)).fetchone()
        check(part,'NOT_FOUND')
        return dict(ok=True,index=i,last=bool(part['final']),data=base64.b64encode(part['payload']).decode())

    def enqueue(self, tenant, node, employee, assignment, image, op, boot, request_id):
        check(all(type(v) is str and _ID.fullmatch(v) for v in (tenant, node, employee, assignment)))
        check(type(request_id) is str and 0 < len(request_id) <= 256 and request_id.isprintable()
              and request_id.strip() == request_id)
        check(type(image) is str and re.fullmatch('sha256:[0-9a-f]{64}', image))
        check(op in ('activate', 'pause', 'resume', 'resumeUpgrade', 'state', 'freeze','replaceKey','repoApply','repoProbe','kbPolicy','upgradeCheck','upgradeSnapshot','upgradeApply','snapshotVerify','manualBackup','restoreStage','restoreAudit','restoreMerge','restoreSwitch','restoreInspect') and type(boot) is dict and (op in ('activate','freeze','replaceKey','repoApply','repoProbe','kbPolicy','upgradeCheck','upgradeSnapshot','upgradeApply','snapshotVerify','manualBackup','restoreStage','restoreAudit','restoreMerge','restoreSwitch','restoreInspect') or not boot))
        if op in ('upgradeCheck','upgradeSnapshot','manualBackup'):
            check(set(boot)=={'containerId','target'} and all(type(v) is str for v in boot.values()) and
                  re.fullmatch('[a-f0-9]{64}',boot['containerId']) and re.fullmatch('sha256:[a-f0-9]{64}',boot['target']) and (boot['target']==image)==(op=='manualBackup'))
        if op=='upgradeApply':
            check(set(boot)=={'containerId','target','snapshot'} and all(type(v) is str for v in boot.values()) and
                  re.fullmatch('[a-f0-9]{32}',boot['snapshot']) and request_id=='apply:'+boot['snapshot'])
        if op in ('restoreStage','restoreAudit','restoreMerge','restoreSwitch'):
            required={'snapshot','protection','original'}
            if op in ('restoreAudit','restoreMerge','restoreSwitch'):
                required.update(('stage','computer','owner','keyRevision','kbRevision'))
                check(set(boot)==required and all(type(boot[k]) is int and boot[k]>=0 for k in ('keyRevision','kbRevision')))
                if op=='restoreSwitch':check(request_id=='switch:'+boot['protection'])
                elif op=='restoreMerge':check(request_id=='merge:'+boot['protection'])
                else:check(re.fullmatch('audit:[0-9a-f]{32}:[0-9a-f]{32}',request_id) and request_id.split(':')[1]==boot['protection'])
            check(set(boot)==required and all(type(boot[k]) is str and boot[k] for k in required-{'keyRevision','kbRevision'}))
            check(all(re.fullmatch('[a-f0-9]{32}',boot[k]) for k in ('snapshot','protection')) and re.fullmatch('[a-f0-9]{64}',boot['original']))
            check((op in ('restoreAudit','restoreMerge','restoreSwitch') or request_id=='stage:'+boot['protection']) and boot['snapshot']!=boot['protection'])
        if op=='restoreInspect':
            check(set(boot)=={'protection'} and type(boot['protection']) is str and re.fullmatch('inspect:[a-f0-9]{32}:[a-f0-9]{32}',request_id) and request_id.split(':')[1]==boot['protection'])
        if op=='snapshotVerify':
            check(set(boot)=={'snapshot'} and type(boot['snapshot']) is str and re.fullmatch('[a-f0-9]{32}',boot['snapshot']))
        if op=='freeze':
            check(set(boot)=={'containerId','migrationId'} and all(type(v) is str for v in boot.values())
                  and re.fullmatch('[0-9a-f]{64}',boot['containerId']) and re.fullmatch('[0-9a-f]{32}',boot['migrationId'])
                  and request_id=='migration-freeze:'+boot['migrationId'])
        payload = _json(boot)
        key = _key()
        identity = (tenant, node, employee, assignment, image, op, request_id)
        fingerprint = hmac.digest(key, b'node-task-v1\0'+_json(identity)+payload, 'sha256')
        with self.org._tx(True) as db:
            current = _execution_node(db, tenant, node)
            registration=db.execute('SELECT tenant,report FROM nodes20 WHERE id=?',(node,)).fetchone()
            if registration['tenant']!=tenant:
                check(tenant in json.loads(registration['report'] or '{}').get('preparedTenants',[]),'NODE_SCOPE_MISSING')
            old = db.execute('SELECT id,status,fingerprint FROM nodetasks20 WHERE tenant=? AND request_id=?',
                             (tenant, request_id)).fetchone()
            if old:
                check(hmac.compare_digest(old['fingerprint'], fingerprint), 'REQUEST_CONFLICT')
                return dict(taskId=old['id'], status=old['status'])
            check(current['seen'] and 0 <= nodes20.now()-current['seen'] < nodes20.OFFLINE_AFTER, 'NODE_OFFLINE')
            pinned = db.execute('''SELECT node,employee,assignment,image FROM node_assignments20
                                   WHERE tenant=? AND (employee=? OR assignment=?)''',
                                (tenant, employee, assignment)).fetchone()
            if pinned:
                check(tuple(pinned) == (node, employee, assignment, image), 'ASSIGNMENT_CONFLICT')
            else:
                check(op == 'activate', 'NOT_FOUND')
                db.execute('INSERT INTO node_assignments20 VALUES(?,?,?,?,?)', identity[:5])
            if op=='repoProbe':check(json.loads(registration['report'] or '{}').get('repoProbe') is True,'NODE_UPGRADE_REQUIRED')
            if op=='manualBackup':check(json.loads(registration['report'] or '{}').get('manualBackup') is True,'NODE_UPGRADE_REQUIRED')
            if op in ('restoreStage','restoreAudit','restoreMerge','restoreSwitch'):
                check(json.loads(registration['report'] or '{}').get(op) is True,'NODE_UPGRADE_REQUIRED')
                def recorded(sid):
                    return db.execute("""SELECT s.rowid AS seq,s.target,q.container,q.op FROM snapshot_receipts53 s
                        JOIN nodetasks20 q ON q.id=s.task WHERE s.task=? AND s.tenant=? AND s.employee=? AND s.source=?
                        AND q.node=? AND q.assignment=? AND q.status='snapshotted'""",(sid,tenant,employee,image,node,assignment)).fetchone()
                old_snap=recorded(boot['snapshot']);guard=recorded(boot['protection'])
                check(old_snap and old_snap['target']==image and guard and old_snap['seq']<guard['seq'] and guard['op']=='manualBackup' and guard['target']==image and guard['container']==boot['original'],'STALE')
                packet=dict(boot,target=old_snap['target'],containerId=old_snap['container'])
                if op in ('restoreAudit','restoreMerge','restoreSwitch'):
                    candidate=db.execute("""SELECT container FROM nodetasks20 WHERE id=? AND tenant=? AND node=? AND employee=?
                        AND assignment=? AND image=? AND op='restoreStage' AND request_id=? AND status='verified'""",
                        (boot['stage'],tenant,node,employee,assignment,image,'stage:'+boot['protection'])).fetchone()
                    check(candidate,'STALE');packet['candidate']=candidate['container']
                    if op=='restoreSwitch':
                        merged=db.execute("""SELECT id,container FROM nodetasks20 WHERE tenant=? AND employee=? AND node=? AND assignment=? AND image=? AND op='restoreMerge' AND status='verified' AND request_id=?""",(tenant,employee,node,assignment,image,'merge:'+boot['protection'])).fetchone()
                        check(merged,'STALE');packet.update(merged=merged['container'],generation=merged['id'])
                payload=_json(packet)
            if op=='restoreInspect':
                check(json.loads(registration['report'] or '{}').get(op) is True,'NODE_UPGRADE_REQUIRED')
                guard=boot['protection']
                def prior_task(operation,request):
                    return db.execute("""SELECT id,container,status,error FROM nodetasks20 WHERE tenant=? AND node=? AND employee=? AND assignment=? AND image=? AND op=? AND request_id=?""",(tenant,node,employee,assignment,image,operation,request)).fetchone()
                source=db.execute("SELECT container FROM nodetasks20 WHERE id=? AND tenant=? AND node=? AND employee=? AND assignment=? AND image=? AND op='manualBackup' AND status='snapshotted'",(guard,tenant,node,employee,assignment,image)).fetchone()
                sw=prior_task('restoreSwitch','switch:'+guard);merge=prior_task('restoreMerge','merge:'+guard)
                check(source and sw and sw['status']=='failed' and sw['error']=='SWITCH_UNKNOWN' and merge and merge['status']=='verified','STALE')
                last=db.execute("SELECT status FROM nodetasks20 WHERE tenant=? AND employee=? AND op='restoreInspect' AND request_id LIKE ? ORDER BY rowid DESC LIMIT 1",(tenant,employee,'inspect:'+guard+':%')).fetchone()
                check(not last or last['status']=='failed','NODE_BUSY')
                payload=_json(dict(switchId=sw['id'],original=source['container'],generation=merge['id'],merged=merge['container']))
            if op=='snapshotVerify':
                check(json.loads(registration['report'] or '{}').get('snapshotVerify') is True,'NODE_UPGRADE_REQUIRED')
                record=db.execute("""SELECT s.source,s.target,q.container FROM snapshot_receipts53 s JOIN nodetasks20 q ON s.task=q.id
                    WHERE s.task=? AND s.tenant=? AND s.employee=? AND q.node=? AND q.assignment=? AND q.status='snapshotted'""",
                    (boot['snapshot'],tenant,employee,node,assignment)).fetchone()
                check(record,'NOT_FOUND')
                check(not db.execute("""SELECT 1 FROM snapshot_checks53 c JOIN nodetasks20 q ON c.task=q.id
                    WHERE c.snapshot=? AND q.status='pending'""",(boot['snapshot'],)).fetchone(),'NODE_BUSY')
                payload=_json(dict(snapshot=boot['snapshot'],source=record['source'],target=record['target'],containerId=record['container']))
            if op in ('upgradeApply','upgradeSnapshot'):
                if op=='upgradeApply':
                    prior=db.execute("""SELECT * FROM nodetasks20 WHERE id=? AND tenant=? AND employee=? AND node=? AND assignment=? AND image=?
                        AND status='snapshotted' AND op='upgradeSnapshot' AND container=?""",(boot['snapshot'],tenant,employee,node,assignment,image,boot['containerId'])).fetchone()
                    check(prior,'STALE')
                    last=(tenant,node,employee,assignment,image,'upgradeSnapshot',prior['request_id'])
                    expected=hmac.digest(key,b'node-task-v1\0'+_json(last)+_json(dict(containerId=boot['containerId'],target=boot['target'])),'sha256')
                    check(hmac.compare_digest(expected,prior['fingerprint']),'STALE')
            tid = secrets.token_hex(16)
            sealed = _crypt('seal', key, (tid, *identity), payload) if op in ('activate','freeze','replaceKey','repoApply','repoProbe','kbPolicy','upgradeCheck','upgradeSnapshot','upgradeApply','snapshotVerify','manualBackup','restoreStage','restoreAudit','restoreMerge','restoreSwitch','restoreInspect') else None
            db.execute('''INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint,sealed)
                          VALUES(?,?,?,?,?,?,?,?,?,?)''', (tid, *identity, fingerprint, sealed))
            if op=='snapshotVerify':db.execute('INSERT INTO snapshot_checks53 VALUES(?,?,NULL)',(tid,boot['snapshot']))
            return dict(taskId=tid, status='pending')

    def recover_upgrade(self,tenant,employee,task,snapshot,original,target):
        # Only replay the already authorized packet; never synthesize a success receipt.
        key=_key()
        with self.org._tx(True) as db:
            row=db.execute("""SELECT q.* FROM nodetasks20 q JOIN node_assignments20 a USING(tenant,node,employee,assignment,image)
                WHERE q.id=? AND q.tenant=? AND q.employee=? AND q.op='upgradeApply' AND q.request_id=?
                AND q.status='failed' AND q.error='UPGRADE_UNKNOWN' AND q.container='' AND q.delivered=1""",
                (task,tenant,employee,'apply:'+snapshot)).fetchone()
            check(row,'STALE')
            check(db.execute("SELECT 1 FROM nodetasks20 WHERE id=? AND tenant=? AND employee=? AND status='snapshotted' AND container=?",(snapshot,tenant,employee,original)).fetchone(),'STALE')
            check(not db.execute('SELECT 1 FROM nodetasks20 WHERE tenant=? AND employee=? AND rowid>(SELECT rowid FROM nodetasks20 WHERE id=?)',(tenant,employee,task)).fetchone(),'STALE')
            _execution_node(db,tenant,row['node'])
            identity=(tenant,row['node'],employee,row['assignment'],row['image'],row['op'],row['request_id'])
            payload=_json(dict(containerId=original,target=target,snapshot=snapshot))
            check(hmac.compare_digest(row['fingerprint'],hmac.digest(key,b'node-task-v1\0'+_json(identity)+payload,'sha256')),'REQUEST_CONFLICT')
            sealed=_crypt('seal',key,(task,*identity),payload)
            db.execute("CREATE TABLE IF NOT EXISTS upgrade_recovery42(task TEXT,stamp INTEGER,error TEXT)")
            db.execute('INSERT INTO upgrade_recovery42 VALUES(?,?,?)',(task,nodes20.now(),row['error']))
            db.execute("UPDATE nodetasks20 SET status='pending',sealed=?,error='',delivered=0 WHERE id=?",(sealed,task))

    def backup_capable(self,tenant,node):
        with self.org._tx() as db:
            current=_execution_node(db,tenant,node)
            check(current['seen'] and 0<=nodes20.now()-current['seen']<nodes20.OFFLINE_AFTER,'NODE_OFFLINE')
            report=db.execute('SELECT report FROM nodes20 WHERE id=?',(node,)).fetchone()
            return json.loads(report['report'] or '{}').get('manualBackup') is True

    def staged_history(self,t,e,guard):
        with self.org._tx() as db:
            row=db.execute("""SELECT id AS taskId,status,error,container AS candidate FROM nodetasks20
                WHERE tenant=? AND employee=? AND request_id=? AND op='restoreStage'""",(t,e,'stage:'+guard)).fetchone()
            if not row:return None
            audit=db.execute("""SELECT id AS taskId,status,error FROM nodetasks20 WHERE tenant=? AND employee=?
                AND op='restoreAudit' AND request_id LIKE ? ORDER BY rowid DESC LIMIT 1""",(t,e,'audit:'+guard+':%')).fetchone()
            merge=db.execute("""SELECT id AS taskId,status,error,container AS candidate FROM nodetasks20 WHERE tenant=? AND employee=?
                AND op='restoreMerge' AND request_id=?""",(t,e,'merge:'+guard)).fetchone()
            switch=db.execute("""SELECT id AS taskId,status,error,container FROM nodetasks20 WHERE tenant=? AND employee=? AND op='restoreSwitch' AND request_id=?""",(t,e,'switch:'+guard)).fetchone()
            if switch and switch['error']=='SWITCH_UNKNOWN':
                probe=db.execute("""SELECT id AS taskId,status,error,container FROM nodetasks20 WHERE tenant=? AND employee=? AND op='restoreInspect' AND request_id LIKE ? ORDER BY rowid DESC LIMIT 1""",(t,e,'inspect:'+guard+':%')).fetchone()
                if probe:switch=probe
            return dict(dict(row),switch=dict(switch) if switch else None,audit=dict(audit) if audit else None,merge=dict(merge) if merge else None)

    def restore_source(self,tenant,employee,node,assignment,image,source):
        # Preflight only for the same image and assignment. Never trust client-supplied pins.
        with self.org._tx() as db:
            _execution_node(db,tenant,node)
            row=db.execute("""SELECT s.source FROM snapshot_receipts53 s JOIN nodetasks20 q ON q.id=s.task
                WHERE s.tenant=? AND s.employee=? AND q.node=? AND q.assignment=? AND q.status='snapshotted'
                AND s.task=?""",(tenant,employee,node,assignment,source)).fetchone()
            check(row,'NOT_FOUND');check(row['source']==image,'VERSION_CONFLICT')

    def snapshot_history(self,tenant,employee,*,all_rows=False):
        # A signed creation receipt is not proof that the file still exists or can be restored.
        with self.org._tx() as db:
            rows=db.execute("""SELECT s.task AS taskId,s.source,s.target,s.received,
                q.status AS validation,q.error AS error,c.checked FROM snapshot_receipts53 s
                LEFT JOIN snapshot_checks53 c ON c.rowid=(SELECT max(x.rowid) FROM snapshot_checks53 x WHERE x.snapshot=s.task)
                LEFT JOIN nodetasks20 q ON q.id=c.task
                JOIN tenants t ON t.org=s.tenant AND t.enabled=1 WHERE s.tenant=? AND s.employee=?
                ORDER BY s.received DESC,s.rowid DESC LIMIT ?""",(tenant,employee,-1 if all_rows else 20)).fetchall()
        return [dict(row) for row in rows]

    def upgrade_pending(self,node):
        # Manual preflight and snapshots run outside rollouts51. Never expose the other tenant.
        with self.org._tx() as db:
            return db.execute("""SELECT 1 FROM nodetasks20 WHERE node=? AND status='pending'
                AND op IN ('upgradeCheck','upgradeSnapshot','upgradeApply','snapshotVerify','manualBackup','restoreStage','restoreAudit','restoreMerge','restoreSwitch','restoreInspect') LIMIT 1""",(node,)).fetchone() is not None

    def get(self, tenant, task_id):
        check(type(tenant) is str and type(task_id) is str)
        with self.org._tx() as db:
            row = db.execute('''SELECT q.id AS taskId,node AS nodeId,employee AS employeeId,
                                assignment AS assignmentId,status,container AS containerId,error AS errorCode
                                FROM nodetasks20 q JOIN tenants t ON t.org=q.tenant AND t.enabled=1
                                WHERE q.tenant=? AND q.id=?''', (tenant, task_id)).fetchone()
            check(row, 'NOT_FOUND')
            return dict(row)

    @staticmethod
    def _image(db,node,body):
        from pathlib import Path
        import stat
        index=body['index'];check(type(index) is int and 0<=index<1024)
        row=db.execute("""SELECT * FROM nodetasks20 WHERE id=? AND node=? AND delivered=1
            AND status='pending' AND op IN ('upgradeCheck','migrationImage')""",(body['taskId'],node)).fetchone()
        check(row,'FORBIDDEN');_execution_node(db,row['tenant'],node)
        identity=tuple(row[k] for k in ('id','tenant','node','employee','assignment','image','op','request_id'))
        if row['op']=='migrationImage':
            target=row['image'];check(target==os.getenv('DE_NODE_IMAGE'),'VERSION_DENIED')
        else:
            target=json.loads(_crypt('open',_key(),identity,row['sealed']))['target']
            check(target in json.loads(os.getenv('DE_WORKER_CATALOG','{}')).values(),'VERSION_DENIED')
        root=Path(os.getenv('DE_IMAGE_STORE',''));check(root.is_absolute(),'TARGET_MISSING')
        block=4<<20
        try:
            record=json.loads((root/'index.json').read_bytes())[target]
            digest,size=record['sha256'],record['size']
            check(type(digest) is str and re.fullmatch('[0-9a-f]{64}',digest) and type(size) is int and 0<size<=4<<30 and index*block<size,'IMAGE_MANIFEST')
            with os.fdopen(os.open(root/(digest+'.tar.gz'),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)),'rb') as f:
                info=os.fstat(f.fileno());check(stat.S_ISREG(info.st_mode) and info.st_size==size,'IMAGE_SIZE')
                f.seek(index*block);data=f.read(block);check(len(data)==min(size-index*block,block),'IMAGE_SIZE')
        except (OSError,KeyError,TypeError,json.JSONDecodeError):raise ValueError('TARGET_MISSING') from None
        return dict(taskId=row['id'],target=target,index=index,size=size,sha256=digest,data=base64.b64encode(data).decode('ascii'))

    def receive(self, path, body, raw, signature):
        check(path in ('/node/poll', '/node/receipt','/node/chunk','/node/image') and type(body) is dict and type(raw) is bytes)
        poll = path == '/node/poll'
        chunk=path=='/node/chunk'
        check(set(body)==(_POLL|{'index','taskId'} if path=='/node/image' else _POLL|{'index','last','data','taskId'} if chunk else _POLL if poll else _RECEIPT))
        check(all(type(body[k]) is str for k in body.keys()-{'seq','index','last'}))
        tenant, node, seq = body['tenantId'], body['nodeId'], body['seq']
        check(type(seq) is int and 0 < seq <= nodes20.MAX_INT)
        check(_json(json.loads(raw)) == _json(body), 'FORBIDDEN')
        with self.org._tx() as db:
            key = _node(db, tenant, node)['public_key']
        nodes20.verify(key, signature, raw)
        checked=None
        if poll:
            # No remote calls under SQLite's write lock. Once delivered, replay must
            # reconcile the original handoff rather than pretending it never ran.
            with self.org._tx() as db:
                job=self._head(db,tenant,node)
            if job and job['op']=='restoreSwitch' and not job['delivered']:
                if self.identity_check is None:raise ValueError('IM_CHECK_UNAVAILABLE')
                identity=tuple(job[k] for k in ('id','tenant','node','employee','assignment','image','op','request_id'))
                grant=json.loads(_crypt('open',_key(),identity,job['sealed']))
                active=self.identity_check(dict(tenant=job['tenant'],employee=job['employee'],assignment=job['assignment'],
                                                computer=grant['computer'],owner=grant['owner']))
                checked=(job['id'],active)
        # Recheck the verified key and authority under the same write lock as the
        # report sequence and delivery/receipt. A rejection rolls back both.
        with self.org._tx(True) as db:
            check(_node(db, tenant, node)['public_key'] == key, 'FORBIDDEN')
            check(db.execute('UPDATE nodes20 SET seq=? WHERE tenant=? AND id=? AND seq<?',
                             (seq, tenant, node, seq)).rowcount, 'STALE_REPORT')
            if path=='/node/image':return self._image(db,node,body)
            if chunk:
                reply=self._chunk(db,tenant,node,body)
                db.execute("""INSERT INTO copy_progress23(task,highest,advanced) VALUES(?,?,?)
                    ON CONFLICT(task) DO UPDATE SET highest=excluded.highest,advanced=excluded.advanced
                    WHERE excluded.highest>copy_progress23.highest""",(body['taskId'],body['index'],nodes20.now()))
                return reply
            if poll:
                return dict(ok=True, nodeId=node, task=self._poll(db, tenant, node, checked))
            target=db.execute('SELECT tenant FROM nodetasks20 WHERE id=? AND node=?',(body['taskId'],node)).fetchone()
            check(target,'NOT_FOUND')
            _execution_node(db,target['tenant'],node)
            self._receipt(db, target['tenant'], node, body)
            return dict(ok=True, nodeId=node, taskId=body['taskId'])

    @staticmethod
    def _head(db, tenant, node):
        return db.execute("""SELECT q.* FROM nodetasks20 q JOIN tenants t ON q.tenant=t.org AND t.enabled=1
                            WHERE q.node=? AND q.status='pending' AND ((q.tenant=? AND EXISTS(SELECT 1 FROM node_default42 d WHERE d.node=q.node AND d.tenant=q.tenant AND d.enabled=1)) OR EXISTS(
                            SELECT 1 FROM node_access42 g JOIN nodes20 n ON n.id=g.node
                            WHERE g.node=q.node AND g.tenant=q.tenant AND EXISTS(
                            SELECT 1 FROM json_each(n.report,'$.preparedTenants') WHERE value=q.tenant)))
                            ORDER BY q.rowid LIMIT 1""", (node, tenant)).fetchone()

    @staticmethod
    def _poll(db, tenant, node, checked=None):
        row=Tasks._head(db,tenant,node)
        if row and row['op']=='restoreSwitch' and not row['delivered']:
            # Never release a newly selected job on another task's authorization.
            if not checked or checked[0]!=row['id']:return None
            if checked[1] is not True:
                db.execute("UPDATE nodetasks20 SET status='failed',error='IM_REVOKED',sealed=NULL WHERE id=? AND delivered=0",(row['id'],))
                return None
        if not row:
            return None
        shared=row['tenant']!=tenant
        tenant=row['tenant']
        _execution_node(db,tenant,node)
        task = dict(taskId=row['id'], employeeId=row['employee'], assignmentId=row['assignment'],
                    imageId=row['image'], op=row['op'])
        if row['op'] in ('grantProbe','activate','freeze','export','import','takeover','restore','isolate','replaceKey','repoApply','repoProbe','kbPolicy','upgradeCheck','upgradeSnapshot','upgradeApply','snapshotVerify','manualBackup','restoreStage','restoreAudit','restoreMerge','restoreSwitch','restoreInspect'):
            identity = (row['id'], tenant, node, row['employee'], row['assignment'], row['image'],
                        row['op'], row['request_id'])
            check(type(row['sealed']) is bytes, 'STORAGE_ERROR')
            task['boot'] = json.loads(_crypt('open', _key(), identity, row['sealed']))
        if shared:task['tenantId']=tenant
        db.execute('UPDATE nodetasks20 SET delivered=1 WHERE id=?', (row['id'],))
        return task

    @staticmethod
    def _receipt(db, tenant, node, body):
        status, cid, code = body['status'], body['containerId'], body['errorCode']
        check(status in ('running', 'paused', 'idle', 'failed', 'stopped','exported','verified','isolated','ready','snapshotted','upgraded'))
        check(re.fullmatch('[0-9a-fA-F]{64}', cid) or (status in ('failed','isolated','ready') and not cid))
        check(not code or re.fullmatch('[A-Z][A-Z0-9_]{0,63}', code))
        row = db.execute('''SELECT status,container,error,op,request_id,image,sealed FROM nodetasks20 WHERE tenant=? AND node=?
                            AND id=? AND employee=? AND assignment=? AND delivered=1''',
                         (tenant, node, body['taskId'], body['employeeId'], body['assignmentId'])).fetchone()
        check(row, 'NOT_FOUND')
        if row['status'] != 'pending':
            check(tuple(row)[:3] == (status, cid, code), 'RECEIPT_CONFLICT')
            return
        if row['op']=='repoProbe':
            check((status in ('verified','ready') and not code and cid) or (status=='failed' and code),'STATE_MISMATCH')
        elif row['op'] in ('migrationImage','grantProbe'):
            check(not cid and ((status=='ready' and not code) or (status=='failed' and code)),'STATE_MISMATCH')
        elif row['op']=='upgradeApply':
            identity=(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],row['op'],row['request_id'])
            packet=json.loads(_crypt('open',_key(),identity,row['sealed']))
            check((status=='upgraded' and not code and cid!=packet['containerId']) or (status=='failed' and code),'STATE_MISMATCH')
            if status=='upgraded':
                check(db.execute('UPDATE node_assignments20 SET image=? WHERE tenant=? AND node=? AND employee=? AND assignment=? AND image=?',
                      (packet['target'],tenant,node,body['employeeId'],body['assignmentId'],row['image'])).rowcount==1,'STATE_MISMATCH')
        elif row['op']=='restoreInspect':
            identity=(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],row['op'],row['request_id'])
            grant=json.loads(_crypt('open',_key(),identity,row['sealed']))
            check((status=='paused' and cid in (grant['merged'],grant['original']) and not code) or
                  (status=='failed' and not cid and code=='SWITCH_UNKNOWN'),'STATE_MISMATCH')
        elif row['op']=='restoreSwitch':
            identity=(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],row['op'],row['request_id'])
            grant=json.loads(_crypt('open',_key(),identity,row['sealed']))
            check((status=='paused' and cid==grant['merged'] and not code) or (status=='failed' and not cid and code),'STATE_MISMATCH')
        elif row['op']=='restoreMerge':
            identity=(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],row['op'],row['request_id'])
            grant=json.loads(_crypt('open',_key(),identity,row['sealed']))
            check((status=='verified' and cid and cid not in (grant['candidate'],grant['original'],grant['containerId']) and not code) or (status=='failed' and not cid and code),'STATE_MISMATCH')
        elif row['op']=='restoreAudit':
            identity=(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],row['op'],row['request_id'])
            grant=json.loads(_crypt('open',_key(),identity,row['sealed']))
            check((status=='verified' and cid==grant['candidate'] and not code) or (status=='failed' and not cid and code),'STATE_MISMATCH')
        elif row['op']=='restoreStage':
            identity=(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],row['op'],row['request_id'])
            grant=json.loads(_crypt('open',_key(),identity,row['sealed']))
            check((status=='verified' and cid and cid not in (grant['original'],grant['containerId']) and not code) or
                  (status=='failed' and not cid and code),'STATE_MISMATCH')
        elif row['op']=='snapshotVerify':
            identity=(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],row['op'],row['request_id'])
            original=json.loads(_crypt('open',_key(),identity,row['sealed']))['containerId']
            check(cid==original and ((status=='verified' and not code) or (status=='failed' and code)),'STATE_MISMATCH')
            check(db.execute('UPDATE snapshot_checks53 SET checked=? WHERE task=?',(nodes20.now(),body['taskId'])).rowcount==1,'NOT_FOUND')
        elif row['op'] in ('upgradeCheck','upgradeSnapshot','manualBackup'):
            identity=(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],row['op'],row['request_id'])
            packet=json.loads(_crypt('open',_key(),identity,row['sealed']))
            expected=packet['containerId']
            check((status==('ready' if row['op']=='upgradeCheck' else 'snapshotted') and not code and cid==expected) or (status=='failed' and code and cid in ('',expected)),'STATE_MISMATCH')
            if status=='snapshotted':
                db.execute('INSERT INTO snapshot_receipts53 VALUES(?,?,?,?,?,?)',
                           (body['taskId'],tenant,body['employeeId'],row['image'],packet['target'],nodes20.now()))
        elif row['op']=='isolate':
            check((status=='isolated' and not code) or (status=='failed' and code),'STATE_MISMATCH')
        elif row['op']=='takeover':
            expected=db.execute("SELECT container FROM nodetasks20 WHERE tenant=? AND request_id=? AND status='verified'",(tenant,'import:'+row['request_id'].split(':')[1])).fetchone()
            check(expected and ((status=='running' and not code and cid==expected['container']) or (status=='failed' and code)),'STATE_MISMATCH')
        elif row['op'] in ('export','import'):
            mid=row['request_id'].split(':')[1]
            exporting=row['op']=='export'
            check((status=='failed' and code) or (status==('exported' if exporting else 'verified') and not code),'STATE_MISMATCH')
            if exporting:
                if status=='exported':
                    check(db.execute('SELECT 1 FROM copy_chunks23 WHERE tenant=? AND migration=? AND final=1',(tenant,mid)).fetchone(),'STATE_MISMATCH')
                    check(db.execute("SELECT 1 FROM nodetasks20 WHERE tenant=? AND request_id=? AND container=? AND status='stopped'",(tenant,'migration-freeze:'+mid,cid)).fetchone(),'STATE_MISMATCH')
                check(db.execute("UPDATE nodetasks20 SET status=?,sealed=CASE WHEN ? THEN NULL ELSE sealed END WHERE tenant=? AND request_id=? AND status='blocked'",('pending' if status=='exported' else 'failed',status=='failed',tenant,'import:'+mid)).rowcount==1,'STATE_MISMATCH')
            if not exporting or status=='failed':db.execute('DELETE FROM copy_chunks23 WHERE tenant=? AND migration=?',(tenant,mid))
        elif row['op']=='restore':
            pinned=json.loads(_crypt('open',_key(),(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],'restore',row['request_id']),row['sealed']))
            check((status=='running' and not code and cid==pinned['containerId']) or (status=='failed' and code),'STATE_MISMATCH')
        elif row['op']=='freeze':
            check((status=='stopped' and not code) or (status=='failed' and code),'STATE_MISMATCH')
            identity=(body['taskId'],tenant,node,body['employeeId'],body['assignmentId'],row['image'],'freeze',row['request_id'])
            expected=json.loads(_crypt('open',_key(),identity,row['sealed']))['containerId']
            check(not cid or cid==expected,'STATE_MISMATCH')
        else:check(status not in ('stopped','verified','exported','isolated','ready','snapshotted','upgraded'),'STATE_MISMATCH')
        db.execute('UPDATE nodetasks20 SET status=?,container=?,error=?,sealed=NULL WHERE id=?',
                   (status, cid, code, body['taskId']))
