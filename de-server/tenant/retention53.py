"""Preview only. No filesystem access or destructive node operation."""
from nodes20 import check, now


def classify(rows, policy, scheduled, protected, stamp):
    result=[]
    verified=0
    for row in rows:  # newest first, with receipt rowid breaking timestamp ties
        key=row['taskId']
        if key in protected:reason='protected'
        elif row['source']!=row['target']:reason='upgrade'
        elif key not in scheduled:reason='manual'
        elif not policy['days']:reason='disabled'
        elif row['validation']!='verified':reason='unverified'
        else:
            verified+=1
            if verified<=policy['keep']:reason='recent'
            elif row['received']>=stamp-policy['days']*86400:reason='age'
            else:reason='eligible'
        result.append(dict(taskId=key,received=row['received'],reason=reason))
    return result


class Retention:
    def __init__(self,upgrades):
        self.u=upgrades
        self.tx=upgrades.p.fleet.transaction
        with self.tx() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS retention53(
              tenant TEXT,employee TEXT,days INTEGER NOT NULL,keep INTEGER NOT NULL,
              revision INTEGER NOT NULL,PRIMARY KEY(tenant,employee))''')

    def get(self,t,e):
        with self.tx() as db:
            row=db.execute('SELECT days,keep,revision FROM retention53 WHERE tenant=? AND employee=?',(t,e)).fetchone()
        return dict(row) if row else dict(days=0,keep=3,revision=0)

    def save(self,t,b):
        check(set(b)=={'tenantId','id','revision','days','keep'} and b['tenantId']==t and type(b['id']) is str)
        e,days,keep,rev=(b[k] for k in ('id','days','keep','revision'))
        check(all(type(x) is int for x in (days,keep,rev)) and 0<=days<=3650 and 1<=keep<=100 and rev>=0)
        self.u.p.fleet.get(t,e)
        with self.tx() as db:
            old=db.execute('SELECT revision FROM retention53 WHERE tenant=? AND employee=?',(t,e)).fetchone()
            check(rev==(old['revision'] if old else 0),'STALE')
            db.execute('INSERT OR REPLACE INTO retention53 VALUES(?,?,?,?,?)',(t,e,days,keep,rev+1))
        return self.get(t,e)

    def preview(self,t,b):
        check(set(b)=={'tenantId','id'} and b['tenantId']==t and type(b['id']) is str)
        e=b['id'];self.u.p.fleet.get(t,e)
        policy=self.get(t,e)
        with self.tx() as db:
            scheduled={r[0] for r in db.execute('''SELECT r.snapshot FROM rollouts51 r JOIN scheduled_runs53 s
                USING(tenant,employee,request) WHERE r.tenant=? AND r.employee=? AND r.stage='done' ''',(t,e))}
            protected={key for pair in db.execute('''SELECT g.source_task,r.snapshot FROM restore_guard53 g
                JOIN rollouts51 r USING(tenant,request) WHERE r.tenant=? AND r.employee=?''',(t,e)) for key in pair if key}
        items=classify(self.u.p.tasks.snapshot_history(t,e,all_rows=True),policy,scheduled,protected,now())
        return dict(total=len(items),candidates=sum(i['reason']=='eligible' for i in items),items=items,policy=policy)
