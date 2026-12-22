"""Operator-approved, read-only node image checks. No placement or grant changes."""
import json,re
from nodes20 import check,now
from typing import Callable,Optional


class UpgradeChecks:
    def __init__(self,placement,raw):
        self.p=placement
        catalog=json.loads(raw)
        check(isinstance(catalog,dict) and len(catalog)<=32,'VERSION_CONFIG')
        for name,digest in catalog.items():
            check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,47}',name) and isinstance(digest,str) and re.fullmatch('sha256:[0-9a-f]{64}',digest),'VERSION_CONFIG')
        self.catalog=catalog
        with self.p.fleet.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS upgrade_checks20(tenant TEXT,employee TEXT,node TEXT,assignment TEXT,
                container TEXT,source TEXT,target TEXT,version TEXT,task TEXT UNIQUE,PRIMARY KEY(tenant,employee))''')

            db.execute("""CREATE TABLE IF NOT EXISTS snapshots20(tenant TEXT,employee TEXT,probe TEXT UNIQUE,task TEXT UNIQUE,
                source TEXT,target TEXT,placement TEXT,PRIMARY KEY(tenant,employee))""")

            db.execute("""CREATE TABLE IF NOT EXISTS upgrades20(tenant TEXT,employee TEXT,snapshot TEXT PRIMARY KEY,
                target TEXT,source TEXT,original TEXT,placement TEXT,task TEXT,stage TEXT,error TEXT)""")

            db.execute("""CREATE TABLE IF NOT EXISTS rollouts51(
                tenant TEXT,employee TEXT,request TEXT,version TEXT,source TEXT,target TEXT,initial TEXT,
                node TEXT,assignment TEXT,original TEXT,stage TEXT,probe TEXT,snapshot TEXT,error TEXT,
                updated INTEGER,PRIMARY KEY(tenant,request))""")
            db.execute("""CREATE TABLE IF NOT EXISTS restore_guard53(
                tenant TEXT,request TEXT,source_task TEXT NOT NULL,PRIMARY KEY(tenant,request))""")
            db.execute("""CREATE TABLE IF NOT EXISTS switches53(tenant TEXT,employee TEXT,guard TEXT PRIMARY KEY,
                original TEXT,merged TEXT,assignment TEXT,node TEXT,stage TEXT)""")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_active51 ON rollouts51(tenant,employee) WHERE stage NOT IN ('done','failed','rolledBack')")

    authorized: Optional[Callable[[str,dict],bool]]=None

    def latest(self,t,e):
        with self.p.fleet.transaction() as db:
            r=db.execute('''SELECT r.request,r.version,r.initial,r.stage,r.error,r.updated,g.source_task AS restoreSource,
                CASE WHEN g.source_task IS NOT NULL AND r.stage='done' THEN r.snapshot END AS protection
                FROM rollouts51 r LEFT JOIN restore_guard53 g USING(tenant,request)
                WHERE r.tenant=? AND r.employee=? ORDER BY r.rowid DESC LIMIT 1''',(t,e)).fetchone()
            return dict(r) if r else None

    def active(self,t,e):
        row=self.latest(t,e)
        return bool(row and row['stage'] not in ('done','failed','rolledBack'))

    def node_busy(self,db,node):
        # The fleet transaction is BEGIN IMMEDIATE: check and admission share one lock.
        if db.execute("SELECT 1 FROM switches53 WHERE node=? AND stage IN ('pending','unknown')",(node,)).fetchone():return True
        if self.p.tasks.upgrade_pending(node):return True
        if db.execute("""SELECT 1 FROM upgrades20 u JOIN placements20 p
            ON u.tenant=p.tenant AND u.employee=p.employee
            WHERE p.node=? AND u.stage IN ('pending','unknown') LIMIT 1""",(node,)).fetchone():return True
        return db.execute("""SELECT 1 FROM rollouts51 WHERE node=?
            AND stage NOT IN ('done','failed','rolledBack') LIMIT 1""",(node,)).fetchone() is not None

    def backup(self,t,b):
        check(set(b)=={'tenantId','id','requestId'})
        return self._start(t,dict(b,version=''),True)

    def start(self,t,b):
        check(bool(b.get('version')),'VERSION_CONFLICT')
        return self._start(t,b,False)

    def protect(self,t,b):
        check(set(b)=={'tenantId','id','requestId','snapshot'} and type(b['snapshot']) is str and re.fullmatch('[a-f0-9]{32}',b['snapshot']))
        return self._start(t,dict(tenantId=b['tenantId'],id=b['id'],requestId=b['requestId'],version=''),True,b['snapshot'])

    def _start(self,t,b,manual,source=None):
        check(set(b)=={'tenantId','id','version','requestId'} and b['tenantId']==t and all(type(v) is str for v in b.values()))
        e,v,key=b['id'],b['version'],b['requestId'];check(re.fullmatch('[a-f0-9]{32}',key))
        with self.p.fleet.transaction() as db:
            old=db.execute('SELECT employee,version,source_task FROM rollouts51 LEFT JOIN restore_guard53 USING(tenant,request) WHERE tenant=? AND request=?',(t,key)).fetchone()
        if old:
            check(tuple(old)==(e,v,source),'REQUEST_CONFLICT');return dict(requestId=key)
        check(not self.busy(t,e),'NODE_BUSY')
        slot=self.p.fleet.get(t,e);place=self.p.state(t,e)
        check(place and slot['status']==place['stage'] and slot['status'] in ('running','paused'),'NODE_BUSY')
        check(self.authorized and self.authorized(t,slot) and slot['modelGrant']=='granted','FORBIDDEN')
        image=slot['profile']['imageId']
        if manual:
            check(self.p.tasks.backup_capable(t,place['node']),'NODE_UPGRADE_REQUIRED')
            if source:self.p.tasks.restore_source(t,e,place['node'],place['assignment'],image,source)
            target=image
        else:
            check(v in self.catalog and self.catalog[v]!=image,'VERSION_CONFLICT')
            target=self.catalog[v]
        with self.p.fleet.transaction() as db:
            check(not self.node_busy(db,place['node']),'NODE_BUSY')
            if source:db.execute('INSERT INTO restore_guard53 VALUES(?,?,?)',(t,key,source))
            db.execute("INSERT INTO rollouts51 VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,'',?)",
                       (t,e,key,v,image,target,slot['status'],place['node'],place['assignment'],place['container'],'preflight' if source else 'pausing' if manual else 'checking',now()))
        self.advance();return dict(requestId=key)

    def advance(self):
        with self.p.fleet.transaction() as db:
            jobs=db.execute("SELECT * FROM rollouts51 WHERE stage NOT IN ('done','failed','rolledBack')").fetchall()
        for j in jobs:
            try:self.step(j)
            except ValueError as exc:
                # Transport uncertainty never releases a paused instance for a second switch.
                if str(exc) in ('NODE_OFFLINE','NODE_BUSY','SYNC_PENDING'):continue
                self.mark(j,'failed' if j['stage'] in ('checking','preflight') else 'blocked',str(exc))

    def mark(self,j,stage,error='',probe=None,snapshot=None):
        with self.p.fleet.transaction() as db:
            db.execute('UPDATE rollouts51 SET stage=?,error=?,probe=coalesce(?,probe),snapshot=coalesce(?,snapshot),updated=? WHERE tenant=? AND request=? AND stage=?',
                       (stage,error,probe,snapshot,now(),j['tenant'],j['request'],j['stage']))

    def verify_source(self,t,b):
        check(set(b)=={'id','tenantId','requestId'} and b['tenantId']==t and all(type(v) is str for v in b.values()))
        e=b['id'];p=self.p.state(t,e);slot=self.p.fleet.get(t,e)
        with self.p.fleet.transaction() as db:
            j=db.execute("SELECT * FROM rollouts51 WHERE tenant=? AND employee=? AND request=? AND stage='blocked'",(t,e,b['requestId'])).fetchone()
            if j and j['error']=='PAUSE_UNCONFIRMED':
                check(p and p['stage']=='failed' and p['operation']=='pause' and p['container']==j['original'] and p['assignment']==j['assignment'] and p['node']==j['node'],'STALE')
                import secrets
                ack=self.p.tasks.enqueue(t,p['node'],e,p['assignment'],j['source'],'state',{},'verify-pause:'+secrets.token_hex(16))
                db.execute("UPDATE rollouts51 SET stage='checkingPause',probe=?,updated=? WHERE tenant=? AND request=?",(ack['taskId'],now(),t,b['requestId']))
                return dict(stage='checkingPause')
            check(j and j['error'] in ('RESTORE_FAILED','SOURCE_DRIFT','NOT_PAUSED','SNAPSHOT_FAILED','SOURCE_UNCONFIRMED'),'STALE')
            check(p and p['stage']==slot['status']=='paused' and (p['node'],p['assignment'],p['container'],slot['profile']['imageId'])==(j['node'],j['assignment'],j['original'],j['source']),'STALE')
            check(not db.execute('SELECT 1 FROM upgrades20 WHERE snapshot=?',(j['snapshot'],)).fetchone(),'STALE')
            check(self.authorized and self.authorized(t,slot) and slot['modelGrant']=='granted','FORBIDDEN')
            import secrets
            ack=self.p.tasks.enqueue(t,p['node'],e,p['assignment'],j['source'],'state',{},'verify-source:'+secrets.token_hex(16))
            db.execute("UPDATE rollouts51 SET stage='verifying',probe=?,updated=? WHERE tenant=? AND request=?",(ack['taskId'],now(),t,b['requestId']))
        return dict(stage='verifying')

    def step(self,j):
        t,e,k,stage=j['tenant'],j['employee'],j['request'],j['stage']
        if stage=='blocked':return
        slot=self.p.fleet.get(t,e);p=self.p.state(t,e)
        check(p and (p['node'],p['assignment'])==(j['node'],j['assignment']),'STALE')
        if p['stage']=='pending':return
        if p['stage']=='failed' and stage in ('pausing','checkingPause'):
            check(p['operation']=='pause' and p['container']==j['original'] and slot['profile']['imageId']==j['source'],'STALE')
            if stage=='pausing':
                probe=self.p.tasks.enqueue(t,p['node'],e,p['assignment'],j['source'],'state',{},'auto-verify:'+k)
                return self.mark(j,'checkingPause',p['error'] or 'PAUSE_FAILED',probe=probe['taskId'])
            observed=self.p.tasks.get(t,j['probe'])
            if observed['status']=='pending':return
            state=observed['status']
            if (state not in ('running','paused') or observed['errorCode'] or
                (observed['containerId'],observed['nodeId'],observed['employeeId'],observed['assignmentId'])!=(j['original'],p['node'],e,p['assignment'])):
                return self.mark(j,'blocked','PAUSE_UNCONFIRMED')
            allowed=bool(self.authorized and self.authorized(t,slot) and slot['modelGrant']=='granted')
            with self.p.fleet.transaction() as db:
                check(db.execute("UPDATE placements20 SET stage=?,task=?,operation='state',error='' WHERE tenant=? AND employee=? AND task=? AND stage='failed'",(state,j['probe'],t,e,p['task'])).rowcount==1,'STALE')
                check(db.execute("UPDATE slots SET status=? WHERE tenant=? AND id=? AND status='running'",(state,t,e)).rowcount==1,'STALE')
                stage='resuming' if state=='paused' and allowed else 'failed'
                error=j['error'] if allowed else 'AUTH_CHANGED'
                db.execute("UPDATE rollouts51 SET stage=?,error=?,updated=? WHERE tenant=? AND request=? AND stage='checkingPause'",(stage,error,now(),t,k))
            if stage=='failed':return
            j=dict(j,stage=stage,error=error);p=self.p.state(t,e);slot=self.p.fleet.get(t,e)
        if p['stage']=='failed':return self.mark(j,'failed',p['error'] or 'NODE_FAILED')
        if not self.authorized or not self.authorized(t,slot) or slot['modelGrant']!='granted':
            return self.mark(j,'failed','AUTH_CHANGED')
        if stage in ('checking','pausing','snapshot','preflight'):
            expected=self.catalog.get(j['version']) if j['version'] else j['source']
            check(expected==j['target'] and p['container']==j['original'] and slot['profile']['imageId']==j['source'],'STALE')
        if stage=='preflight':
            if not j['probe']:
                with self.p.fleet.transaction() as db:
                    source=db.execute('SELECT source_task FROM restore_guard53 WHERE tenant=? AND request=?',(t,k)).fetchone()[0]
                task=self.p.tasks.enqueue(t,p['node'],e,p['assignment'],j['source'],'snapshotVerify',dict(snapshot=source),'restore-verify:'+k)
                return self.mark(j,'preflight',probe=task['taskId'])
            result=self.p.tasks.get(t,j['probe'])
            if result['status']=='pending':return
            if result['status']!='verified' or result['errorCode'] or (result['nodeId'],result['assignmentId'],result['employeeId'])!=(p['node'],p['assignment'],e):
                return self.mark(j,'failed',result['errorCode'] or 'SNAPSHOT_INVALID')
            self.mark(j,'pausing');stage='pausing';j=dict(j,stage=stage)
        if stage=='checking':
            if not j['probe']:
                task=self.begin(t,dict(tenantId=t,id=e,version=j['version'],requestId=k))
                return self.mark(j,'checking',probe=task['taskId'])
            result=self.p.tasks.get(t,j['probe'])
            if result['status']=='pending':return
            if result['status']!='ready':return self.mark(j,'failed',result['errorCode'])
            self.mark(j,'pausing');stage='pausing';j=dict(j,stage=stage)
        if stage=='pausing':
            if slot['status']=='running':
                self.p.submit(slot,'pause',{},request_id='auto-pause:'+k);return
            check(p['stage']==slot['status']=='paused','STALE')
            if not j['version']:
                task=self.p.tasks.enqueue(t,p['node'],e,p['assignment'],j['source'],'manualBackup',
                    dict(containerId=j['original'],target=j['source']),'manual-backup:'+k)
            else:task=self.snapshot(t,dict(tenantId=t,id=e,probe=j['probe']))
            return self.mark(j,'snapshot',snapshot=task['taskId'])
        if stage=='snapshot':
            result=self.p.tasks.get(t,j['snapshot'])
            if result['status']=='pending':return
            if result['status']=='snapshotted' and not j['version']:
                check(result['containerId']==j['original'],'SOURCE_DRIFT')
                if j['initial']=='paused':return self.mark(j,'done')
                self.mark(j,'resuming');return self.step(dict(j,stage='resuming'))
            if result['status']=='snapshotted':
                self.apply(t,dict(tenantId=t,id=e,snapshot=j['snapshot']))
                return self.mark(j,'switching')
            reason=result['errorCode'] or 'SNAPSHOT_FAILED'
            # Space/key/storage checks run before stop. SNAPSHOT_INVALID is emitted
            # only after node-side restoration and verification of the paused source.
            safe=reason in ('SNAPSHOT_SPACE','SNAPSHOT_KEY','SNAPSHOT_STORAGE') or (
                reason=='SNAPSHOT_INVALID' and result['containerId']==j['original'])
            if not safe:return self.mark(j,'blocked',reason)
            if j['initial']=='paused':return self.mark(j,'failed',reason)
            self.mark(j,'resuming',reason);j=dict(j,stage='resuming',error=reason);stage='resuming'
        if stage=='verifying':
            result=self.p.tasks.get(t,j['probe'])
            if result['status']=='pending':return
            if result['status']!='paused' or result['containerId']!=j['original'] or result['errorCode'] or p['container']!=j['original']:
                return self.mark(j,'blocked','SOURCE_UNCONFIRMED')
            if j['initial']=='paused':return self.mark(j,'failed',j['error'])
            self.mark(j,'resuming',j['error']);j=dict(j,stage='resuming');stage='resuming'
        if stage=='switching':
            with self.p.fleet.transaction() as db:
                job=db.execute('SELECT stage,error FROM upgrades20 WHERE tenant=? AND employee=? AND snapshot=?',(t,e,j['snapshot'])).fetchone()
            check(job,'STALE')
            if job['stage'] in ('unknown','pending'):return
            error=job['error']
            if job['stage']!='upgraded' and error!='ROLLED_BACK':return self.mark(j,'failed',error)
            if j['initial']=='paused':return self.mark(j,'rolledBack' if error else 'done',error)
            self.mark(j,'resuming',error);j=dict(j,stage='resuming',error=error);stage='resuming'
        if stage=='resuming':
            check(slot['profile']['imageId']==(j['source'] if j['error'] else j['target']),'STALE')
            if j['error'] or not j['version']:check(p['container']==j['original'],'STALE')
            if slot['status']=='paused':
                self.p.submit(slot,'resume',{},request_id='auto-resume:'+k,preserve=True);return
            check(p['stage']==slot['status']=='running','STALE')
            self.mark(j,'rolledBack' if j['error'] else 'done',j['error'])

    def apply(self,t,b):
        check(set(b)=={'tenantId','id','snapshot'} and b['tenantId']==t and all(type(x) is str for x in b.values()))
        e=b['id'];sid=b['snapshot'];p=self.p.state(t,e);slot=self.p.fleet.get(t,e)
        with self.p.fleet.transaction() as db:
            prev=db.execute('SELECT * FROM upgrades20 WHERE tenant=? AND employee=? AND snapshot=?',(t,e,sid)).fetchone()
            if prev:return dict(id=e,snapshot=sid,stage=prev['stage'])
            s=db.execute('SELECT * FROM snapshots20 WHERE tenant=? AND employee=? AND task=?',(t,e,sid)).fetchone()
            r=db.execute('SELECT * FROM upgrade_checks20 WHERE tenant=? AND employee=?',(t,e)).fetchone()
            check(s and r and p and s['probe']==r['task'] and s['placement']==p['task'] and p['container']==r['container'] and p['assignment']==r['assignment'] and p['node']==r['node'],'STALE')
            check(s['source']==slot['profile']['imageId'] and s['target']==self.catalog.get(r['version']),'VERSION_CONFLICT')
            check(slot['status']==p['stage']=='paused' and slot['modelGrant']=='granted','PAUSE_FIRST')
            check(self.p.tasks.get(t,sid)['status']=='snapshotted','NOT_READY')
            db.execute("INSERT INTO upgrades20 VALUES(?,?,?,?,?,?,?,NULL,'pending','')",(t,e,sid,s['target'],s['source'],p['container'],p['task']))
        self.reconcile(False)
        return dict(id=e,snapshot=sid,stage='pending')

    def recover(self,t,e,sid):
        # No new destination or snapshot is accepted. Only resume the original operation.
        p=self.p.state(t,e);slot=self.p.fleet.get(t,e)
        with self.p.fleet.transaction() as db:
            job=db.execute("SELECT * FROM upgrades20 WHERE tenant=? AND employee=? AND snapshot=? AND stage='unknown' AND error='UPGRADE_UNKNOWN'",(t,e,sid)).fetchone()
            check(job and p and p['container']==job['original'] and p['task']==job['placement'],'STALE')
            check(p['stage']==slot['status']=='paused' and slot['modelGrant']=='granted','PAUSE_FIRST')
            check(job['source']==slot['profile']['imageId'] and job['target'] in self.catalog.values(),'VERSION_CONFLICT')
            self.p.tasks.recover_upgrade(t,e,job['task'],sid,job['original'],job['target'])
            db.execute("UPDATE upgrades20 SET stage='pending',error='' WHERE snapshot=? AND stage='unknown'",(sid,))
        return dict(stage='pending',snapshot=sid)

    def reconcile(self,advance=True):
        self.reconcile_switches()
        with self.p.fleet.transaction() as db:
            jobs=db.execute("SELECT * FROM upgrades20 WHERE stage='pending'").fetchall()
        for j in jobs:
            t,e,sid=j['tenant'],j['employee'],j['snapshot'];p=self.p.state(t,e)
            if not j['task']:
                try:job=self.p.tasks.enqueue(t,p['node'],e,p['assignment'],j['source'],'upgradeApply',dict(containerId=j['original'],target=j['target'],snapshot=sid),'apply:'+sid)
                except ValueError:continue
                with self.p.fleet.transaction() as db:db.execute('UPDATE upgrades20 SET task=? WHERE snapshot=?',(job['taskId'],sid))
                continue
            ack=self.p.tasks.get(t,j['task'])
            if ack['status']=='pending':continue
            with self.p.fleet.transaction() as db:
                if ack['status']=='upgraded' and (ack['nodeId'],ack['employeeId'],ack['assignmentId'])==(p['node'],e,p['assignment']):
                    check(db.execute("UPDATE placements20 SET container=?,task=?,operation='upgradeApply' WHERE tenant=? AND employee=? AND stage='paused' AND task=? AND container=?",
                        (ack['containerId'],j['task'],t,e,j['placement'],j['original'])).rowcount==1,'STATE_MISMATCH')
                    check(db.execute("UPDATE slots SET profile=json_set(profile,'$.imageId',?) WHERE tenant=? AND id=? AND status='paused' AND json_extract(profile,'$.imageId')=?",(j['target'],t,e,j['source'])).rowcount==1,'STATE_MISMATCH')
                    stage='upgraded'
                else:stage='failed' if ack['errorCode'] in ('ROLLED_BACK','SNAPSHOT_INVALID') else 'unknown'
                db.execute('UPDATE upgrades20 SET stage=?,error=? WHERE snapshot=?',(stage,ack['errorCode'],sid))

        if advance:self.advance()

    def snapshot_state(self,t,e):
        with self.p.fleet.transaction() as db:
            s=db.execute('SELECT * FROM snapshots20 WHERE tenant=? AND employee=?',(t,e)).fetchone()
        if not s:return None
        task=self.p.tasks.get(t,s['task'])
        return dict(probe=s['probe'],taskId=s['task'],status=task['status'],error=task['errorCode'])

    def audit_history(self,t,b):
        check(set(b)=={'tenantId','id','requestId','auditId'} and type(b['auditId']) is str and re.fullmatch('[a-f0-9]{32}',b['auditId']))
        return self.stage_history(t,{k:v for k,v in b.items() if k!='auditId'},audit=b['auditId'])

    def stage_history(self,t,b,audit=None,merge=False,switch=False):
        check(set(b)=={'tenantId','id','requestId'} and b['tenantId']==t and all(type(v) is str for v in b.values()))
        e=b['id'];job=self.latest(t,e);slot=self.p.fleet.get(t,e);p=self.p.state(t,e)
        check(job and job['request']==b['requestId'] and job['protection'] and job['initial']=='paused','STALE')
        check(self.authorized and self.authorized(t,slot) and slot['modelGrant']=='granted','FORBIDDEN')
        check(p and p['stage']==slot['status']=='paused','PAUSE_FIRST')
        with self.p.fleet.transaction() as db:
            original=db.execute('SELECT node,assignment,original,source FROM rollouts51 WHERE tenant=? AND request=?',(t,b['requestId'])).fetchone()
            check(tuple(original)==(p['node'],p['assignment'],p['container'],slot['profile']['imageId']),'STALE')
            previous=self.p.tasks.staged_history(t,e,job['protection'])
            if previous and not audit and not merge and not switch:return dict(taskId=previous['taskId'],status=previous['status'])
            if audit or merge or switch:check(previous and previous['status']=='verified','STALE')
            if switch:
                if previous['switch']:return dict(taskId=previous['switch']['taskId'],status=previous['switch']['status'])
                check(previous['merge'] and previous['merge']['status']=='verified','STALE')
                check(not db.execute("SELECT 1 FROM switches53 WHERE guard=?",(job['protection'],)).fetchone(),'NODE_BUSY')
            if merge:
                prior=previous.get('merge')
                if prior:return dict(taskId=prior['taskId'],status=prior['status'])
                report=previous.get('audit')
                check(report and (report['status']=='verified' or report['error'] in ('CURSOR_DRIFT','LEDGER_DRIFT','CONTROL_DRIFT')),'STALE')
            check(not self.node_busy(db,p['node']),'NODE_BUSY')
        if audit or merge or switch:
            check(p['computer'] and p['epoch']==p['assignment'],'IDENTITY_DRIFT')
            packet=dict(snapshot=job['restoreSource'],protection=job['protection'],original=p['container'],stage=previous['taskId'],
                        owner=slot['owner'],computer=p['computer'],keyRevision=p['keyrev'],kbRevision=p['kbrev'])
            if switch:
                self.verify_im(t,e,p,slot)
                with self.p.fleet.transaction() as db:
                    db.execute("INSERT INTO switches53 VALUES(?,?,?,?,?,?,?,'pending')",(t,e,job['protection'],p['container'],previous['merge']['candidate'],p['assignment'],p['node']))
                try:return self.p.tasks.enqueue(t,p['node'],e,p['assignment'],slot['profile']['imageId'],'restoreSwitch',packet,'switch:'+job['protection'])
                except ValueError:
                    with self.p.fleet.transaction() as db:db.execute('DELETE FROM switches53 WHERE guard=?',(job['protection'],))
                    raise
            if merge:return self.p.tasks.enqueue(t,p['node'],e,p['assignment'],slot['profile']['imageId'],'restoreMerge',packet,'merge:'+job['protection'])
            return self.p.tasks.enqueue(t,p['node'],e,p['assignment'],slot['profile']['imageId'],'restoreAudit',packet,'audit:'+job['protection']+':'+audit)
        return self.p.tasks.enqueue(t,p['node'],e,p['assignment'],slot['profile']['imageId'],'restoreStage',
            dict(snapshot=job['restoreSource'],protection=job['protection'],original=p['container']),'stage:'+job['protection'])

    @staticmethod
    def verify_im(t,e,p,slot):
        import os
        from provision16 import post
        result=post(os.environ['DE_IM_URL'],'restoreIdentity',dict(tenant=t,employee=e,owner=slot['owner'],computer=p['computer'],assignment=p['assignment']),timeout=5)
        check(result.get('active') is True,'IDENTITY_DRIFT')

    def inspect_switch(self,t,b):
        check(set(b)=={'tenantId','id','requestId','probeId'} and b['tenantId']==t and all(type(x) is str for x in b.values()))
        check(re.fullmatch('[a-f0-9]{32}',b['probeId']))
        e=b['id'];job=self.latest(t,e);slot=self.p.fleet.get(t,e);p=self.p.state(t,e)
        check(job and job['request']==b['requestId'] and job['protection'] and p and slot['status']==p['stage']=='paused','STALE')
        with self.p.fleet.transaction() as db:
            row=db.execute("SELECT * FROM switches53 WHERE tenant=? AND employee=? AND guard=? AND stage='unknown'",(t,e,job['protection'])).fetchone()
            check(row and (row['node'],row['assignment'],row['original'])==(p['node'],p['assignment'],p['container']),'STALE')
        return self.p.tasks.enqueue(t,p['node'],e,p['assignment'],slot['profile']['imageId'],'restoreInspect',dict(protection=job['protection']),'inspect:'+job['protection']+':'+b['probeId'])

    def reconcile_switches(self):
        with self.p.fleet.transaction() as db:
            rows=db.execute("SELECT * FROM switches53 WHERE stage IN ('pending','unknown')").fetchall()
        for r in rows:
            row=self.p.tasks.staged_history(r['tenant'],r['employee'],r['guard'])
            ack=row and row.get('switch')
            if r['stage']=='unknown' and (not ack or ack['status']!='paused'):continue
            if row and not ack:
                # The only writer holds the service lock. No durable queue entry means
                # the node could not have observed this intent. Require a fresh click.
                with self.p.fleet.transaction() as db:
                    db.execute("DELETE FROM switches53 WHERE guard=? AND stage='pending'",(r['guard'],))
                continue
            if not ack or ack['status']=='pending':continue
            with self.p.fleet.transaction() as db:
                if ack['status']=='paused' and ack['container']==r['merged']:
                    changed=db.execute("""UPDATE placements20 SET operation='restoreSwitch',task=?,container=? WHERE tenant=? AND employee=?
                        AND assignment=? AND node=? AND container=? AND stage='paused'""",(ack['taskId'],r['merged'],r['tenant'],r['employee'],r['assignment'],r['node'],r['original']))
                    state='done' if changed.rowcount==1 else 'unknown'
                else:
                    state='unknown' if ack['error']=='SWITCH_UNKNOWN' else 'failed'
                    if ack['error']=='ROLLED_BACK' or (ack['status']=='paused' and ack['container']==r['original']):
                        changed=db.execute("""UPDATE placements20 SET operation='restoreSwitch',task=? WHERE tenant=? AND employee=?
                            AND assignment=? AND node=? AND container=? AND stage='paused'""",(ack['taskId'],r['tenant'],r['employee'],r['assignment'],r['node'],r['original']))
                        if changed.rowcount!=1:state='unknown'
                db.execute('UPDATE switches53 SET stage=? WHERE guard=?',(state,r['guard']))

    def busy(self,t,e):
        with self.p.fleet.transaction() as db:
            if db.execute("SELECT 1 FROM switches53 WHERE tenant=? AND employee=? AND stage IN ('pending','unknown')",(t,e)).fetchone():return True
        job=self.latest(t,e)
        if job and job['protection']:
            staged=self.p.tasks.staged_history(t,e,job['protection'])
            if staged and ((staged.get('merge') or {}).get('status')=='pending' or staged['status']=='pending' or (staged.get('audit') or {}).get('status')=='pending'):return True
        if self.active(t,e):return True
        with self.p.fleet.transaction() as db:
            if db.execute("SELECT 1 FROM upgrades20 WHERE tenant=? AND employee=? AND stage IN ('pending','unknown')",(t,e)).fetchone():return True
        previous=self.snapshot_state(t,e)
        return previous and previous['status']=='pending'

    def snapshot(self,t,b):
        check(set(b)=={'tenantId','id','probe'} and b['tenantId']==t and all(type(x) is str for x in b.values()))
        e=b['id'];slot=self.p.fleet.get(t,e);p=self.p.state(t,e)
        with self.p.fleet.transaction() as db:
            row=db.execute('SELECT * FROM upgrade_checks20 WHERE tenant=? AND employee=? AND task=?',(t,e,b['probe'])).fetchone()
            check(row and p and p['node']==row['node'] and p['assignment']==row['assignment'] and p['container']==row['container'],'STALE')
            check(row['source']==slot['profile']['imageId'] and self.catalog.get(row['version'])==row['target'],'VERSION_CONFLICT')
            check(slot['status']=='paused' and p['stage']=='paused','PAUSE_FIRST')
            check(self.p.tasks.get(t,row['task'])['status']=='ready','NOT_READY')
            prior=db.execute('SELECT * FROM snapshots20 WHERE tenant=? AND employee=?',(t,e)).fetchone()
            if prior and prior['probe']==row['task']:
                check(prior['placement']==p['task'],'STALE')
                return dict(taskId=prior['task'])
            if prior:check(self.p.tasks.get(t,prior['task'])['status']!='pending','NODE_BUSY')
            job=self.p.tasks.enqueue(t,p['node'],e,p['assignment'],row['source'],'upgradeSnapshot',
                dict(containerId=p['container'],target=row['target']),'snapshot:'+row['task'])
            db.execute('INSERT OR REPLACE INTO snapshots20 VALUES(?,?,?,?,?,?,?)',(t,e,row['task'],job['taskId'],row['source'],row['target'],p['task']))
            return dict(taskId=job['taskId'])

    def begin(self,tenant,body):
        check(set(body)=={'tenantId','id','version','requestId'} and body['tenantId']==tenant and all(type(x) is str for x in body.values()))
        e,version,request=body['id'],body['version'],body['requestId']
        check(re.fullmatch('[a-f0-9]{32}',request))
        check(version in self.catalog,'VERSION_DENIED')
        target=self.catalog[version];slot=self.p.fleet.get(tenant,e);p=self.p.state(tenant,e)
        check(p and slot['status'] in ('running','paused') and slot['status']==p['stage'] and slot['profile'].get('nodeId')==p['node'],'NODE_BUSY')
        image=slot['profile']['imageId'];check(image!=target,'VERSION_CONFLICT')
        with self.p.fleet.transaction() as db:
            prior=db.execute('SELECT task FROM upgrade_checks20 WHERE tenant=? AND employee=?',(tenant,e)).fetchone()
            if prior and self.p.tasks.get(tenant,prior['task'])['status']=='pending':
                check(db.execute('SELECT 1 FROM upgrade_checks20 WHERE task=? AND target=?',(prior['task'],target)).fetchone(),'NODE_BUSY')
                return dict(taskId=prior['task'])
            task=self.p.tasks.enqueue(tenant,p['node'],e,p['assignment'],image,'upgradeCheck',dict(containerId=p['container'],target=target),'probe:'+request)
            db.execute('INSERT OR REPLACE INTO upgrade_checks20 VALUES(?,?,?,?,?,?,?,?,?)',(tenant,e,p['node'],p['assignment'],p['container'],image,target,version,task['taskId']))
        return dict(taskId=task['taskId'])

    def public(self,t,e,p):
        actual=self.p.fleet.get(t,e)['profile']['imageId']
        job=self.latest(t,e)
        if job and job['protection']:job['restoreStage']=self.p.tasks.staged_history(t,e,job['protection'])
        result=dict(rollout=job,workerImage=actual,upgradeVersions=[name for name,pin in self.catalog.items() if pin!=actual])
        with self.p.fleet.transaction() as db:
            last=db.execute('SELECT stage,error,snapshot FROM upgrades20 WHERE tenant=? AND employee=? ORDER BY rowid DESC LIMIT 1',(t,e)).fetchone()
            if last:result['upgrade']=dict(last)
        with self.p.fleet.transaction() as db:
            row=db.execute('SELECT * FROM upgrade_checks20 WHERE tenant=? AND employee=?',(t,e)).fetchone()
        if row and (row['node'],row['assignment'],row['container'],row['source'],row['target'])==(p['node'],p['assignment'],p['container'],actual,self.catalog.get(row['version'])):
            task=self.p.tasks.get(t,row['task'])
            result['upgradeCheck']=dict(taskId=row['task'],version=row['version'],status=task['status'],error=task['errorCode'])
        result['snapshot']=self.snapshot_state(t,e)
        return result
