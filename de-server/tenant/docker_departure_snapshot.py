"""Read-only operator inspection of one installed Docker employee. Never a retirement grant."""
from contextlib import closing
from pathlib import Path
import json
import re
import sqlite3

import docker_control
from store import Problem, Store, canon, digest, need

CHANGED = 'DOCKER_DEPARTURE_CHANGED'
NOT_READY = 'DOCKER_DEPARTURE_NOT_READY'
BAD_PROOF = 'DOCKER_DEPARTURE_PROOF_INVALID'
TKEYS = {'tenant', 'workspace', 'employee', 'host', 'instance'}

def hexstr(value, width):
    return type(value) is str and re.fullmatch(r'[a-f0-9]{%d}' % width, value) is not None

def _read(conn, path, actor, org, emp):
    tenant = Store.scope(conn, actor, org, write=True)  # require admin even for this privileged observation
    Store.active_employee(conn, org, emp)
    need(not Store.docker_pending(conn, org, emp), 409, 'DOCKER_REPLACE_RECONCILE')
    # Inspect the latest installation job, not the editable employee revision. Never skip an unresolved job.
    job = conn.execute('SELECT rev,sha,state,observed FROM profile_jobs WHERE org=? AND employee=? ORDER BY rev DESC LIMIT 1', (org, emp)).fetchone()
    need(job and job['state']=='config_installed' and job['observed'], 409, NOT_READY)
    rev, pin = job['rev'], job['sha']; key=(org, emp)
    row=conn.execute('''SELECT c.body,t.target,t.public,t.username,s.binding,s.engine_id,s.boot_volume,s.relay_id,g.volume,g.engine_id AS grant_engine,
             e.computer,e.room,i.target AS pair_target,i.owner,i.revision AS pair_revision,i.request_id AS pair_id,i.state AS pair_state,
             a.state AS start_state,a.request_id AS start_id
        FROM candidates c JOIN profile_targets t ON t.org=c.org AND t.employee=c.id
        JOIN docker_seats s USING(org,employee) JOIN docker_pair_grants g USING(org,employee)
        JOIN runtime_entries e ON (e.org,e.employee,e.digest)=(c.org,c.id,c.sha)
        JOIN pair_intents i ON (i.org,i.employee,i.digest)=(c.org,c.id,c.sha)
        JOIN runtime_starts a ON (a.org,a.employee,a.digest)=(c.org,c.id,c.sha)
        WHERE c.org=? AND c.id=? AND c.rev=? AND c.sha=?''',(*key,rev,pin)).fetchone()
    need(row and row['pair_state']=='verified' and row['start_state']=='start_requested',409,NOT_READY)
    t=json.loads(row['target']); b=json.loads(row['binding']); cfg=json.loads(row['body']); obs=json.loads(job['observed']); p=cfg['profile']
    host=p['host']; owner=p['owner']; expected=dict(tenant=org,workspace=tenant['workspace'],employee=emp,host=host,
        instance='inst-'+digest(canon([org,emp,path.as_uri()]).encode())[:32])
    need(t==expected and cfg['tenant']==org and cfg['workspace']==t['workspace'] and cfg['employee']==emp and cfg['revision']==rev and
         digest(row['body'].encode())==pin and row['username']=='docker:'+t['instance'] and hexstr(row['public'],64),409,CHANGED)
    h=conn.execute('''SELECT h.context,h.engine_id FROM docker_hosts h JOIN directory r ON r.org=h.org AND r.kind='host' AND r.id=h.host
                        WHERE h.org=? AND h.host=? AND r.enabled=1''',(org,host)).fetchone()
    need(h and h['context']=='desktop-linux' and b['context']==h['context'] and b['engine_id']==row['engine_id']==h['engine_id']==row['grant_engine'] and
         all(b[k]==v for k,v in t.items()) and b['digest']==pin and b['revision']==rev and b['boot_volume']==row['boot_volume'] and
         b['relay_id']==row['relay_id'] and b['pair_volume']==row['volume'] and b['pair_owner']==owner==row['owner'] and
         row['pair_target']==canon(t) and row['pair_revision']==rev and hexstr(row['pair_id'],32) and hexstr(row['start_id'],32),409,CHANGED)
    frozen_body=dict(format='de-signed-onboarding/1',target=t,config=cfg,config_sha256=pin)
    files={'onboarding-config.json':pin,'resources.json':digest(canon({k:p[k] for k in ('owner','host','groups','skills','plugins')}).encode())}
    files.update({n:digest(p[k].encode()) for n,k in [('SOUL.md','soul'),('AGENT.md','agent'),('MEMORY.md','memory'),('rules.md','rules')]})
    need(obs==dict(target=t,revision=rev,config_sha256=pin,im_online=None,release_sha256=digest(canon(frozen_body).encode()),files=files),409,CHANGED)
    swaps=tuple(tuple(r) for r in conn.execute('SELECT old_id,new_id,state FROM docker_replacements WHERE org=? AND employee=? ORDER BY old_id',key))
    need(all(s=='replaced' and hexstr(o,64) and hexstr(n,64) and o!=n for o,n,s in swaps),409,CHANGED)
    dep=dict(t,revision=rev,digest=pin,computer=row['computer'],room=row['room'])
    return dep,b,swaps,(row['public'],row['start_id'],row['pair_id'])

def _state(path, actor, org, emp):
    # No schema creation or migration; do not invoke the normal startup constructors here.
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3,isolation_level=None)) as db:
            db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            return _read(db,path,actor,org,emp)
    except sqlite3.Error:
        raise Problem(409,'DOCKER_DEPARTURE_DB_UNAVAILABLE') from None
    except Problem:raise
    except (ValueError,KeyError,TypeError,AttributeError):raise Problem(409,CHANGED) from None

def inspect(path, actor, org, emp):
    path=Path(path).resolve();before=_state(path,actor,org,emp)
    result=observe(before,docker_control.make_target(dict(before[1])))
    need(before==_state(path,actor,org,emp),409,CHANGED)
    return result

def observe(before,peer):
    dep,binding,swaps,pins=before
    target={k:dep[k] for k in TKEYS}
    observe=getattr(peer,'departure_snapshot',None);need(callable(observe),409,'DOCKER_DEPARTURE_UNSUPPORTED')
    proof=observe(target,dep['revision'],dep['digest'],computer=dep['computer'],room=dep['room'],expected_public=pins[0])
    need(type(proof) is dict and set(proof)=={'container_id','image_id','resources_sha256','generation'} and
         proof['image_id']==binding['image_id'] and hexstr(proof['container_id'],64) and hexstr(proof['resources_sha256'],64) and hexstr(proof['generation'],32),409,BAD_PROOF)
    # A replaced container cannot be the observed current one. For a replacement chain its sole tip must match.
    if swaps:
        old={o for o,_,_ in swaps};new={n for _,n,_ in swaps};need(len(new)==len(swaps) and new-old=={proof['container_id']} and len(old-new)==1,409,CHANGED)
        nxt={o:n for o,n,_ in swaps}; tip,=old-new;walk=set()
        while tip in nxt and tip not in walk:walk.add(tip);tip=nxt[tip]
        need(walk==old and tip==proof['container_id'],409,CHANGED)
    return dict(deployment=dep,**proof)
