"""Durable, tenant-scoped node lifecycle. Archive retains the fenced source volume."""
import json,os,re,secrets,sqlite3
from provider16 import crypto
from provision16 import post


class Governance:
    def __init__(self,placement,provider):
        self.p,self.provider,self.fleet=placement,provider,placement.fleet
        with self.fleet.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS lifecycle24(
                employee TEXT PRIMARY KEY,tenant TEXT NOT NULL,operation TEXT NOT NULL,nonce TEXT NOT NULL,
                revision INTEGER NOT NULL,packet TEXT,fingerprint TEXT UNIQUE,delivery TEXT,task TEXT,error TEXT)''')
            db.execute('''CREATE TABLE IF NOT EXISTS used_keys24(fingerprint TEXT PRIMARY KEY)''')
            db.execute('''CREATE TRIGGER IF NOT EXISTS key_reservations24 BEFORE INSERT ON employee_grants16
                WHEN EXISTS(SELECT 1 FROM lifecycle24 WHERE fingerprint=NEW.fingerprint)
                  OR EXISTS(SELECT 1 FROM used_keys24 WHERE fingerprint=NEW.fingerprint)
                BEGIN SELECT RAISE(ABORT,'KEY_IN_USE'); END''')
            if 'keyrev' not in {r['name'] for r in db.execute('PRAGMA table_info(placements20)')}:
                db.execute('ALTER TABLE placements20 ADD COLUMN keyrev INTEGER NOT NULL DEFAULT 0')

            if 'kbrev' not in {r['name'] for r in db.execute('PRAGMA table_info(placements20)')}:
                db.execute('ALTER TABLE placements20 ADD COLUMN kbrev INTEGER NOT NULL DEFAULT 0')
                db.execute('ALTER TABLE placements20 ADD COLUMN kbpolicy TEXT')

    def knowledge(self,t,b,org):
        if set(b)!={'id','revision','user','libraries'} or type(b['revision']) is not int:raise ValueError('INVALID_REQUEST')
        e=b['id'];libs=b['libraries'];user=b['user']
        if type(libs) is not list or len(libs)>32 or (not libs and user!=''):raise ValueError('INVALID_REQUEST')
        if libs and (not all(type(s) is str and re.fullmatch('[A-Za-z0-9_.-]{1,128}',s) for s in [org,user,*libs]) or len(set(libs))!=len(libs)):raise ValueError('INVALID_KB_SCOPE')
        policy=dict(tenant=t,employee=e,org=org,user=user,libraries=sorted(str(s) for s in libs)) if libs else None
        payload=json.dumps(policy,sort_keys=True)
        with self.fleet.transaction() as db:
            row=db.execute("""SELECT p.*,s.profile,s.modelGrant,s.status FROM placements20 p JOIN slots s
                ON s.id=p.employee AND s.tenant=p.tenant WHERE p.tenant=? AND p.employee=?""",(t,e)).fetchone()
            if not row or not json.loads(row['profile']).get('weyEndpoint'):raise ValueError('MODEL_DENIED')
            if row['stage']!='paused' or row['modelGrant']!='revoked' or row['status']!='paused':raise ValueError('REVOKE_FIRST')
            if row['kbrev']!=b['revision']:raise ValueError('STALE')
            prior=db.execute('SELECT operation,delivery FROM lifecycle24 WHERE tenant=? AND employee=?',(t,e)).fetchone()
            if prior:
                if tuple(prior)!=('kbPolicy',payload):raise ValueError('NODE_BUSY')
                return dict(id=e,status='pending')
            db.execute("INSERT INTO lifecycle24(employee,tenant,operation,nonce,revision,delivery) VALUES(?,?,'kbPolicy',?,?,?)",(e,t,secrets.token_hex(16),b['revision'],payload))
        self.reconcile()
        return dict(id=e,status='pending')

    @staticmethod
    def _retryable(j,p,ack):
        return (j['operation']=='kbPolicy' and ack['status']=='failed' and
                ack['errorCode'] in ('WORKER_FAILED','TASK_TIMEOUT','ENGINE_FAILED','ADDRESS_INVALID') and
                (ack['taskId'],ack['employeeId'],ack['nodeId'],ack['assignmentId'],ack['containerId'])==
                (j['task'],j['employee'],p['node'],p['assignment'],p['container']))

    def retry_knowledge(self,t,b,org):
        if set(b)!={'id','revision','taskId'} or type(b['revision']) is not int or not isinstance(b['taskId'],str):
            raise ValueError('INVALID_REQUEST')
        e=b['id']
        with self.fleet.transaction() as db:
            j=db.execute('SELECT * FROM lifecycle24 WHERE tenant=? AND employee=?',(t,e)).fetchone()
            if not j or j['operation']!='kbPolicy' or j['error']!='KB_DELIVERY_FAILED' or j['task']!=b['taskId'] or j['revision']!=b['revision']:
                raise ValueError('STALE')
            p=db.execute("""SELECT p.* FROM placements20 p JOIN slots s ON p.employee=s.id AND p.tenant=s.tenant
                WHERE p.tenant=? AND p.employee=? AND p.stage='paused' AND s.status='paused' AND s.modelGrant='revoked'""",(t,e)).fetchone()
            if not p or p['kbrev']!=j['revision'] or not self._retryable(j,p,self.p.tasks.get(t,j['task'])):
                raise ValueError('STATE_MISMATCH')
            policy=json.loads(j['delivery'])
            if policy and (policy['tenant'],policy['employee'],policy['org'])!=(t,e,org):raise ValueError('FORBIDDEN')
            # Preserve the sealed task's policy and revision; a new delivery ID bypasses only the failed queue entry.
            db.execute('UPDATE lifecycle24 SET nonce=?,task=NULL,error=NULL WHERE nonce=?',(secrets.token_hex(16),j['nonce']))
        self.reconcile()
        return dict(id=e,status='pending')

    def busy(self,t,e):
        with self.fleet.transaction() as db:
            return bool(db.execute('SELECT 1 FROM lifecycle24 WHERE tenant=? AND employee=?',(t,e)).fetchone())

    def public(self,t,e):
        with self.fleet.transaction() as db:
            row=db.execute('''SELECT p.kbrev AS kbRevision,p.kbpolicy,p.keyrev AS keyRevision,l.operation AS lifecycleOp,l.error AS lifecycleError,
                CASE WHEN l.operation='kbPolicy' AND l.error='KB_DELIVERY_FAILED' THEN l.task END AS kbRetryTask
                FROM placements20 p LEFT JOIN lifecycle24 l ON p.tenant=l.tenant AND p.employee=l.employee
                WHERE p.tenant=? AND p.employee=?''',(t,e)).fetchone()
            if not row:return {}
            data=dict(row);policy=json.loads(data.pop('kbpolicy') or 'null') or {}
            return dict(data,kbLibraries=policy.get('libraries',[]),kbUser=policy.get('user',''))

    def begin(self,t,op,b):
        rotate=op=='replaceKey'
        if op not in ('replaceKey','archiveEmployee') or set(b)!=({'id','revision','apiKey'} if rotate else {'id'}):raise ValueError('INVALID_REQUEST')
        e=b['id'];slot=self.fleet.get(t,e);profile=slot['profile']
        if not profile.get('nodeId') or slot['modelGrant']!='revoked' or slot['status']!='paused':raise ValueError('REVOKE_FIRST')
        packet=fp=delivery=None
        if rotate:
            if not profile.get('weyEndpoint') or type(b['revision']) is not int:raise ValueError('INVALID_REQUEST')
            if type(b['apiKey']) is not str or not re.fullmatch('[!-~]{8,4096}',b['apiKey']):raise ValueError('INVALID_API_KEY')
            packet,fp=crypto('employee',scope=[t,e,'gpt-6.2-sol',profile['weyEndpoint']],apiKey=b['apiKey'])
            delivery=json.dumps(self.provider.node_grant(t,e,profile,json.loads(packet)))
        try:
            with self.fleet.transaction() as db:
                p=db.execute('SELECT * FROM placements20 WHERE tenant=? AND employee=?',(t,e)).fetchone()
                if not p or p['node']!=profile['nodeId'] or profile['imageId']!=self.p.image or p['stage']!='paused':raise ValueError('NODE_BUSY')
                if rotate and p['keyrev']!=b['revision']:raise ValueError('STALE')
                job=db.execute('SELECT * FROM lifecycle24 WHERE tenant=? AND employee=?',(t,e)).fetchone()
                if job:
                    if job['operation']!=op or job['fingerprint']!=fp:raise ValueError('NODE_BUSY')
                    return dict(id=e,status='pending')
                if rotate:
                    prev=db.execute('SELECT employee FROM employee_grants16 WHERE fingerprint=?',(fp,)).fetchone()
                    if prev:raise ValueError('KEY_UNCHANGED' if prev['employee']==e else 'KEY_IN_USE')
                    if db.execute('SELECT 1 FROM used_keys24 WHERE fingerprint=?',(fp,)).fetchone():raise ValueError('KEY_IN_USE')
                db.execute('INSERT INTO lifecycle24(employee,tenant,operation,nonce,revision,packet,fingerprint,delivery) VALUES(?,?,?,?,?,?,?,?)',
                           (e,t,op,secrets.token_hex(16),p['keyrev'],packet,fp,delivery))
        except sqlite3.IntegrityError:raise ValueError('KEY_IN_USE') from None
        self.reconcile()
        return dict(id=e,status='pending')

    def reconcile(self):
        with self.fleet.transaction() as db:
            jobs=db.execute('SELECT * FROM lifecycle24').fetchall()
        for job in jobs:
            try:self._step(job)
            except (OSError,ValueError,KeyError):
                with self.fleet.transaction() as db:
                    db.execute("UPDATE lifecycle24 SET error='DELIVERY_PENDING' WHERE nonce=?",(job['nonce'],))

    def _step(self,j):
        t,e,nonce=j['tenant'],j['employee'],j['nonce'];p=self.p.state(t,e)
        knowledge=j['operation']=='kbPolicy'
        rotate=j['operation']=='replaceKey';rev=j['revision']
        if not j['task']:
            if knowledge:
                boot=dict(tenant=t,employee=e,revision=rev,policy=json.loads(j['delivery']))
                op,request='kbPolicy','knowledge:'+nonce
            elif rotate:
                boot=dict(tenant=t,employee=e,revision=rev,sealedGrant=json.loads(j['delivery']))
                op,request='replaceKey','key:'+nonce
            else:
                boot=dict(containerId=p['container'],migrationId=nonce)
                op,request='freeze','migration-freeze:'+nonce
            task=self.p.tasks.enqueue(t,p['node'],e,p['assignment'],self.p.image,op,boot,request)
            with self.fleet.transaction() as db:
                db.execute('UPDATE lifecycle24 SET task=?,error=NULL WHERE nonce=?',(task['taskId'],nonce))
            return
        ack=self.p.tasks.get(t,j['task'])
        if ack['status']=='pending':return
        if (ack['taskId'],ack['nodeId'],ack['employeeId'],ack['assignmentId'],ack['containerId'],ack['status'],ack['errorCode'])!=(j['task'],p['node'],e,p['assignment'],p['container'],'paused' if rotate or knowledge else 'stopped',''):
            reason='KB_DELIVERY_FAILED' if self._retryable(j,p,ack) else 'RECEIPT_FAILED'
            with self.fleet.transaction() as db:db.execute('UPDATE lifecycle24 SET error=? WHERE nonce=?',(reason,nonce))
            return
        if knowledge:
            with self.fleet.transaction() as db:
                if db.execute("""UPDATE placements20 SET kbrev=kbrev+1,kbpolicy=? WHERE tenant=? AND employee=? AND kbrev=? AND container=? AND stage='paused'
                    AND EXISTS(SELECT 1 FROM slots WHERE tenant=? AND id=? AND modelGrant='revoked' AND status='paused')""",
                    (j['delivery'],t,e,rev,p['container'],t,e)).rowcount!=1:raise ValueError('STALE')
                db.execute('DELETE FROM lifecycle24 WHERE nonce=?',(nonce,))
            return
        if not rotate:
            result=post(os.environ['DE_IM_URL'],'retire',dict(tenant=t,employee=e))
            if result.get('ok') is not True:raise ValueError('IM_PENDING')
        with self.fleet.transaction() as db:
            if not db.execute("SELECT 1 FROM slots WHERE tenant=? AND id=? AND status='paused' AND modelGrant='revoked'",(t,e)).fetchone():raise ValueError('STALE')
            db.execute('INSERT OR IGNORE INTO used_keys24 SELECT fingerprint FROM employee_grants16 WHERE tenant=? AND employee=?',(t,e))
            if rotate:
                if db.execute('UPDATE employee_grants16 SET packet=?,fingerprint=? WHERE tenant=? AND employee=?',(j['packet'],j['fingerprint'],t,e)).rowcount!=1:raise ValueError('KEY_UNAVAILABLE')
            else:
                db.execute('DELETE FROM employee_grants16 WHERE tenant=? AND employee=?',(t,e))
                db.execute("UPDATE slots SET status='retired' WHERE tenant=? AND id=?",(t,e))
            if db.execute('UPDATE placements20 SET keyrev=?,stage=?,operation=?,task=? WHERE tenant=? AND employee=? AND keyrev=? AND container=?',
                          (rev+int(rotate),'paused' if rotate else 'retired',j['operation'],j['task'],t,e,rev,p['container'])).rowcount!=1:raise ValueError('STALE')
            db.execute('DELETE FROM lifecycle24 WHERE nonce=?',(nonce,))
