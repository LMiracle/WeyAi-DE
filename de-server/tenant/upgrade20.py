"""Operator-approved, read-only node image checks. No placement or grant changes."""
import json,re
from nodes20 import check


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
        self.reconcile()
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

    def reconcile(self):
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

    def snapshot_state(self,t,e):
        with self.p.fleet.transaction() as db:
            s=db.execute('SELECT * FROM snapshots20 WHERE tenant=? AND employee=?',(t,e)).fetchone()
        if not s:return None
        task=self.p.tasks.get(t,s['task'])
        return dict(probe=s['probe'],taskId=s['task'],status=task['status'],error=task['errorCode'])

    def busy(self,t,e):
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
        result=dict(workerImage=actual,upgradeVersions=[name for name,pin in self.catalog.items() if pin!=actual])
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
