"""Trusted local lifecycle operator API. submit/observe are fixed administrator-owned IM adapters.
No chat input, arbitrary command, network retry or credentials in the registry.
"""
import json,re
import lifecycle as L

UUID=r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
ID=r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}'
TABLE="""CREATE TABLE IF NOT EXISTS handoff_intents(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,workspace TEXT NOT NULL,employee TEXT NOT NULL,approval BLOB NOT NULL,envelope BLOB NOT NULL,state TEXT NOT NULL CHECK(state IN ('prepared','unknown','confirmed','superseded')),new_assignment TEXT,UNIQUE(tenant,employee,approval))"""

def view(row):return dict(id=row['id'],state=row['state'],new_assignment=row['new_assignment'])

def find(db,org,workspace,op):
    L.match(org,ID);L.match(workspace,ID);L.match(op,UUID)
    row=db.execute('SELECT * FROM handoff_intents WHERE tenant=? AND workspace=? AND id=?',(org,workspace,op)).fetchone();L.require(row is not None,'HANDOFF_UNAVAILABLE');return row

ANCHOR_TABLE = """CREATE TABLE IF NOT EXISTS handoff_claim_anchor(
 id TEXT PRIMARY KEY, approval_sha TEXT NOT NULL, original_authority_sha TEXT NOT NULL, issued_sha TEXT)"""

def _authority_digest(row):
    # Includes the retired bit and the expiry; an unrelated restored or advanced authority is not evidence.
    return L.sha(L.json_bytes([row['tenant'],row['employee'],json.loads(row['target']),row['gen'],row['expiry'],row['retired']]))

def _has_table(db,name):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE name=? AND type='table'",(name,)).fetchone() is not None

def bind_claim(root,g):
    """Anchor the *exact* console confirmation, before that console claim is committed. Never signs or sends."""
    src=g['source'];packed=L.json_bytes(g)
    with L.locked(root) as db:
        db.execute(TABLE);db.execute(ANCHOR_TABLE)
        auth=db.execute('SELECT * FROM authority WHERE tenant=? AND employee=?',(src['tenant'],src['employee'])).fetchone()
        L.require(auth and auth['target']==L.json_bytes(src) and auth['gen']==g['old_generation'],'SOURCE_MISMATCH')
        L.require(not db.execute('SELECT 1 FROM handoff_intents WHERE id=?',(g['id'],)).fetchone(),'INTENT_CONFLICT')
        pin=(g['id'],L.sha(packed),_authority_digest(auth));db.execute('INSERT OR IGNORE INTO handoff_claim_anchor VALUES(?,?,?,NULL)',pin)
        a=db.execute('SELECT * FROM handoff_claim_anchor WHERE id=?',(g['id'],)).fetchone();L.require(tuple(a)==(*pin,None),'INTENT_CONFLICT')

def inspect_claim(root,g):
    """Read one consistent signing-registry snapshot. No initialization, clock update, network call or signing."""
    from contextlib import closing
    import sqlite3
    invalid='observation_unavailable';src,dst=g['source'],g['destination'];packed=L.json_bytes(g)
    with closing(sqlite3.connect((root/'anchor.sqlite').resolve().as_uri()+'?mode=ro',uri=True,timeout=4,isolation_level=None)) as db:
        db.row_factory=sqlite3.Row;db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        if not all(_has_table(db,n) for n in ('authority','clock','handoff_intents','handoff_claim_anchor')):return invalid
        a=db.execute('SELECT * FROM handoff_claim_anchor WHERE id=?',(g['id'],)).fetchone()
        if not a or a['approval_sha']!=L.sha(packed):return invalid
        auth=db.execute('SELECT * FROM authority WHERE tenant=? AND employee=?',(src['tenant'],src['employee'])).fetchone()
        if not auth:return invalid
        r=db.execute('SELECT * FROM handoff_intents WHERE id=?',(g['id'],)).fetchone()
        if not r:return 'before_issue' if a['issued_sha'] is None and _authority_digest(auth)==a['original_authority_sha'] else invalid
        if r['approval']!=packed or (r['tenant'],r['employee'],r['workspace'])!=(src['tenant'],src['employee'],g['workspace']) or a['issued_sha']!=L.sha(r['envelope']):return invalid
        if r['state']=='prepared':
            if auth['target']!=L.json_bytes(dst) or auth['gen']!=g['old_generation']+1 or auth['expiry']!=g['expires_ms'] or auth['retired'] or r['new_assignment'] is not None:return invalid
            return 'before_dispatch'
        return 'has_dispatch_claim' if r['state'] in ('unknown','confirmed','superseded') else invalid

def prepare(root,keydir,approval):
    g=json.loads(L.json_bytes(approval));L.exact(g,'format id workspace source destination old_generation source_assignment expires_ms');L.require(g['format']=='de-handoff-approval/1');L.match(g['id'],UUID);L.match(g['source_assignment'],UUID);L.match(g['workspace'],ID);L.integer(g['old_generation']);L.integer(g['expires_ms']);a,b=g['source'],g['destination'];L.target(a);L.target(b);L.require(all(a[k]==b[k] for k in ('tenant','employee','im')) and a['instance']!=b['instance'] and a['host']!=b['host'],'TARGET_MISMATCH');packed=L.json_bytes(g);org,emp=a['tenant'],a['employee'];
    with L.locked(root) as db:
        ts=L.now(db);db.execute(TABLE);old=db.execute('SELECT * FROM handoff_intents WHERE id=?',(g['id'],)).fetchone()
        if old:
            L.require(old['approval']==packed,'INTENT_CONFLICT');return view(old)
        row=db.execute('SELECT * FROM authority WHERE tenant=? AND employee=?',(org,emp)).fetchone();L.require(row and row['target']==L.json_bytes(a) and row['gen']==g['old_generation'],'SOURCE_MISMATCH');L.require(row['expiry']<=ts,'LEASE_OUTSTANDING');L.require(0<g['expires_ms']-ts<=L.MAX_TTL_MS,'APPROVAL_WINDOW');gen=row['gen']+1;L.integer(gen)
        anchor=db.execute('SELECT * FROM handoff_claim_anchor WHERE id=?',(g['id'],)).fetchone() if _has_table(db,'handoff_claim_anchor') else None
        if anchor:L.require(anchor['approval_sha']==L.sha(packed) and anchor['original_authority_sha']==_authority_digest(row) and anchor['issued_sha'] is None,'INTENT_CONFLICT')
        body=dict(type='de-im-handoff/1',id=g['id'],workspace=g['workspace'],source=a,destination=b,source_assignment=g['source_assignment'],generation=gen,starts_ms=ts,expires_ms=g['expires_ms']);env=L.ed25519(body,private=keydir/'lease.pem');lease=L.ed25519(dict(type='de-lease/1',target=b,generation=gen,starts_ms=ts,expires_ms=g['expires_ms']),private=keydir/'lease.pem');env['lease']=lease
        db.execute('UPDATE authority SET target=?,gen=?,expiry=?,retired=0 WHERE tenant=? AND employee=?',(L.json_bytes(b),gen,g['expires_ms'],org,emp));db.execute("INSERT INTO handoff_intents VALUES(?,?,?,?,?,?,'prepared',NULL)",(g['id'],org,g['workspace'],emp,packed,L.json_bytes(env)))
        if anchor:db.execute('UPDATE handoff_claim_anchor SET issued_sha=? WHERE id=?',(L.sha(L.json_bytes(env)),g['id']))
        return view(find(db,org,g['workspace'],g['id']))

def _settle(root,org,ws,op,proof):
    with L.locked(root) as db:
        row=find(db,org,ws,op);b=json.loads(row['envelope'])['body'];state=row['state'];
        def unobserved():return dict(id=op,state='observation_unavailable',historical_state=state,new_assignment=row['new_assignment']) if state=='confirmed' else view(row)
        if state not in ('unknown','confirmed') or not isinstance(proof,dict):return unobserved()
        receipt=proof.get('receipt');current=proof.get('current');
        if not isinstance(receipt,dict) or not isinstance(current,dict):return unobserved()
        new=receipt.get('new_assignment');expected=dict(id=op,workspace=ws,employee=b['source']['im'],digest=L.sha(L.json_bytes(b)),source=b['source']['instance'],old_assignment=b['source_assignment'],destination=b['destination']['instance'],new_assignment=new)
        if receipt!=expected or not isinstance(new,str) or not re.fullmatch(UUID,new) or new==b['source_assignment'] or row['new_assignment'] not in (None,new):return unobserved()
        if set(current)!={'device','assignment'} or not isinstance(current['assignment'],str) or not re.fullmatch(UUID,current['assignment']):return unobserved()
        if current['device'] is not None and (not isinstance(current['device'],str) or not re.fullmatch(ID,current['device'])):return unobserved()
        result='confirmed' if current==dict(device=expected['destination'],assignment=new) else 'superseded'
        db.execute('UPDATE handoff_intents SET state=?,new_assignment=? WHERE id=? AND state=?',(result,new,op,state));return view(find(db,org,ws,op))

def dispatch(root,org,workspace,op,submit):
    with L.locked(root) as db:
        row=find(db,org,workspace,op)
        if row['state']!='prepared':return view(row)
        env=json.loads(row['envelope']);b=env['body'];t=b['destination'];ts=L.now(db);lease=db.execute('SELECT * FROM authority WHERE tenant=? AND employee=?',(org,t['employee'])).fetchone();L.require(lease and lease['target']==L.json_bytes(t) and lease['gen']==b['generation'] and not lease['retired'] and lease['expiry']==b['expires_ms'] and b['starts_ms']<=ts<b['expires_ms'],'LEASE_INVALID');db.execute("UPDATE handoff_intents SET state='unknown' WHERE id=? AND state='prepared'",(op,))
    # One attempt, after COMMIT. A rejected/ambiguous/missing receipt is never permission to send again.
    try:proof=submit(dict(body=b,signature=env['signature']))
    except Exception:proof=None
    return _settle(root,org,workspace,op,proof)

def verify(root,org,workspace,op,observe):
    with L.locked(root) as db:
        row=find(db,org,workspace,op)
        if row['state'] not in ('unknown','confirmed'):return view(row)
    try:proof=observe(op)
    except Exception:proof=None
    # A failed read does not establish current placement; a historical receipt is not a live health check.
    return _settle(root,org,workspace,op,proof)
