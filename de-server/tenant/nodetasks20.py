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
    row = db.execute('''SELECT n.public_key,n.seen FROM nodes20 n JOIN tenants t ON n.tenant=t.org
                        WHERE n.tenant=? AND n.id=? AND n.revoked=0 AND t.enabled=1''',
                     (tenant, node)).fetchone()
    check(row and row['public_key'], 'FORBIDDEN')
    return row


class Tasks:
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
            db.execute("""CREATE INDEX IF NOT EXISTS pending20 ON nodetasks20(tenant,node)
                          WHERE status='pending'""")

            db.execute("""CREATE TABLE IF NOT EXISTS copy_chunks23(tenant TEXT,migration TEXT,part INTEGER,payload BLOB,final INTEGER,PRIMARY KEY(tenant,migration,part))""")

            if 'runtime_epoch' not in {x['name'] for x in db.execute('PRAGMA table_info(nodetasks20)')}:
                db.execute("ALTER TABLE nodetasks20 ADD COLUMN runtime_epoch TEXT NOT NULL DEFAULT ''")

            db.execute("""CREATE TABLE IF NOT EXISTS copy_progress23(
                task TEXT PRIMARY KEY REFERENCES nodetasks20(id),highest INTEGER NOT NULL,advanced INTEGER NOT NULL)""")

    def copy_progress(self,t,e,mid):
        with self.org._tx() as db:
            rows=db.execute("""SELECT q.op,q.status,p.advanced FROM nodetasks20 q LEFT JOIN copy_progress23 p ON p.task=q.id
                WHERE q.tenant=? AND q.employee=? AND q.request_id IN (?,?)""",(t,e,'export:'+mid,'import:'+mid)).fetchall()
            return (any(r['op']=='export' and r['status']=='exported' for r in rows),
                    max((r['advanced'] or 0 for r in rows),default=0))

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

    def restore_source(self,r,image):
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
                check(r['stage'] in ('copying','isolating') and imp['status'] in ('pending','cancelled') and
                      (imp['op'],imp['node'],imp['employee'],imp['assignment'],imp['image'])==('import',r['target'],e,r['assignment'],image),'TOO_LATE')
                fence=db.execute('SELECT * FROM nodetasks20 WHERE tenant=? AND request_id=?',(t,'isolate:'+mid)).fetchone()
                if not fence:
                    _node(db,t,r['target'])
                    check(imp['status']=='pending','STATE_MISMATCH')
                    # Cancel further downloads atomically with the isolation request. The node's
                    # exclusive session lock serializes the inspection after any in-flight import.
                    db.execute("UPDATE nodetasks20 SET status='cancelled',sealed=NULL WHERE id=?",(imp['id'],))
                    db.execute('DELETE FROM copy_chunks23 WHERE tenant=? AND migration=?',(t,mid))
                    identity=(secrets.token_hex(16),t,r['target'],e,r['assignment'],image,'isolate','isolate:'+mid)
                    key=_key();payload=_json(dict(importId=imp['id'],migrationId=mid))
                    db.execute("""INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint,sealed)
                        VALUES(?,?,?,?,?,?,?,?,?,?)""",(*identity,hmac.digest(key,_json(identity),'sha256'),_crypt('seal',key,identity,payload)))
                    return None
                check((fence['node'],fence['employee'],fence['assignment'],fence['image'],fence['op'])==
                      (r['target'],e,r['assignment'],image,'isolate'),'STATE_MISMATCH')
                if fence['status']=='pending':return None
                if fence['status']!='isolated' or fence['error']:return fence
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
            old=db.execute("SELECT status FROM nodetasks20 WHERE tenant=? AND request_id=?",(t,'import:'+mid)).fetchone()
            if old:
                return {'verified':'verified','failed':'unknown'}.get(old['status'],'copying')
            check(db.execute("""SELECT 1 FROM nodetasks20 WHERE tenant=? AND employee=? AND node=? AND assignment=?
                AND image=? AND request_id=? AND status='stopped' AND container=? AND op='freeze'""",
                (t,e,src,r['assignment'],image,'migration-freeze:'+mid,r['container'])).fetchone(),'STATE_MISMATCH')
            key=_key();secret=secrets.token_hex(32)
            for op,node,status in [('export',src,'pending'),('import',dst,'blocked')]:
                task=secrets.token_hex(16);identity=(task,t,node,e,r['assignment'],image,op,op+':'+mid)
                payload=_json(dict(source=src,target=dst,migrationId=mid,containerId=r['container'],key=secret))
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
        check(op in ('activate', 'pause', 'resume', 'state', 'freeze','replaceKey','kbPolicy') and type(boot) is dict and (op in ('activate','freeze','replaceKey','kbPolicy') or not boot))
        if op=='freeze':
            check(set(boot)=={'containerId','migrationId'} and all(type(v) is str for v in boot.values())
                  and re.fullmatch('[0-9a-f]{64}',boot['containerId']) and re.fullmatch('[0-9a-f]{32}',boot['migrationId'])
                  and request_id=='migration-freeze:'+boot['migrationId'])
        payload = _json(boot)
        key = _key()
        identity = (tenant, node, employee, assignment, image, op, request_id)
        fingerprint = hmac.digest(key, b'node-task-v1\0'+_json(identity)+payload, 'sha256')
        with self.org._tx(True) as db:
            current = _node(db, tenant, node)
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
            tid = secrets.token_hex(16)
            sealed = _crypt('seal', key, (tid, *identity), payload) if op in ('activate','freeze','replaceKey','kbPolicy') else None
            db.execute('''INSERT INTO nodetasks20(id,tenant,node,employee,assignment,image,op,request_id,fingerprint,sealed)
                          VALUES(?,?,?,?,?,?,?,?,?,?)''', (tid, *identity, fingerprint, sealed))
            return dict(taskId=tid, status='pending')

    def get(self, tenant, task_id):
        check(type(tenant) is str and type(task_id) is str)
        with self.org._tx() as db:
            row = db.execute('''SELECT q.id AS taskId,node AS nodeId,employee AS employeeId,
                                assignment AS assignmentId,status,container AS containerId,error AS errorCode
                                FROM nodetasks20 q JOIN tenants t ON t.org=q.tenant AND t.enabled=1
                                WHERE q.tenant=? AND q.id=?''', (tenant, task_id)).fetchone()
            check(row, 'NOT_FOUND')
            return dict(row)

    def receive(self, path, body, raw, signature):
        check(path in ('/node/poll', '/node/receipt','/node/chunk') and type(body) is dict and type(raw) is bytes)
        poll = path == '/node/poll'
        chunk=path=='/node/chunk'
        check(set(body)==(_POLL|{'index','last','data','taskId'} if chunk else _POLL if poll else _RECEIPT))
        check(all(type(body[k]) is str for k in body.keys()-{'seq','index','last'}))
        tenant, node, seq = body['tenantId'], body['nodeId'], body['seq']
        check(type(seq) is int and 0 < seq <= nodes20.MAX_INT)
        check(_json(json.loads(raw)) == _json(body), 'FORBIDDEN')
        with self.org._tx() as db:
            key = _node(db, tenant, node)['public_key']
        nodes20.verify(key, signature, raw)
        # Recheck the verified key and authority under the same write lock as the
        # report sequence and delivery/receipt. A rejection rolls back both.
        with self.org._tx(True) as db:
            check(_node(db, tenant, node)['public_key'] == key, 'FORBIDDEN')
            check(db.execute('UPDATE nodes20 SET seq=? WHERE tenant=? AND id=? AND seq<?',
                             (seq, tenant, node, seq)).rowcount, 'STALE_REPORT')
            if chunk:
                reply=self._chunk(db,tenant,node,body)
                db.execute("""INSERT INTO copy_progress23(task,highest,advanced) VALUES(?,?,?)
                    ON CONFLICT(task) DO UPDATE SET highest=excluded.highest,advanced=excluded.advanced
                    WHERE excluded.highest>copy_progress23.highest""",(body['taskId'],body['index'],nodes20.now()))
                return reply
            if poll:
                return dict(ok=True, nodeId=node, task=self._poll(db, tenant, node))
            self._receipt(db, tenant, node, body)
            return dict(ok=True, nodeId=node, taskId=body['taskId'])

    @staticmethod
    def _poll(db, tenant, node):
        row = db.execute("""SELECT * FROM nodetasks20 WHERE tenant=? AND node=? AND status='pending'
                            ORDER BY rowid LIMIT 1""", (tenant, node)).fetchone()
        if not row:
            return None
        task = dict(taskId=row['id'], employeeId=row['employee'], assignmentId=row['assignment'],
                    imageId=row['image'], op=row['op'])
        if row['op'] in ('activate','freeze','export','import','takeover','restore','isolate','replaceKey','kbPolicy'):
            identity = (row['id'], tenant, node, row['employee'], row['assignment'], row['image'],
                        row['op'], row['request_id'])
            check(type(row['sealed']) is bytes, 'STORAGE_ERROR')
            task['boot'] = json.loads(_crypt('open', _key(), identity, row['sealed']))
        db.execute('UPDATE nodetasks20 SET delivered=1 WHERE id=?', (row['id'],))
        return task

    @staticmethod
    def _receipt(db, tenant, node, body):
        status, cid, code = body['status'], body['containerId'], body['errorCode']
        check(status in ('running', 'paused', 'idle', 'failed', 'stopped','exported','verified','isolated'))
        check(re.fullmatch('[0-9a-fA-F]{64}', cid) or (status in ('failed','isolated') and not cid))
        check(not code or re.fullmatch('[A-Z][A-Z0-9_]{0,63}', code))
        row = db.execute('''SELECT status,container,error,op,request_id,image,sealed FROM nodetasks20 WHERE tenant=? AND node=?
                            AND id=? AND employee=? AND assignment=? AND delivered=1''',
                         (tenant, node, body['taskId'], body['employeeId'], body['assignmentId'])).fetchone()
        check(row, 'NOT_FOUND')
        if row['status'] != 'pending':
            check(tuple(row)[:3] == (status, cid, code), 'RECEIPT_CONFLICT')
            return
        if row['op']=='isolate':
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
        else:check(status not in ('stopped','verified','exported','isolated'),'STATE_MISMATCH')
        db.execute('UPDATE nodetasks20 SET status=?,container=?,error=?,sealed=NULL WHERE id=?',
                   (status, cid, code, body['taskId']))
