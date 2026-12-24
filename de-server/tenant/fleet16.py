"""Server-only slot registry; never persist runtime tokens or conversation data."""
import json
import secrets
import sqlite3
from contextlib import contextmanager


class Fleet:
    def __init__(self, path, slots):
        self.path, self.slots = path, tuple(slots)
        with self.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS slots(
                id TEXT PRIMARY KEY, tenant TEXT NOT NULL, owner TEXT NOT NULL,
                url TEXT NOT NULL, profile TEXT NOT NULL, status TEXT NOT NULL)''')
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS occupied ON slots(url) WHERE status!='retired'")

            if 'modelGrant' not in {r['name'] for r in db.execute('PRAGMA table_info(slots)')}:
                db.execute("ALTER TABLE slots ADD COLUMN modelGrant TEXT NOT NULL DEFAULT 'granted'")
            for row in db.execute('SELECT id,profile FROM slots').fetchall():
                profile=json.loads(row['profile'])
                if 'limit' in profile:
                    del profile['limit']
                    db.execute('UPDATE slots SET profile=? WHERE id=?',(json.dumps(profile),row['id']))

    def model(self, tenant, key, grant):
        with self.transaction() as db:
            row=db.execute('SELECT status,modelGrant FROM slots WHERE tenant=? AND id=?',(tenant,key)).fetchone()
            if not row:raise ValueError('NOT_FOUND')
            state,current=row
            allowed={'granted':('pending',),'pending':('pending','revoked'),'revoked':('granted',)}
            if state not in ('running','paused') or grant not in allowed[current]:raise ValueError('STALE')
            if grant=='revoked':state='paused'
            db.execute('UPDATE slots SET modelGrant=?,status=? WHERE tenant=? AND id=?',(grant,state,tenant,key))

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                yield db
        finally:
            db.close()

    def reserve(self, tenant, owner, profile, eligible=None):
        with self.transaction() as db:
            if profile.get('nodeId'):
                slot='node:'+profile['nodeId']+':'+profile['requestId']
                if db.execute('SELECT 1 FROM slots WHERE url=?',(slot,)).fetchone():raise ValueError('REQUEST_CONFLICT')
                key='e'+secrets.token_hex(10)
                db.execute('INSERT INTO slots(id,tenant,owner,url,profile,status) VALUES(?,?,?,?,?,?)',
                           (key,tenant,owner,slot,json.dumps(profile),'pending'))
                return key
            busy = {r[0] for r in db.execute("SELECT url FROM slots WHERE status!='retired'")}
            url = next((slot for slot in self.slots if slot not in busy and (eligible is None or slot in eligible)), None)
            if not url:
                raise ValueError('NO_CAPACITY')
            key = 'e' + secrets.token_hex(10)
            db.execute('INSERT INTO slots(id,tenant,owner,url,profile,status) VALUES(?,?,?,?,?,?)',
                       (key, tenant, owner, url, json.dumps(profile), 'pending'))
            return key

    def get(self, tenant, key):
        with self.transaction() as db:
            row = db.execute('SELECT * FROM slots WHERE tenant=? AND id=?', (tenant, key)).fetchone()
            if not row:
                raise ValueError('NOT_FOUND')
            return dict(dict(row), profile=json.loads(row['profile']))

    def active_grants(self):
        with self.transaction() as db:
            return [dict(row,profile=json.loads(row['profile'])) for row in db.execute(
                "SELECT * FROM slots WHERE status='running' AND modelGrant='granted'")]

    def list(self, tenant):
        with self.transaction() as db:
            rows = db.execute('SELECT * FROM slots WHERE tenant=? ORDER BY rowid', (tenant,))
            result = []
            for row in rows:
                profile = json.loads(row['profile'])
                result.append(dict(id=row['id'], **({'repository':[{k:r[k] for k in ('kind','name','version','sha256')} for r in profile['repository']],'repositoryTools':{r['name']:r.get('tools') or [r['tool']] for r in profile['repository'] if r['kind']=='plugin'}} if profile.get('repository') else {}), **({'nodeId':profile['nodeId']} if profile.get('nodeId') else {}), owner=row['owner'], modelGrant=row['modelGrant'], status=row['status'],
                                   skillRevision=profile.get('skillRevision',0),dshWorkspace=profile.get('dshWorkspace') is True,plugins=profile.get('plugins',[]),
                                   name=profile['name'], role=profile['role'], modelName=profile.get('modelName','qwen2.5:1.5b')))
            return result

    def update_skill(self,tenant,key,previous,profile):
        with self.transaction() as db:
            row=db.execute('SELECT profile,status FROM slots WHERE tenant=? AND id=?',(tenant,key)).fetchone()
            if not row or row['status']!='paused' or json.loads(row['profile'])!=previous:raise ValueError('STALE')
            db.execute('UPDATE slots SET profile=? WHERE tenant=? AND id=?',(json.dumps(profile),tenant,key))

    def change(self, tenant, key, before, after):
        with self.transaction() as db:
            row = db.execute('SELECT status FROM slots WHERE tenant=? AND id=?', (tenant, key)).fetchone()
            if not row:
                raise ValueError('NOT_FOUND')
            if row[0] != before or before == 'retired':
                raise ValueError('STALE')
            db.execute('UPDATE slots SET status=? WHERE tenant=? AND id=?', (after, tenant, key))
