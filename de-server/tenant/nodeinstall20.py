"""Persist installation intent, not credentials. A signed report, not an SSH exit code, establishes readiness."""
import json,os,re,secrets,subprocess,sys,tempfile,threading
from pathlib import Path
from nodes20 import check,now,digest,INVITE_TTL,OFFLINE_AFTER
from preflight20 import probe

ALIAS=re.compile('[A-Za-z0-9_-]{1,80}')
ERRORS={'SSH_HOST_KEY_MISMATCH','SSH_POLICY_INVALID','SSH_CONNECT_FAILED','SSH_AUTH_FAILED','SSH_TARGET_UNKNOWN','SSH_PROBE_FAILED','NODE_BUSY','HOST_NOT_READY','SSH_UPLOAD_UNCONFIRMED','NODE_EXISTS','BUNDLE_FAILED','INVITE_EXPIRED','HOST_ALREADY_INSTALLED'}


def transfer(tenant,target,invite,guard):
    folder=Path(os.environ['DE_NODE_TARGETS'])/tenant
    spec=folder/(target+'.json');key=folder/(target+'.key')
    check(folder.is_absolute() and not folder.is_symlink() and not spec.is_symlink() and spec.is_file() and spec.stat().st_size<=2048,'SSH_TARGET_UNKNOWN')
    policy=spec.read_bytes()
    with tempfile.TemporaryDirectory(prefix='node-stage-') as tmp:
        work=Path(tmp);bundle=work/'bundle';enroll=work/'invite'
        enroll.touch(mode=0o600);enroll.write_text(json.dumps(invite),encoding='utf8')
        result=subprocess.run([sys.executable,'-IB','/opt/de-node/linux/bundle.py','--server',os.environ['DE_NODE_PUBLIC_ORIGIN'],
            '--agent','/opt/de-node/de-node','--ca',os.environ['DE_NODE_INSTALL_CA'],'--enroll',enroll,'--out',bundle],
            capture_output=True,timeout=30)
        manifest=result.stdout.strip().decode('ascii')
        check(not result.returncode and re.fullmatch('[0-9a-f]{64}',manifest),'BUNDLE_FAILED')
        for phase,command,args,expected in [('uploading','stage-native',[bundle,manifest],'verified'),('installing','install',[manifest],'installed')]:
            check(spec.read_bytes()==policy,'SSH_POLICY_INVALID')
            guard(phase)
            proc=subprocess.run(['/usr/local/bin/de-bootstrap',key,command,*args],input=policy,capture_output=True,timeout=145)
            if proc.returncode:
                code=proc.stderr.strip().decode('ascii',errors='ignore')
                raise ValueError(code if code in ERRORS else 'SSH_UPLOAD_UNCONFIRMED')
            check(json.loads(proc.stdout)==dict(stage=expected,manifest=manifest),'SSH_UPLOAD_UNCONFIRMED')
            if command=='stage':guard('staged')


class Installations:
    def __init__(self,org):
        self.org=org;self.lock=threading.Lock()
        with org._tx(True) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS installs20(
                id TEXT PRIMARY KEY,tenant TEXT NOT NULL REFERENCES tenants(org),target TEXT NOT NULL,
                name TEXT NOT NULL,request TEXT NOT NULL,nodeId TEXT,stage TEXT NOT NULL,error TEXT NOT NULL DEFAULT '',
                updatedAt INTEGER NOT NULL,attempt INTEGER NOT NULL DEFAULT 1,UNIQUE(tenant,request))''')
            # One scheduler per DE-Server. Never automatically repeat a possibly effective install.
            db.execute("UPDATE installs20 SET stage='unknown',error='CHECK_REMOTE',updatedAt=? WHERE stage='installing'",(now(),))
            for row in db.execute("SELECT * FROM installs20 WHERE stage IN ('checking','packing','uploading','staged')").fetchall():
                self.abort(db,row,'INTERRUPTED')

    @staticmethod
    def abort(db,row,reason):
        if row['nodeId']:
            db.execute('UPDATE nodes20 SET revoked=1 WHERE tenant=? AND id=? AND public_key IS NULL',(row['tenant'],row['nodeId']))
        db.execute("UPDATE installs20 SET stage='failed',error=?,updatedAt=? WHERE id=?",(reason,now(),row['id']))

    @staticmethod
    def refresh(db,tenant):
        for row in db.execute('''SELECT j.id,j.stage,n.revoked,n.seen,n.expires FROM installs20 j JOIN nodes20 n ON n.id=j.nodeId AND n.tenant=j.tenant
                  WHERE j.tenant=? AND j.stage IN ('waiting','unknown','online')''',(tenant,)).fetchall():
            stage=row['stage'];error=''
            if row['revoked']:stage='revoked'
            elif row['seen'] and 0<=now()-row['seen']<OFFLINE_AFTER:stage='online'
            elif stage=='online' or now()>=row['expires']:stage='unknown';error='CHECK_REMOTE'
            if stage!=row['stage']:db.execute('UPDATE installs20 SET stage=?,error=?,updatedAt=? WHERE id=?',(stage,error,now(),row['id']))

    def admin(self,token,op,body):
        tenant=self.org.scoped_operator(token,body)['tenant']
        check(ALIAS.fullmatch(tenant))
        with self.org._tx(True) as db:
            self.refresh(db,tenant)
            if op=='nodeInstallList':
                check(set(body)=={'tenantId'})
                return dict(jobs=[dict(r) for r in db.execute('SELECT id,target,name,nodeId,stage,error,updatedAt,attempt FROM installs20 WHERE tenant=? ORDER BY rowid DESC',(tenant,))])
            if op=='nodeInstallRetry':
                check(set(body)=={'tenantId','id'} and type(body['id']) is str)
                row=db.execute('SELECT * FROM installs20 WHERE id=? AND tenant=?',(body['id'],tenant)).fetchone()
                check(row,'NOT_FOUND');check(row['stage']=='failed','NODE_BUSY')
                target,name,jid=row['target'],row['name'],row['id']
            else:
                check(op=='nodeInstall' and set(body)=={'tenantId','target','name','requestId'})
                target,name,request=body['target'],body['name'],body['requestId']
                check(type(request) is str and re.fullmatch('[a-f0-9]{32}',request))
                check(type(target) is str and ALIAS.fullmatch(target) and type(name) is str and name.strip()==name and name.isprintable() and 0<len(name)<=80)
                prior=db.execute('SELECT * FROM installs20 WHERE tenant=? AND request=?',(tenant,request)).fetchone()
                if prior:
                    check((prior['target'],prior['name'])==(target,name),'REQUEST_CONFLICT')
                    return dict(id=prior['id'],stage=prior['stage'])
                jid=secrets.token_hex(16)
            check(not db.execute("SELECT 1 FROM installs20 WHERE tenant=? AND (target=? OR name=?) AND stage NOT IN ('failed','revoked')",(tenant,target,name)).fetchone(),'NODE_BUSY')
            if op=='nodeInstallRetry':
                db.execute("UPDATE installs20 SET stage='queued',attempt=attempt+1,updatedAt=?,nodeId=NULL,error='' WHERE id=?",(now(),jid))
            else:
                db.execute("INSERT INTO installs20(id,tenant,target,name,request,stage,updatedAt) VALUES(?,?,?,?,?,'queued',?)",(jid,tenant,target,name,request,now()))
            return dict(id=jid,stage='queued')

    def tick(self):
        if not self.lock.acquire(blocking=False):return
        try:self._process()
        finally:self.lock.release()

    def _process(self):
        with self.org._tx(True) as db:
            row=db.execute("SELECT * FROM installs20 WHERE stage='queued' ORDER BY updatedAt,rowid LIMIT 1").fetchone()
            if not row:return
            jid,t,target=row['id'],row['tenant'],row['target']
            if not db.execute('SELECT 1 FROM tenants WHERE org=? AND enabled=1',(t,)).fetchone():
                self.abort(db,row,'TENANT_DISABLED');return
            db.execute("UPDATE installs20 SET stage='checking',updatedAt=? WHERE id=?",(now(),jid))
        def guard(stage):
            with self.org._tx(True) as db:
                node=db.execute('SELECT expires,revoked FROM nodes20 n JOIN tenants t ON n.tenant=t.org WHERE n.tenant=? AND n.id=? AND t.enabled=1',(t,nid)).fetchone()
                check(node and not node['revoked'] and now()<node['expires'],'INVITE_EXPIRED')
                db.execute('UPDATE installs20 SET stage=?,updatedAt=? WHERE id=?',(stage,now(),jid))
        try:
            r=probe(t,target)['report']
            check(not r['installed'],'HOST_ALREADY_INSTALLED')
            check(r['os']=='Linux' and r['arch']=='x86_64' and r['systemd'] and r['serviceUser'] and r['freeKiB']>=65536,'HOST_NOT_READY')
            nid=secrets.token_hex(16);token=secrets.token_urlsafe(32)
            with self.org._tx(True) as db:
                check(not db.execute('SELECT 1 FROM nodes20 WHERE tenant=? AND name=? AND revoked=0',(t,row['name'])).fetchone(),'NODE_EXISTS')
                db.execute('INSERT INTO nodes20(tenant,id,name,token_hash,expires) VALUES(?,?,?,?,?)',(t,nid,row['name'],digest(token),now()+INVITE_TTL))
                db.execute("UPDATE installs20 SET stage='packing',nodeId=?,updatedAt=? WHERE id=?",(nid,now(),jid))
            transfer(t,target,dict(tenantId=t,nodeId=nid,token=token),guard)
            with self.org._tx(True) as db:
                db.execute("UPDATE installs20 SET stage='waiting',updatedAt=? WHERE id=?",(now(),jid));self.refresh(db,t)
        except Exception as exc:
            with self.org._tx(True) as db:
                current=db.execute('SELECT * FROM installs20 WHERE id=?',(jid,)).fetchone()
                if current['stage']=='installing':
                    db.execute("UPDATE installs20 SET stage='unknown',error='CHECK_REMOTE',updatedAt=? WHERE id=?",(now(),jid))
                elif db.execute('SELECT 1 FROM nodes20 WHERE tenant=? AND id=? AND revoked=1',(t,current['nodeId'])).fetchone():
                    db.execute("UPDATE installs20 SET stage='revoked',updatedAt=? WHERE id=?",(now(),jid))
                else:self.abort(db,current,str(exc) if str(exc) in ERRORS else 'INSTALL_PRECHECK_FAILED')
