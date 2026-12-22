"""Serial per-tenant batch orchestration. Called under the control service lock."""
import json
import re
import secrets
from nodes20 import check


class Batches:
    def __init__(self, upgrades, available=lambda t,e: True):
        self.available=available
        self.u = upgrades
        self.tx = upgrades.p.fleet.transaction
        with self.tx() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS batches52(
                tenant TEXT, request TEXT, version TEXT, target TEXT, jobs TEXT,
                pos INTEGER, stage TEXT, error TEXT, PRIMARY KEY(tenant,request))''')
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS serial52 ON batches52(tenant) WHERE stage IN ('running','paused','cancelling')")

            db.execute('CREATE TABLE IF NOT EXISTS batch_retry52(tenant TEXT,parent TEXT,child TEXT,PRIMARY KEY(tenant,parent),UNIQUE(tenant,child))')

    def history(self,t):
        with self.tx() as db:
            rows=db.execute("""SELECT b.*,r.parent FROM batches52 b LEFT JOIN batch_retry52 r
                ON r.tenant=b.tenant AND r.child=b.request WHERE b.tenant=? ORDER BY b.rowid DESC LIMIT 20""",(t,)).fetchall()
        return [dict(requestId=r['request'],retryOf=r['parent'],version=r['version'],stage=r['stage'],
                     error=r['error'],completed=r['pos'],ids=[j['id'] for j in json.loads(r['jobs'])]) for r in rows]

    def retry(self,t,parent,key):
        check(type(parent) is str and type(key) is str and key!=parent)
        previous=self.get(t,parent)
        check(previous['stage']=='failed','STALE')
        with self.tx() as db:
            receipt=db.execute('SELECT child FROM batch_retry52 WHERE tenant=? AND parent=?',(t,parent)).fetchone()
            if receipt:
                check(receipt['child']==key,'REQUEST_CONFLICT');return key
            check(db.execute('SELECT request FROM batches52 WHERE tenant=? ORDER BY rowid DESC LIMIT 1',(t,)).fetchone()['request']==parent,'STALE')
        check(self.u.catalog.get(previous['version'])==previous['target'],'VERSION_CONFLICT')
        pending=previous['jobs'][previous['pos']:]
        for job in pending:
            p=self.u.p.state(t,job['id'])
            check(p and all(p[k]==job[k] for k in ('node','assignment','container')),'STALE')
        return self.create(t,key,previous['version'],[j['id'] for j in pending],parent=parent)

    def get(self,t,key):
        with self.tx() as db:
            row=db.execute('SELECT * FROM batches52 WHERE tenant=? AND request=?',(t,key)).fetchone()
        check(row,'NOT_FOUND')
        return dict(dict(row),jobs=json.loads(row['jobs']))

    def latest(self,t):
        with self.tx() as db:
            row=db.execute('SELECT * FROM batches52 WHERE tenant=? ORDER BY rowid DESC LIMIT 1',(t,)).fetchone()
            if not row:return None
            jobs=json.loads(row['jobs']);pos=row['pos'];current=None
            if pos<len(jobs):
                job=jobs[pos]
                task=db.execute('SELECT stage FROM rollouts51 WHERE tenant=? AND employee=? AND request=?',(t,job['id'],job['request'])).fetchone()
                if task:current=task['stage']
            return dict(requestId=row['request'],version=row['version'],stage=row['stage'],error=row['error'],
                        waiting=bool(row['stage']=='running' and pos<len(jobs) and not current and self.u.node_busy(db,jobs[pos]['node'])),
                        completed=pos,ids=[j['id'] for j in jobs],current=current)

    def create(self,t,key,version,ids,*,parent=None):
        check(type(key) is str and re.fullmatch('[a-f0-9]{32}',key) and type(version) is str)
        check(type(ids) is list and 1<=len(ids)<=100 and all(type(e) is str and e for e in ids) and len(set(ids))==len(ids))
        with self.tx() as db:
            old=db.execute('SELECT version,jobs FROM batches52 WHERE tenant=? AND request=?',(t,key)).fetchone()
            if old:
                check(not parent and not db.execute('SELECT 1 FROM batch_retry52 WHERE tenant=? AND child=?',(t,key)).fetchone(),'REQUEST_CONFLICT')
                check(old['version']==version and [j['id'] for j in json.loads(old['jobs'])]==ids,'REQUEST_CONFLICT')
                return key
            check(not db.execute("SELECT 1 FROM batches52 WHERE tenant=? AND stage IN ('running','paused','cancelling')",(t,)).fetchone(),'NODE_BUSY')
        check(version in self.u.catalog,'VERSION_CONFLICT')
        jobs=[]
        for e in ids:
            p=self.u.p.state(t,e);slot=self.u.p.fleet.get(t,e)
            check(p and self.available(t,e) and not self.u.busy(t,e) and p['stage']==slot['status'] and p['stage'] in ('running','paused'),'NODE_BUSY')
            check(self.u.authorized and self.u.authorized(t,slot) and slot['modelGrant']=='granted','FORBIDDEN')
            check(slot['profile']['imageId']!=self.u.catalog[version],'VERSION_CONFLICT')
            jobs.append(dict(id=e,node=p['node'],assignment=p['assignment'],container=p['container'],request=secrets.token_hex(16)))
        with self.tx() as db:
            if parent:db.execute('INSERT INTO batch_retry52 VALUES(?,?,?)',(t,parent,key))
            db.execute("INSERT INTO batches52 VALUES(?,?,?,?,?,0,'running','')",(t,key,version,self.u.catalog[version],json.dumps(jobs)))
        return key

    def control(self,t,key,action):
        check(action in ('pause','resume','cancel'))
        stage=self.get(t,key)['stage']
        check(stage in ('running','paused'),'STALE')
        target={'pause':'paused','resume':'running','cancel':'cancelling'}[action]
        with self.tx() as db:
            db.execute('UPDATE batches52 SET stage=? WHERE tenant=? AND request=? AND stage=?',(target,t,key,stage))

    def advance(self):
        with self.tx() as db:
            rows=db.execute("SELECT * FROM batches52 WHERE stage IN ('running','paused','cancelling')").fetchall()
        for row in rows:
            t,key,pos,stage=row['tenant'],row['request'],row['pos'],row['stage']
            jobs=json.loads(row['jobs']);error=''
            try:
                while pos<len(jobs):
                    job=jobs[pos];e=job['id']
                    with self.tx() as db:
                        current=db.execute('SELECT stage,error FROM rollouts51 WHERE tenant=? AND employee=? AND request=?',(t,e,job['request'])).fetchone()
                    if current:
                        if current['stage']=='done':pos+=1;continue
                        if current['stage'] in ('rolledBack','failed','blocked'):
                            stage='failed';error=current['error'] or current['stage']
                        break
                    if stage=='cancelling':stage='cancelled';break
                    if stage=='paused':break
                    p=self.u.p.state(t,e)
                    check(p and all(p[k]==job[k] for k in ('node','assignment','container')),'STALE')
                    check(self.u.catalog.get(row['version'])==row['target'],'VERSION_CONFLICT')
                    check(self.available(t,e),'NODE_BUSY')
                    with self.tx() as db:
                        if self.u.node_busy(db,p['node']):break
                    self.u.start(t,dict(tenantId=t,id=e,version=row['version'],requestId=job['request']))
                    break
                else:stage='done'
            except ValueError as exc:
                stage,error='failed',str(exc)
            with self.tx() as db:
                db.execute('UPDATE batches52 SET stage=?,pos=?,error=? WHERE tenant=? AND request=?',(stage,pos,error,t,key))
