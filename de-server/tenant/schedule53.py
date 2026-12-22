"""Tenant-scoped backup clock. Only the control service's locked maintenance loop dispatches."""
from datetime import datetime, timedelta, timezone
import re
import secrets
from nodes20 import check, now

CN = timezone(timedelta(hours=8))


def next_due(stamp, at, weekday):
    local = datetime.fromtimestamp(stamp, CN)
    hour, minute = map(int, at.split(':'))
    target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if weekday != -1:
        target += timedelta(days=(weekday - local.weekday()) % 7)
    if target <= local:
        target += timedelta(days=1 if weekday == -1 else 7)
    return int(target.timestamp())


class Schedules:
    def __init__(self, upgrades, available, clock=now):
        self.u = upgrades
        self.tx = upgrades.p.fleet.transaction
        self.available = available
        self.clock = clock
        with self.tx() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS backup_schedule53(
                tenant TEXT, employee TEXT, revision INTEGER, weekday INTEGER, at TEXT,
                due INTEGER, ticket TEXT, previous TEXT, reason TEXT, retry INTEGER,
                PRIMARY KEY(tenant,employee))''')
            db.execute('CREATE TABLE IF NOT EXISTS scheduled_runs53(tenant TEXT,employee TEXT,request TEXT,PRIMARY KEY(tenant,employee,request))')
            db.execute('CREATE INDEX IF NOT EXISTS schedule_due53 ON backup_schedule53(due)')

    def get(self, t, e):
        with self.tx() as db:
            row = db.execute('''SELECT s.revision,s.at,s.weekday,s.due AS nextDue,s.reason,
                r.stage AS lastStage,r.error AS lastError,r.updated AS lastUpdate
                FROM backup_schedule53 s LEFT JOIN rollouts51 r ON r.tenant=s.tenant
                AND r.employee=s.employee AND r.request=s.previous
                WHERE s.tenant=? AND s.employee=?''', (t,e)).fetchone()
        if not row:
            return dict(enabled=False, revision=0, at='03:00', weekday=-1, nextDue=None)
        return dict(dict(row), enabled=row['nextDue'] is not None)

    def save(self, t, body):
        check(set(body)=={'tenantId','id','enabled','weekday','at','revision'} and body['tenantId']==t)
        e, enabled, weekday, at, rev = (body[k] for k in ('id','enabled','weekday','at','revision'))
        check(type(e) is str and type(enabled) is bool and type(rev) is int and rev>=0)
        check(type(weekday) is int and -1<=weekday<=6 and type(at) is str and re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',at))
        slot = self.u.p.fleet.get(t,e)
        if enabled:
            check(slot['status'] in ('running','paused') and slot['modelGrant']=='granted' and self.u.authorized and self.u.authorized(t,slot),'FORBIDDEN')
            place = self.u.p.state(t,e)
            check(place and self.u.p.tasks.backup_capable(t,place['node']),'NODE_UPGRADE_REQUIRED')
        due = next_due(self.clock(),at,weekday) if enabled else None
        with self.tx() as db:
            old = db.execute('SELECT revision FROM backup_schedule53 WHERE tenant=? AND employee=?',(t,e)).fetchone()
            check(rev==(old['revision'] if old else 0),'STALE')
            db.execute('''INSERT INTO backup_schedule53 VALUES(?,?,?,?,?,?,?,NULL,'',0)
                ON CONFLICT(tenant,employee) DO UPDATE SET revision=excluded.revision,weekday=excluded.weekday,
                at=excluded.at,due=excluded.due,ticket=excluded.ticket,reason='',retry=0''',
                (t,e,rev+1,weekday,at,due,secrets.token_hex(16)))
        return self.get(t,e)

    def annotate(self,t,employee):
        e=employee['id']
        employee['schedule53']=self.get(t,e)
        with self.tx() as db:
            runs=db.execute("""SELECT r.request,r.snapshot FROM scheduled_runs53 s JOIN rollouts51 r
                USING(tenant,employee,request) WHERE s.tenant=? AND s.employee=? ORDER BY r.rowid DESC LIMIT 21""",(t,e)).fetchall()
        if employee.get('rollout'):
            employee['rollout']['scheduled']=any(r['request']==employee['rollout']['request'] for r in runs)
        for item in employee.get('snapshots53',[]):
            item['scheduled']=any(r['snapshot']==item['taskId'] for r in runs)

    def tick(self):
        stamp = self.clock()
        with self.tx() as db:
            rows = db.execute('''SELECT * FROM backup_schedule53 WHERE due<=? AND retry<=?
                ORDER BY retry,due,rowid LIMIT 16''',(stamp,stamp)).fetchall()
        for row in rows:
            t,e,key = row['tenant'],row['employee'],row['ticket']
            # The ticket exists before dispatch. A crash after admission must not cause a second pause.
            with self.tx() as db:
                admitted = db.execute('SELECT 1 FROM rollouts51 WHERE tenant=? AND employee=? AND request=? AND version=?',(t,e,key,'')).fetchone()
            try:
                if not admitted:
                    check(self.u.p.fleet.get(t,e)['status']!='retired','NOT_FOUND')
                    check(self.available(t,e),'NODE_BUSY')
                    self.u.backup(t,dict(tenantId=t,id=e,requestId=key))
            except ValueError as exc:
                reason = str(exc)
                retry = reason in ('NODE_BUSY','NODE_OFFLINE','SYNC_PENDING','NODE_ENGINE_OFFLINE')
                with self.tx() as db:
                    db.execute('''UPDATE backup_schedule53 SET reason=?,retry=?,revision=revision+?,due=CASE WHEN ? THEN due ELSE NULL END
                        WHERE tenant=? AND employee=? AND ticket=?''',(reason,stamp+60,int(not retry),retry,t,e,key))
                continue
            with self.tx() as db:
                db.execute('INSERT OR IGNORE INTO scheduled_runs53 VALUES(?,?,?)',(t,e,key))
                db.execute('''UPDATE backup_schedule53 SET due=?,previous=ticket,ticket=?,reason='',retry=0
                    WHERE tenant=? AND employee=? AND ticket=?''',
                    (next_due(stamp,row['at'],row['weekday']),secrets.token_hex(16),t,e,key))
