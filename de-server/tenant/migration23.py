"""N5 migration admission and signed quiescence barrier. No data transfer before this barrier."""
import json,re,secrets
from typing import Callable,Optional
from nodes20 import check,now


class Migrations:
    def __init__(self,placement,allocate):
        self.freeze_enabled=False
        self.copy_enabled=False
        self.rotate:Optional[Callable[[dict],dict]]=None
        self.p=placement
        self.fleet=placement.fleet
        self.allocate=allocate
        with self.fleet.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS migrations23(
                id TEXT PRIMARY KEY,tenant TEXT NOT NULL,employee TEXT NOT NULL,request TEXT NOT NULL,
                source TEXT NOT NULL,target TEXT NOT NULL,assignment TEXT NOT NULL,container TEXT NOT NULL,
                stage TEXT NOT NULL,error TEXT NOT NULL DEFAULT '',task TEXT,created INTEGER NOT NULL,
                UNIQUE(tenant,request))''')
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS migration23_active_v2 ON migrations23(tenant,employee) WHERE stage NOT IN ('complete','cancelled')")

            db.execute("DROP INDEX IF EXISTS migration23_active")
            if 'advanced' not in {x['name'] for x in db.execute('PRAGMA table_info(migrations23)')}:
                db.execute('ALTER TABLE migrations23 ADD COLUMN advanced INTEGER NOT NULL DEFAULT 0')
                db.execute('UPDATE migrations23 SET advanced=created')
            db.execute("""CREATE TRIGGER IF NOT EXISTS migration23_progress AFTER UPDATE OF stage ON migrations23
                WHEN NEW.stage<>OLD.stage BEGIN UPDATE migrations23 SET advanced=CAST(strftime('%s','now') AS INTEGER)
                WHERE id=NEW.id; END""")

    def state(self,t,e):
        with self.fleet.transaction() as db:
            row=db.execute("""SELECT id AS migrationId,source AS sourceNode,target AS targetNode,
                stage,error AS errorCode,max(created,advanced) AS advanced FROM migrations23
                WHERE tenant=? AND employee=? ORDER BY rowid DESC LIMIT 1""",(t,e)).fetchone()
        if not row:return None
        state=dict(row);stamp=state.pop('advanced');stage=state['stage']
        # A stalled operation is still live. Never authorize a second worker based on elapsed time.
        code={'isolating':'ISOLATION_TIMEOUT','restoring':'RESTORE_TIMEOUT','pausing':'PAUSE_TIMEOUT','stopping':'STOP_TIMEOUT','verified':'IM_SWITCH_TIMEOUT',
              'activating':'ACTIVATION_TIMEOUT','copying':'UPLOAD_TIMEOUT'}.get(stage)
        if code and not state['errorCode'] and now()-stamp>=180:
            if stage=='copying':
                downloading,progress=self.p.tasks.copy_progress(t,e,state['migrationId'])
                if downloading:code='DOWNLOAD_TIMEOUT'
                stamp=max(stamp,progress)
            if now()-stamp>=180:state.update(stalled=True,errorCode=code)
        return state

    def busy(self,t,e):
        state=self.state(t,e)
        return bool(state and state['stage'] not in ('complete','cancelled'))

    def reserved(self,t,node):
        with self.fleet.transaction() as db:
            return bool(db.execute("SELECT 1 FROM migrations23 WHERE tenant=? AND target=? AND stage NOT IN ('complete','cancelled')",(t,node)).fetchone())

    def begin(self,t,body):
        check(set(body)=={'id','tenantId','requestId','targetNode'} and body['tenantId']==t)
        e,request,target=body['id'],body['requestId'],body['targetNode']
        check(type(e) is str and re.fullmatch('e[a-f0-9]{20}',e))
        check(all(type(x) is str and re.fullmatch('[a-f0-9]{32}',x) for x in (request,target)))
        with self.fleet.transaction() as db:
            previous=db.execute('SELECT * FROM migrations23 WHERE tenant=? AND request=?',(t,request)).fetchone()
            if previous:
                check(previous['employee']==e and previous['target']==target,'REQUEST_CONFLICT')
                return dict(id=e,migrationId=previous['id'],stage=previous['stage'])
            check(not db.execute("SELECT 1 FROM migrations23 WHERE tenant=? AND employee=? AND stage NOT IN ('complete','cancelled')",(t,e)).fetchone(),'NODE_BUSY')
            row=db.execute('''SELECT s.status,s.modelGrant,s.profile,p.* FROM slots s JOIN placements20 p
                ON p.tenant=s.tenant AND p.employee=s.id WHERE s.tenant=? AND s.id=?''',(t,e)).fetchone()
            check(row,'NOT_FOUND');profile=json.loads(row['profile'])
            if self.rotate:check(row['computer'] and row['epoch'],'MISSING_BINDING')
            check(row['status']=='running' and row['stage']=='running' and row['modelGrant']=='granted','NODE_BUSY')
            check(row['node']==profile['nodeId'] and target!=row['node'] and re.fullmatch('[a-f0-9]{64}',row['container']),'ASSIGNMENT_MISMATCH')
            check(profile.get('modelName') in ('qwen2.5:1.5b','qwen3:4b') and not profile.get('weyEndpoint'),'NODE_MODEL_UNAVAILABLE')
            check(self.allocate(t,target)==profile['imageId']==self.p.image,'NODE_IMAGE_DRIFT')
            mid=secrets.token_hex(16)
            db.execute('''INSERT INTO migrations23(id,tenant,employee,request,source,target,assignment,container,stage,created)
                VALUES(?,?,?,?,?,?,?,?,'pausing',?)''',(mid,t,e,request,row['node'],target,row['assignment'],row['container'],now()))
        self._enqueue(mid)
        return dict(id=e,migrationId=mid,stage='pausing')

    def _enqueue(self,mid):
        # Commit durable intent first. On crash replay the exact same request ID in the task DB.
        with self.fleet.transaction() as db:
            r=db.execute("SELECT * FROM migrations23 WHERE id=? AND stage='pausing' AND task IS NULL",(mid,)).fetchone()
            if not r:return
            t,e=r['tenant'],r['employee']
            result=self.p.tasks.enqueue(t,r['source'],e,r['assignment'],self.p.image,'pause',{},'migration-pause:'+mid)
            n=db.execute('''UPDATE placements20 SET task=?,stage='pending',operation='pause',error=''
                WHERE tenant=? AND employee=? AND node=? AND assignment=? AND container=? AND stage='running' ''',
                (result['taskId'],t,e,r['source'],r['assignment'],r['container'])).rowcount
            check(n==1,'ASSIGNMENT_MISMATCH')
            db.execute('UPDATE migrations23 SET task=? WHERE id=?',(result['taskId'],mid))

    def abort(self,t,body):
        check(set(body)=={'tenantId','id','migrationId'} and body['tenantId']==t and type(body['migrationId']) is str and type(body['id']) is str)
        with self.fleet.transaction() as db:
            r=db.execute('SELECT * FROM migrations23 WHERE tenant=? AND employee=? AND id=?',(t,body['id'],body['migrationId'])).fetchone()
            check(r,'NOT_FOUND');stage=r['stage']
            if stage not in ('isolating','restoring','cancelled'):
                check(stage in ('copying','stopped'),'TOO_LATE')
                check(db.execute("""SELECT 1 FROM placements20 p JOIN slots s ON s.id=p.employee AND s.tenant=p.tenant
                    WHERE p.tenant=? AND p.employee=? AND p.node=? AND p.assignment=? AND p.container=? AND p.task=?
                    AND p.stage='paused' AND s.status='paused' AND s.modelGrant='granted'""",
                    (t,r['employee'],r['source'],r['assignment'],r['container'],r['task'])).fetchone(),'STATE_MISMATCH')
                job=self.p.tasks.restore_source(r,self.p.image)
                stage='isolating' if job is None else 'restoring'
                db.execute("UPDATE migrations23 SET stage=?,error='' WHERE id=?",(stage,r['id']))
            return dict(id=r['employee'],migrationId=r['id'],stage=stage)

    def reconcile(self):
        with self.fleet.transaction() as db:
            for r in db.execute("SELECT * FROM migrations23 WHERE stage IN ('restoring','stopped','isolating')").fetchall():
                if r['stage']=='stopped':
                    with self.p.tasks.org._tx() as queue:
                        if not queue.execute('SELECT 1 FROM nodetasks20 WHERE tenant=? AND request_id=?',(r['tenant'],'restore:'+r['id'])).fetchone():continue
                    db.execute("UPDATE migrations23 SET stage='restoring' WHERE id=?",(r['id'],))
                job=self.p.tasks.restore_source(r,self.p.image)
                if job is None:continue
                if job['op']=='isolate':
                    db.execute("UPDATE migrations23 SET stage='unknown',error='ISOLATION_FAILED' WHERE id=?",(r['id'],));continue
                if job['status']=='pending':
                    db.execute("UPDATE migrations23 SET stage='restoring' WHERE id=? AND stage='isolating'",(r['id'],));continue
                if job['status']!='running' or job['container']!=r['container']:
                    db.execute("UPDATE migrations23 SET stage='unknown',error='RESTORE_FAILED' WHERE id=?",(r['id'],));continue
                check(db.execute("UPDATE placements20 SET stage='running',operation='restore',task=? WHERE tenant=? AND employee=? AND task=? AND stage='paused'",
                    (job['id'],r['tenant'],r['employee'],r['task'])).rowcount==1,'STATE_MISMATCH')
                check(db.execute("UPDATE slots SET status='running' WHERE tenant=? AND id=? AND status='paused' AND modelGrant='granted'",(r['tenant'],r['employee'])).rowcount==1,'STATE_MISMATCH')
                db.execute("UPDATE migrations23 SET stage='cancelled',error='' WHERE id=?",(r['id'],))
        with self.fleet.transaction() as db:
            rows=db.execute("SELECT * FROM migrations23 WHERE stage='pausing'").fetchall()
        for r in rows:
            try:
                if not r['task']:
                    self._enqueue(r['id']);continue
                t,e=r['tenant'],r['employee'];receipt=self.p.tasks.get(t,r['task'])
                if receipt['status']=='pending':continue
                stage='unknown';error='STATE_MISMATCH'
                if receipt['status']=='failed':stage='failed';error=receipt['errorCode'] or 'PAUSE_FAILED'
                with self.fleet.transaction() as db:
                    row=db.execute('''SELECT s.status,p.stage,p.task FROM slots s JOIN placements20 p ON s.tenant=p.tenant AND p.employee=s.id
                        WHERE s.tenant=? AND s.id=? AND p.node=? AND p.assignment=? AND p.container=?''',
                        (t,e,r['source'],r['assignment'],r['container'])).fetchone()
                    if receipt['status']=='paused' and not receipt['errorCode'] and (receipt['nodeId'],receipt['employeeId'],receipt['assignmentId'],receipt['containerId'])==(r['source'],e,r['assignment'],r['container']):
                        if row and row['stage']=='pending':continue
                        if row and tuple(row)==('paused','paused',r['task']):stage='stopping' if self.freeze_enabled else 'paused';error=''
                    db.execute("UPDATE migrations23 SET stage=?,error=? WHERE id=? AND stage='pausing'",(stage,error,r['id']))
            except ValueError as ex:
                if str(ex) not in ('NODE_OFFLINE','STORAGE_ERROR'):raise
        with self.fleet.transaction() as db:
            pending=db.execute("SELECT * FROM migrations23 WHERE stage='stopping'").fetchall()
        for r in pending:
            try:self._freeze(r)
            except ValueError as ex:
                if str(ex) not in ('NODE_OFFLINE','STORAGE_ERROR'):raise

        if self.copy_enabled:
            with self.fleet.transaction() as db:
                for r in db.execute("SELECT * FROM migrations23 WHERE stage='copying'").fetchall():
                    try:stage=self.p.tasks.copy_stage(r,self.p.image)
                    except ValueError as error:
                        if str(error)=='STORAGE_ERROR':continue
                        stage='unknown'
                    if stage!='copying':db.execute("UPDATE migrations23 SET stage=?,error=? WHERE id=? AND stage='copying'",(stage,'' if stage in ('verified','restoring','isolating') else 'COPY_FAILED',r['id']))

        if self.rotate:
            with self.fleet.transaction() as db:
                rows=db.execute("SELECT * FROM migrations23 WHERE stage IN ('verified','activating')").fetchall()
            for r in rows:
                try:self._activate(r)
                except (OSError,ValueError) as exc:
                    if isinstance(exc,ValueError) and str(exc) in ('STATE_MISMATCH','TAKEOVER_FAILED'):
                        with self.fleet.transaction() as db:
                            db.execute("UPDATE migrations23 SET stage='unknown',error='TAKEOVER_FAILED' WHERE id=?",(r['id'],))

    def _activate(self,r):
        t,e,dst=r['tenant'],r['employee'],r['target']
        slot=self.fleet.get(t,e);p=self.p.state(t,e)
        check(slot['status']=='paused' and slot['modelGrant']=='granted' and p['stage']=='paused' and
              p['node']==r['source'] and p['container']==r['container'] and p['assignment']==r['assignment'],'STATE_MISMATCH')
        # Docker labels identify the imported volume. IM issues a separate, rotating execution epoch.
        request=dict(tenant=t,employee=e,owner=slot['owner'],computer=p['computer'],assignment=p['epoch'],targetNode=dst,requestId=r['id'])
        if self.rotate is None:raise ValueError('STATE_MISMATCH')
        epoch=self.p.tasks.issued_epoch(r,self.p.image)
        packet=None
        if not epoch:
            grant=self.rotate(request)
            epoch=grant.get('assignment')
            check(isinstance(epoch,str) and epoch and epoch!=p['epoch'] and grant.get('computer')==p['computer'] and grant.get('token') and grant.get('renewalKey'),'STATE_MISMATCH')
            packet={**request,**grant,'previousAssignment':p['epoch']}
        job=self.p.tasks.takeover(r,self.p.image,packet)
        with self.fleet.transaction() as db:
            if not job:
                db.execute("UPDATE migrations23 SET stage='activating' WHERE id=? AND stage='verified'",(r['id'],));return
            profile=dict(slot['profile'],nodeId=dst)
            check(db.execute("""UPDATE placements20 SET node=?,epoch=?,container=?,task=?,stage='running',operation='takeover'
                WHERE tenant=? AND employee=? AND node=? AND task=? AND stage='paused'""",
                (dst,epoch,job['container'],job['id'],t,e,r['source'],r['task'])).rowcount==1,'STATE_MISMATCH')
            check(db.execute("UPDATE slots SET profile=?,url=?,status='running' WHERE tenant=? AND id=? AND status='paused' AND modelGrant='granted'",
                (json.dumps(profile),'node:'+dst+':'+profile['requestId'],t,e)).rowcount==1,'STATE_MISMATCH')
            db.execute("UPDATE migrations23 SET stage='complete',error='' WHERE id=?",(r['id'],))

    def _freeze(self,r):
        # The intent survives a crash before or after enqueue. Never promote old pause-only jobs.
        t,e,mid=r['tenant'],r['employee'],r['id']
        with self.fleet.transaction() as db:
            current=db.execute("""SELECT 1 FROM placements20 p JOIN slots s ON s.id=p.employee AND s.tenant=p.tenant
                WHERE p.tenant=? AND p.employee=? AND p.node=? AND p.assignment=? AND p.container=? AND p.task=?
                AND s.status='paused' AND p.stage='paused'""",(t,e,r['source'],r['assignment'],r['container'],r['task'])).fetchone()
            stage,error='unknown','STATE_MISMATCH'
            if current:
                job=self.p.tasks.enqueue(t,r['source'],e,r['assignment'],self.p.image,'freeze',
                    dict(containerId=r['container'],migrationId=mid),'migration-freeze:'+mid)
                ack=self.p.tasks.get(t,job['taskId'])
                if ack['status']=='pending':return
                if ack['status']=='stopped' and not ack['errorCode'] and (ack['nodeId'],ack['employeeId'],ack['assignmentId'],ack['containerId'])==(r['source'],e,r['assignment'],r['container']):
                    stage,error=('copying' if self.copy_enabled else 'stopped'),''
                elif ack['status']=='failed':error=ack['errorCode'] or 'FREEZE_FAILED'
            db.execute("UPDATE migrations23 SET stage=?,error=? WHERE id=? AND stage='stopping'",(stage,error,mid))
