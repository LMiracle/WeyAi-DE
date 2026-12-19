"""Tenant-bound, outbound-only node registration and signed inventory, protocol v1."""
import base64
import hashlib
import hmac
import ipaddress
import json
import math
import re
import secrets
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
    check(type(data) is dict and set(data)==strings|numbers|{'cpuPercent'})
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
        with org._tx(True) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS nodes20(
                tenant TEXT NOT NULL REFERENCES tenants(org),id TEXT PRIMARY KEY,name TEXT NOT NULL,
                token_hash TEXT NOT NULL,expires INTEGER NOT NULL,request_id TEXT,public_key TEXT UNIQUE,
                revoked INTEGER NOT NULL DEFAULT 0,seq INTEGER NOT NULL DEFAULT 0,seen INTEGER,report TEXT)''')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS node_label20 ON nodes20(tenant,name) WHERE revoked=0')

    def admin(self,token,op,body):
        tenant=self.org.scoped_operator(token,body)['tenant']
        with self.org._tx(op!='nodeList') as db:
            stamp=now()
            if op=='nodeInvite':
                check(set(body)=={'tenantId','name'})
                name=body['name'];check(type(name) is str and 0<len(name)<=80 and name.isprintable() and name.strip()==name)
                db.execute('UPDATE nodes20 SET revoked=1 WHERE tenant=? AND name=? AND public_key IS NULL AND expires<=?',(tenant,name,stamp))
                check(not db.execute('SELECT 1 FROM nodes20 WHERE tenant=? AND name=? AND revoked=0',(tenant,name)).fetchone(),'NODE_EXISTS')
                key=secrets.token_urlsafe(32);nid=secrets.token_hex(16);expiry=stamp+INVITE_TTL
                db.execute('INSERT INTO nodes20(tenant,id,name,token_hash,expires) VALUES(?,?,?,?,?)',(tenant,nid,name,digest(key),expiry))
                return dict(tenantId=tenant,nodeId=nid,token=key,expiresAt=expiry)
            if op=='nodeRevoke':
                check(set(body)=={'tenantId','nodeId'} and type(body['nodeId']) is str)
                check(db.execute('UPDATE nodes20 SET revoked=1 WHERE tenant=? AND id=?',(tenant,body['nodeId'])).rowcount,'NOT_FOUND')
                return dict(ok=True)
            check(op=='nodeList' and set(body)=={'tenantId'})
            rows=[]
            for r in db.execute('SELECT id,name,expires,revoked,seen,seq,report,public_key FROM nodes20 WHERE tenant=? ORDER BY rowid DESC',(tenant,)):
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
            row=db.execute('''SELECT n.* FROM nodes20 n JOIN tenants t ON t.org=n.tenant
                            WHERE n.tenant=? AND n.id=? AND n.revoked=0 AND t.enabled=1''',scope).fetchone()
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
                check(db.execute('''SELECT 1 FROM nodes20 n JOIN tenants t ON t.org=n.tenant
                        WHERE n.tenant=? AND n.id=? AND n.request_id=? AND n.public_key=?
                        AND n.revoked=0 AND t.enabled=1''',(*scope,row['request_id'],row['public_key'])).fetchone(),'FORBIDDEN')
            return dict(ok=True,nodeId=nid)
        check(path=='/node/report' and set(body)=={'tenantId','nodeId','report','seq'})
        seq=body['seq'];check(type(seq) is int and 0<seq<=MAX_INT)
        check(row['public_key'],'FORBIDDEN')
        validate_report(body['report'])
        verify(row['public_key'],signature,raw)
        with self.org._tx(True) as db:
            updated=db.execute('''UPDATE nodes20 SET seq=?,seen=?,report=? WHERE tenant=? AND id=?
                AND public_key=? AND revoked=0 AND seq<? AND EXISTS(SELECT 1 FROM tenants WHERE org=? AND enabled=1)''',
                (seq,now(),json.dumps(body['report'],allow_nan=False),*scope,row['public_key'],seq,tenant))
            check(updated.rowcount,'STALE_REPORT')
        return dict(ok=True,nodeId=nid,seq=seq)
