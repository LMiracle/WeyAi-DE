"""Platform-managed, outbound-only node registration and signed inventory, protocol v1."""
import base64
import hashlib
import hmac
import ipaddress
import json
import math
import re
import secrets
import sqlite3
from contextlib import closing
import shutil
import subprocess
import time

INVITE_TTL=600
OFFLINE_AFTER=45
MAX_INT=2**63-1


def now():return int(time.time())


def check(condition,error='INVALID_REQUEST'):
    if not condition:raise ValueError(error)


def digest(token):return hashlib.sha256(token.encode('ascii')).hexdigest()


def decoded(text,length):
    check(type(text) is str and text.isascii(),'FORBIDDEN')
    try:value=base64.b64decode(text,validate=True)
    except ValueError:raise ValueError('FORBIDDEN') from None
    check(len(value)==length and base64.b64encode(value).decode()==text,'FORBIDDEN')
    return value


# Use the server image's existing Node/OpenSSL Ed25519 implementation. No shell,
# no private key or token in argv. Signatures cover the exact, bounded HTTP body.
VERIFY="""const c=require('node:crypto'),fs=require('node:fs');
const input=fs.readFileSync(0),key=c.createPublicKey({format:'der',type:'spki',key:Buffer.concat([Buffer.from('302a300506032b6570032100','hex'),input.subarray(0,32)])});
process.exit(c.verify(null,input.subarray(96),key,input.subarray(32,96))?0:1)"""


def verify(key,signature,raw):
    packet=decoded(key,32)+decoded(signature,64)+raw
    try:
        result=subprocess.run([shutil.which('node') or '/usr/bin/node','-e',VERIFY],input=packet,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=4)
    except (OSError,subprocess.SubprocessError):raise ValueError('STORAGE_ERROR') from None
    check(result.returncode==0,'FORBIDDEN')


def validate_report(data):
    strings={'hostname','os','kernel','arch','ip','dockerVersion','dockerStatus','version'}
    numbers={'memoryTotal','memoryAvailable','diskTotal','diskAvailable','cpuCount','uptime'}
    check(type(data) is dict and set(data)-{'preparedTenants','preparation','instances','ready','snapshotVerify','repoProbe','manualBackup','restoreStage','restoreAudit','restoreMerge','restoreSwitch','restoreInspect','grantProbe','migrationImage','imageMissing','hostName','hostOS','hostIP'}==strings|numbers|{'cpuPercent'})
    if 'imageMissing' in data:check(data['imageMissing'] is True and data.get('migrationImage') is True and not data.get('ready'))
    if 'grantProbe' in data:check(type(data['grantProbe']) is bool)
    if 'migrationImage' in data:check(type(data['migrationImage']) is bool)
    if 'restoreInspect' in data:check(type(data['restoreInspect']) is bool)
    if 'restoreSwitch' in data:check(type(data['restoreSwitch']) is bool)
    if 'restoreMerge' in data:check(type(data['restoreMerge']) is bool)
    if 'restoreAudit' in data:check(type(data['restoreAudit']) is bool)
    if 'restoreStage' in data:check(type(data['restoreStage']) is bool)
    if 'repoProbe' in data:check(type(data['repoProbe']) is bool)
    if 'manualBackup' in data:check(type(data['manualBackup']) is bool)
    if 'snapshotVerify' in data:check(type(data['snapshotVerify']) is bool)
    if 'ready' in data:check(type(data['ready']) is bool)
    for key in ('hostName','hostOS','hostIP'):
        if key in data:check(type(data[key]) is str and data[key].isprintable() and len(data[key])<=128)
    if 'instances' in data:
        check(type(data['instances']) is list and len(data['instances'])<=150)
        for item in data['instances']:
            check(type(item) is dict and set(item)=={'id','employee','tenant','image','state','health'})
            check(all(type(x) is str and len(x)<=128 and x.isprintable() for x in item.values()))
            check(re.fullmatch('[0-9a-f]{64}',item['id']) and re.fullmatch('sha256:[0-9a-f]{64}',item['image']))
    if 'preparedTenants' in data:
        prepared=data['preparedTenants']
        check(data['version'] in ('2.0.0-rc.4.2','2.1.0-rc.1') and type(prepared) is list and len(prepared)<=128 and all(type(x) is str and re.fullmatch('[a-f0-9]{32}',x) for x in prepared) and len(set(prepared))==len(prepared))
    for k in strings:
        v=data[k]
        check(type(v) is str and v.isprintable() and len(v)<=255 and (v.strip() or k in ('ip','dockerVersion')))
    if data['ip']:ipaddress.ip_address(data['ip'])
    check(data['dockerStatus'] in ('running','unavailable'))
    check(all(type(data[k]) is int and 0<=data[k]<=MAX_INT for k in numbers))
    check(data['cpuCount']>0 and data['memoryTotal']>=data['memoryAvailable'] and data['diskTotal']>=data['diskAvailable'])
    cpu=data['cpuPercent'];check(type(cpu) in (int,float) and 0<=cpu<=100 and math.isfinite(cpu))


class Registry:
    def __init__(self,org):
        self.org=org
        # tenant is the immutable v1 wire namespace, not a business owner.
        # Rebuild the parent under a single migration lock, keeping all child FKs.
        with closing(sqlite3.connect(org.store.path,timeout=15,isolation_level=None)) as db:
            db.execute('PRAGMA foreign_keys=OFF')
            db.execute('BEGIN IMMEDIATE')
            ddl="""CREATE TABLE IF NOT EXISTS nodes20(
                tenant TEXT NOT NULL,id TEXT PRIMARY KEY,name TEXT NOT NULL,
                token_hash TEXT NOT NULL,expires INTEGER NOT NULL,request_id TEXT,public_key TEXT UNIQUE,
                revoked INTEGER NOT NULL DEFAULT 0,seq INTEGER NOT NULL DEFAULT 0,seen INTEGER,report TEXT)"""
            db.execute(ddl)
            if db.execute('PRAGMA foreign_key_list(nodes20)').fetchone():
                db.execute(ddl.replace('IF NOT EXISTS nodes20','nodes42_new'))
                db.execute('INSERT INTO nodes42_new SELECT * FROM nodes20')
                db.execute('DROP TABLE nodes20')
                db.execute('ALTER TABLE nodes42_new RENAME TO nodes20')
            db.execute("""CREATE TABLE IF NOT EXISTS node_default42(
                node TEXT PRIMARY KEY REFERENCES nodes20(id),tenant TEXT NOT NULL REFERENCES tenants(org),enabled INTEGER NOT NULL)""")
            db.execute("""INSERT OR IGNORE INTO node_default42 SELECT n.id,n.tenant,t.enabled FROM nodes20 n JOIN tenants t ON n.tenant=t.org""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS legacy_node42 AFTER INSERT ON nodes20
                WHEN EXISTS(SELECT 1 FROM tenants WHERE org=NEW.tenant AND enabled=1)
                BEGIN INSERT INTO node_default42 VALUES(NEW.id,NEW.tenant,1); END""")
            check(not db.execute('PRAGMA foreign_key_check').fetchone(),'STORAGE_ERROR')
            db.commit()
        with org._tx(True) as db:
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS node_label20 ON nodes20(tenant,name) WHERE revoked=0')

            db.execute("""CREATE TABLE IF NOT EXISTS node_access42(
                node TEXT REFERENCES nodes20(id),tenant TEXT REFERENCES tenants(org),
                granted INTEGER NOT NULL, PRIMARY KEY(node,tenant))""")

            db.execute("""CREATE TABLE IF NOT EXISTS node_prepare42(
                node TEXT REFERENCES nodes20(id),tenant TEXT REFERENCES tenants(org),request TEXT UNIQUE NOT NULL,
                stage TEXT NOT NULL,public_key TEXT UNIQUE,PRIMARY KEY(node,tenant))""")

    def recipient(self,tenant,node):
        with self.org._tx() as db:
            row=db.execute("""SELECT p.public_key FROM node_prepare42 p JOIN node_access42 g USING(node,tenant)
                JOIN nodes20 n ON n.id=g.node AND n.revoked=0 JOIN tenants t ON t.org=g.tenant AND t.enabled=1
                WHERE p.tenant=? AND p.node=? AND p.stage='ready'""",(tenant,node)).fetchone()
            return row[0] if row else None

    def pool(self,token):
        with self.org._tx() as db:
            self.org._operator(db,token,{})
            rows=[]
            for r in db.execute('SELECT * FROM nodes20 WHERE revoked=0 AND public_key IS NOT NULL ORDER BY name,id'):
                grants=[g[0] for g in db.execute('SELECT tenant FROM node_access42 WHERE node=? ORDER BY tenant',(r['id'],))]
                report=json.loads(r['report'] or '{}')
                if db.execute('SELECT 1 FROM node_default42 WHERE node=? AND enabled=1',(r['id'],)).fetchone():grants.append(r['tenant'])
                jobs={j['tenant']:j['stage'] for j in db.execute('SELECT tenant,stage FROM node_prepare42 WHERE node=?',(r['id'],))}
                rows.append(dict(nodeId=r['id'],name=r['name'],jobs=jobs,legacyScope=r['tenant'],grants=grants,
                    prepared=report.get('preparedTenants',[]),sharedCapable=report.get('version') in ('2.0.0-rc.4.2','2.1.0-rc.1'),online=bool(r['seen'] and 0<=now()-r['seen']<OFFLINE_AFTER)))
            return rows

    def available(self,tenant):
        with self.org._tx() as db:
            rows=[]
            for r in db.execute("""SELECT n.* FROM nodes20 n LEFT JOIN node_default42 a ON a.node=n.id AND a.enabled=1
                  JOIN tenants t ON t.org=? AND t.enabled=1 LEFT JOIN node_access42 g ON g.node=n.id AND g.tenant=t.org
                  WHERE n.revoked=0 AND n.public_key IS NOT NULL AND (a.tenant=t.org OR g.node IS NOT NULL) ORDER BY n.id""",(tenant,)):
                report=json.loads(r['report'] or '{}')
                if r['tenant']!=tenant and tenant not in report.get('preparedTenants',[]):continue
                status='online' if r['seen'] and 0<=now()-r['seen']<OFFLINE_AFTER else 'offline'
                rows.append(dict(nodeId=r['id'],name=r['name'],status=status,report=report))
            return rows

    def admin(self,token,op,body):
        platform='tenantId' not in body and op in ('nodeInvite','nodeList','nodeRevoke')
        tenant=None if platform else self.org.scoped_operator(token,body)['tenant']
        with self.org._tx(op!='nodeList') as db:
            if platform:self.org._operator(db,token,body)
            stamp=now()
            if op=='nodeAccess':
                check((set(body)=={'tenantId','nodeId','enabled'} or (set(body)=={'tenantId','nodeId','enabled','prepare'} and body['prepare'] is True and body['enabled'] is True)) and type(body['enabled']) is bool and type(body['nodeId']) is str)
                self.org._operator(db,token,body)
                nid=body['nodeId']
                r=db.execute('SELECT * FROM nodes20 WHERE id=? AND revoked=0 AND public_key IS NOT NULL',(nid,)).fetchone()
                check(r,'NOT_FOUND')
                if r['tenant']==tenant:
                    if not body['enabled']:
                        check(not db.execute("SELECT 1 FROM nodetasks20 WHERE node=? AND tenant=? AND status='pending'",(nid,tenant)).fetchone(),'NODE_BUSY')
                    check(db.execute('UPDATE node_default42 SET enabled=? WHERE node=? AND tenant=?',(int(body['enabled']),nid,tenant)).rowcount,'NOT_FOUND')
                    return dict(ok=True,enabled=body['enabled'])
                if body['enabled']:
                    check(json.loads(r['report'] or '{}').get('version') in ('2.0.0-rc.4.2','2.1.0-rc.1'),'NODE_UPGRADE_REQUIRED')
                    if body.get('prepare'):
                        check(r['seen'] and 0<=stamp-r['seen']<OFFLINE_AFTER,'NODE_OFFLINE')
                        old=db.execute('SELECT * FROM node_prepare42 WHERE node=? AND tenant=?',(nid,tenant)).fetchone()
                        if old and old['stage'] in ('pending','ready'):
                            return dict(stage=old['stage'],requestId=old['request'])
                        check(not db.execute('SELECT 1 FROM node_access42 WHERE node=? AND tenant=?',(nid,tenant)).fetchone(),'NODE_BUSY')
                        check(db.execute("SELECT count(*) FROM node_prepare42 WHERE node=? AND stage IN ('ready','pending')",(nid,)).fetchone()[0]<128,'NO_CAPACITY')
                        rid=secrets.token_hex(16)
                        db.execute("""INSERT INTO node_prepare42(node,tenant,request,stage) VALUES(?,?,?,'pending')
                            ON CONFLICT(node,tenant) DO UPDATE SET request=excluded.request,stage='pending'""",(nid,tenant,rid))
                        return dict(stage='pending',requestId=rid)
                    check(tenant in json.loads(r['report'] or '{}').get('preparedTenants',[]),'NODE_SCOPE_MISSING')
                    db.execute('INSERT OR IGNORE INTO node_access42 VALUES(?,?,?)',(nid,tenant,stamp))
                else:
                    check(not db.execute('SELECT 1 FROM node_assignments20 WHERE node=? AND tenant=?',(nid,tenant)).fetchone(),'NODE_BUSY')
                    db.execute("UPDATE node_prepare42 SET stage='cancelled' WHERE node=? AND tenant=?",(nid,tenant))
                    db.execute('DELETE FROM node_access42 WHERE node=? AND tenant=?',(nid,tenant))
                return dict(ok=True,enabled=body['enabled'])
            if op=='nodeInvite':
                check(set(body)==({'name'} if platform else {'tenantId','name'}))
                name=body['name'];check(type(name) is str and 0<len(name)<=80 and name.isprintable() and name.strip()==name)
                db.execute('UPDATE nodes20 SET revoked=1 WHERE tenant=? AND name=? AND public_key IS NULL AND expires<=?',(tenant,name,stamp))
                check(not db.execute('SELECT 1 FROM nodes20 WHERE tenant=? AND name=? AND revoked=0',(tenant,name)).fetchone(),'NODE_EXISTS')
                if platform:
                    check(not db.execute('SELECT 1 FROM nodes20 WHERE name=? AND revoked=0 AND (public_key IS NOT NULL OR expires>?)',(name,stamp)).fetchone(),'NODE_EXISTS')
                    tenant=secrets.token_hex(16)
                key=secrets.token_urlsafe(32);nid=secrets.token_hex(16);expiry=stamp+INVITE_TTL
                db.execute('INSERT INTO nodes20(tenant,id,name,token_hash,expires) VALUES(?,?,?,?,?)',(tenant,nid,name,digest(key),expiry))
                return dict(tenantId=tenant,nodeId=nid,token=key,expiresAt=expiry)
            if op=='nodeRevoke':
                check(set(body)==({'nodeId'} if platform else {'tenantId','nodeId'}) and type(body['nodeId']) is str)
                if platform:
                    target=db.execute('SELECT tenant FROM nodes20 WHERE id=?',(body['nodeId'],)).fetchone();check(target,'NOT_FOUND');tenant=target[0]
                check(not db.execute("SELECT 1 FROM node_prepare42 WHERE node=? AND stage='pending'",(body['nodeId'],)).fetchone(),'NODE_BUSY')
                check(not db.execute('SELECT 1 FROM node_access42 WHERE node=?',(body['nodeId'],)).fetchone(),'NODE_BUSY')
                check(db.execute('UPDATE nodes20 SET revoked=1 WHERE tenant=? AND id=?',(tenant,body['nodeId'])).rowcount,'NOT_FOUND')
                return dict(ok=True)
            check(op=='nodeList' and set(body)==(set() if platform else {'tenantId'}))
            rows=[]
            for r in db.execute('SELECT id,name,expires,revoked,seen,seq,report,public_key FROM nodes20 WHERE (? IS NULL OR tenant=?) ORDER BY rowid DESC',(tenant,tenant)):
                if r['revoked']:status='revoked'
                elif not r['public_key']:status='expired' if r['expires']<=stamp else 'pending'
                else:status='online' if r['seen'] and stamp-r['seen']<OFFLINE_AFTER else 'offline'
                rows.append(dict(tenantId=tenant,nodeId=r['id'],name=r['name'],status=status,lastSeen=r['seen'],seq=r['seq'],report=json.loads(r['report']) if r['report'] else None))
            return dict(nodes=rows)

    def receive(self,path,body,raw,signature):
        tenant,nid=body.get('tenantId'),body.get('nodeId')
        check(type(tenant) is str and type(nid) is str and re.fullmatch('[a-f0-9]{32}',nid))
        scope=(tenant,nid)
        registering=path=='/node/register'
        with self.org._tx(registering) as db:
            row=db.execute('''SELECT n.* FROM nodes20 n
                            WHERE n.tenant=? AND n.id=? AND n.revoked=0''',scope).fetchone()
            check(row,'FORBIDDEN')
            if registering:
                check(set(body)=={'tenantId','nodeId','requestId','publicKey','token'})
                token=body['token'];key=body['publicKey'];req=body['requestId']
                check(type(token) is str and token.isascii() and hmac.compare_digest(row['token_hash'],digest(token)) and now()<row['expires'],'FORBIDDEN')
                check(type(req) is str and re.fullmatch('[0-9a-f]{32}',req))
                decoded(key,32)
                if row['public_key']:
                    check((req,key)==(row['request_id'],row['public_key']),'FORBIDDEN')
                else:
                    check(not db.execute('SELECT 1 FROM nodes20 WHERE public_key=?',(key,)).fetchone(),'FORBIDDEN')
                    db.execute('UPDATE nodes20 SET public_key=?,request_id=? WHERE tenant=? AND id=?',(key,req,*scope))
                return dict(ok=True,nodeId=nid)
        if path=='/node/recover':
            # Confirmation only: never consume an invitation or mutate node state.
            check(set(body)=={'tenantId','nodeId','requestId'})
            check(row['public_key'] and body['requestId']==row['request_id'],'FORBIDDEN')
            verify(row['public_key'],signature,raw)
            with self.org._tx(False) as db:
                check(db.execute('''SELECT 1 FROM nodes20 n
                        WHERE n.tenant=? AND n.id=? AND n.request_id=? AND n.public_key=?
                        AND n.revoked=0''',(*scope,row['request_id'],row['public_key'])).fetchone(),'FORBIDDEN')
            return dict(ok=True,nodeId=nid)
        check(path=='/node/report' and set(body)=={'tenantId','nodeId','report','seq'})
        seq=body['seq'];check(type(seq) is int and 0<seq<=MAX_INT)
        check(row['public_key'],'FORBIDDEN')
        validate_report(body['report'])
        verify(row['public_key'],signature,raw)
        with self.org._tx(True) as db:
            updated=db.execute('''UPDATE nodes20 SET seq=?,seen=?,report=? WHERE tenant=? AND id=?
                AND public_key=? AND revoked=0 AND seq<?''',
                (seq,now(),json.dumps(body['report'],allow_nan=False),*scope,row['public_key'],seq))
            check(updated.rowcount,'STALE_REPORT')
            reply=dict(ok=True,nodeId=nid,seq=seq)
            report=body['report']
            if 'preparation' in report:
                e=report['preparation']
                check(report['version'] in ('2.0.0-rc.4.2','2.1.0-rc.1') and type(e) is dict and set(e)=={'tenantId','requestId','publicKey','error'} and all(type(x) is str for x in e.values()))
                target=e['tenantId'];key=e['publicKey']
                job=db.execute("""SELECT p.* FROM node_prepare42 p JOIN tenants t ON t.org=p.tenant AND t.enabled=1
                    WHERE node=? AND tenant=? AND request=? AND stage IN ('pending','ready','failed')""",(nid,target,e['requestId'])).fetchone()
                check(job and target!=tenant,'STALE')
                if e['error']:
                    check(e['error']=='PREPARE_FAILED' and not key and job['stage']!='ready')
                    db.execute("UPDATE node_prepare42 SET stage='failed' WHERE request=?",(job['request'],))
                else:
                    check(job['stage']!='failed' and target in report.get('preparedTenants',[]) and re.fullmatch('[a-f0-9]{64}',key) and int(key,16)>0)
                    check(not job['public_key'] or job['public_key']==key,'NODE_KEY_DRIFT')
                    check(not db.execute('SELECT 1 FROM node_prepare42 WHERE public_key=? AND request<>?',(key,job['request'])).fetchone(),'NODE_KEY_DRIFT')
                    db.execute("UPDATE node_prepare42 SET stage='ready',public_key=? WHERE request=?",(key,job['request']))
                    db.execute('INSERT OR IGNORE INTO node_access42 VALUES(?,?,?)',(nid,target,now()))
            if report['version'] in ('2.0.0-rc.4.2','2.1.0-rc.1'):
                pending=db.execute("""SELECT p.tenant,p.request FROM node_prepare42 p JOIN tenants t ON t.org=p.tenant AND t.enabled=1
                    WHERE node=? AND stage='pending' ORDER BY p.rowid LIMIT 1""",(nid,)).fetchone()
                if pending:reply['prepare']=dict(tenantId=pending['tenant'],requestId=pending['request'])
        return reply
