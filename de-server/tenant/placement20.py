"""Project signed node receipts onto administrative employee state. No credentials in Fleet."""
import re
import secrets


class Placement:
    def __init__(self,fleet,tasks,image):
        self.fleet,self.tasks,self.image=fleet,tasks,image
        if not re.fullmatch('sha256:[0-9a-f]{64}',image):raise ValueError('NODE_IMAGE')
        with fleet.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS placements20(
                tenant TEXT NOT NULL,employee TEXT PRIMARY KEY,node TEXT NOT NULL,
                assignment TEXT NOT NULL,task TEXT UNIQUE NOT NULL,operation TEXT NOT NULL,
                stage TEXT NOT NULL,container TEXT NOT NULL DEFAULT '',error TEXT NOT NULL DEFAULT '')''')

            for col in ('computer','epoch'):
                if col not in {r['name'] for r in db.execute('PRAGMA table_info(placements20)')}:
                    db.execute(f"ALTER TABLE placements20 ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")

    def state(self,tenant,employee):
        with self.fleet.transaction() as db:
            r=db.execute('SELECT * FROM placements20 WHERE tenant=? AND employee=?',(tenant,employee)).fetchone()
            return dict(r) if r else None

    def submit(self,slot,op,boot,*,request_id=None,preserve=False):
        tenant,employee=slot['tenant'],slot['id'];profile=slot['profile'];node=profile['nodeId']
        if op=='activate' and profile['imageId']!=self.image:raise ValueError('NODE_IMAGE_DRIFT')
        with self.fleet.transaction() as db:
            previous=db.execute('SELECT * FROM placements20 WHERE tenant=? AND employee=?',(tenant,employee)).fetchone()
            if previous and previous['stage']=='pending':
                if previous['operation']!=op:raise ValueError('NODE_BUSY')
                return dict(id=employee,status='pending',taskId=previous['task'])
            if op=='activate':
                assignment=boot['assignment']
                if previous and previous['assignment']!=assignment:raise ValueError('ASSIGNMENT_MISMATCH')
            elif op in ('pause','resume') and previous:
                assignment=previous['assignment']
            else:raise ValueError('NO_ASSIGNMENT')
            if not previous:request=profile['requestId']
            else:request=request_id or secrets.token_hex(16)
            # enqueue is idempotent. Only the task store holds a sealed copy of the boot packet.
            wire='resumeUpgrade' if op=='resume' and previous and (preserve or previous['operation'] in ('upgradeApply','restoreSwitch')) else op
            job=self.tasks.enqueue(tenant,node,employee,assignment,profile['imageId'],wire,boot,request)
            db.execute('''INSERT INTO placements20(tenant,employee,node,assignment,task,operation,stage)
              VALUES(?,?,?,?,?,?,'pending') ON CONFLICT(employee) DO UPDATE SET task=excluded.task,
              operation=excluded.operation,stage='pending',error='' ''',
              (tenant,employee,node,assignment,job['taskId'],op))
            if op=='activate':
                db.execute('UPDATE placements20 SET computer=?,epoch=? WHERE tenant=? AND employee=?',
                    (boot.get('computer',''),assignment,tenant,employee))
            return dict(id=employee,status='pending',taskId=job['taskId'])

    def revoke(self,slot):
        t,e=slot['tenant'],slot['id']
        with self.fleet.transaction() as db:
            row=db.execute('SELECT * FROM placements20 WHERE tenant=? AND employee=?',(t,e)).fetchone()
            current=db.execute('SELECT status,modelGrant FROM slots WHERE tenant=? AND id=?',(t,e)).fetchone()
            if not row or not current or row['node']!=slot['profile']['nodeId']:raise ValueError('NO_ASSIGNMENT')
            if current['modelGrant']=='revoked':return dict(id=e,status='paused',modelGrant='revoked')
            if current['status'] not in ('running','paused'):raise ValueError('STALE')
            if row['stage']=='pending' and row['operation']!='pause':raise ValueError('NODE_BUSY')
            if current['modelGrant']=='granted':
                db.execute("UPDATE slots SET modelGrant='pending' WHERE tenant=? AND id=?",(t,e))
            if row['stage']=='pending':return dict(id=e,status='pending',modelGrant='pending',taskId=row['task'])
        # Keep revocation pending even when the node is offline. Replay the same request after a crash.
        job=self.tasks.enqueue(t,row['node'],e,row['assignment'],slot['profile']['imageId'],'pause',{},'revoke:'+row['task'])
        with self.fleet.transaction() as db:
            if not db.execute("UPDATE placements20 SET operation='pause',task=?,stage='pending',error='' WHERE tenant=? AND employee=? AND task=?",
                              (job['taskId'],t,e,row['task'])).rowcount:raise ValueError('STALE')
        return dict(id=e,status='pending',modelGrant='pending',taskId=job['taskId'])

    def reconcile(self):
        with self.fleet.transaction() as db:
            rows=db.execute("SELECT * FROM placements20 WHERE stage='pending'").fetchall()
        for r in rows:
            task=self.tasks.get(r['tenant'],r['task'])
            status=task['status']
            if status not in ('running','paused','failed','idle'):continue
            if (task['assignmentId'],task['employeeId'],task['nodeId'],task['taskId'])!=(r['assignment'],r['employee'],r['node'],r['task']):
                raise ValueError('ASSIGNMENT_MISMATCH')
            expected='paused' if r['operation']=='pause' else 'running'
            if status!='failed' and (task['errorCode'] or status!=expected or not re.fullmatch('[0-9a-f]{64}',task['containerId']) or
                    (r['container'] and task['containerId']!=r['container'])):raise ValueError('STATE_MISMATCH')
            with self.fleet.transaction() as db:
                changed=db.execute("UPDATE placements20 SET stage=?,container=?,error=? WHERE task=? AND stage='pending'",
                    (status,task['containerId'] or r['container'],task['errorCode'],r['task']))
                if not changed.rowcount or status=='failed':continue
                if r['operation']=='pause' and db.execute('''UPDATE slots SET status='paused',modelGrant='revoked'
                    WHERE tenant=? AND id=? AND status IN ('running','paused') AND modelGrant='pending' ''',
                    (r['tenant'],r['employee'])).rowcount:continue
                prior={'activate':'pending','pause':'running','resume':'paused'}[r['operation']]
                count=db.execute('''UPDATE slots SET status=? WHERE tenant=? AND id=? AND status=?
                    AND (modelGrant='granted' OR ?='paused')''',(status,r['tenant'],r['employee'],prior,status)).rowcount
                if not count:raise ValueError('STATE_MISMATCH')
