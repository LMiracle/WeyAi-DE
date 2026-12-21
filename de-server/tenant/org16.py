"""Single platform operator; tenant members retain independent IM identities."""
import secrets
import sqlite3
from contextlib import contextmanager

if __package__:
    from .store import Store, digest, ident, text
else:
    from store import Store, digest, ident, text


_SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS org16_departments(
       org TEXT NOT NULL REFERENCES tenants(org), id TEXT NOT NULL, name TEXT NOT NULL,
       parent TEXT, PRIMARY KEY(org,id),
       FOREIGN KEY(org,parent) REFERENCES org16_departments(org,id))''',
    '''CREATE TABLE IF NOT EXISTS org16_people(
       id TEXT PRIMARY KEY, org TEXT REFERENCES tenants(org), name TEXT NOT NULL,
       role TEXT NOT NULL CHECK(role IN ('platform','admin','member')),
       department TEXT, enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
       CHECK((role='platform') = (org IS NULL)),
       CHECK((role='member') = (department IS NOT NULL)),
       FOREIGN KEY(org,department) REFERENCES org16_departments(org,id))''',
    '''CREATE TABLE IF NOT EXISTS im_wey(person TEXT PRIMARY KEY REFERENCES org16_people(id),orgKey TEXT,userKey TEXT,revision TEXT, UNIQUE(orgKey,userKey))''',
    '''CREATE TABLE IF NOT EXISTS org16_credentials(
       issuer TEXT NOT NULL, subject_hash TEXT NOT NULL,
       person TEXT NOT NULL REFERENCES org16_people(id), PRIMARY KEY(issuer,subject_hash))''',
)

# Only the local issuer is active. A future MaaS adapter must verify its subject
# independently, then apply the same current membership and tenant checks.
_OPERATIONS = {
    'bindWey': {'tenantId','id','orgId','userId'},
    'createTenant': {'name'},
    'deleteTenant': {'id'},
    'createDepartment': {'tenantId', 'name', 'parent'},
    'createMember': {'tenantId', 'name', 'department'},
    'moveMember': {'tenantId', 'id', 'department'},
    'setMember': {'tenantId', 'id', 'active'},
}


def _hash(token):
    if not isinstance(token, str) or not token.strip() or len(token) > 4096:
        raise ValueError('FORBIDDEN')
    try:
        return digest(token.encode('utf-8'))
    except UnicodeError:
        raise ValueError('FORBIDDEN') from None


def _issue_member(db, org, name, department):
    person = secrets.token_hex(16)
    token = secrets.token_urlsafe(32)
    db.execute('INSERT INTO org16_people(id,org,name,role,department) VALUES(?,?,?,?,?)',
               (person, org, name, 'member', department))
    db.execute("INSERT INTO org16_credentials VALUES('local',?,?)", (_hash(token), person))
    return {'id': person, 'token': token}


def _rows(db, sql, params):
    return [dict(row, active=bool(row['active'])) for row in db.execute(sql, params)]


class Org:
    def __init__(self, path, bootstrap_token, *, fleet_path=None):
        self.store = Store(path)
        self.fleet_path = fleet_path
        with self._tx(True) as db:
            for statement in _SCHEMA:
                db.execute(statement)
            if not db.execute('SELECT 1 FROM org16_people LIMIT 1').fetchone():
                if db.execute('SELECT 1 FROM tenants LIMIT 1').fetchone():
                    raise ValueError('BOOTSTRAP_REQUIRES_EMPTY_DIRECTORY')
                db.execute("INSERT INTO org16_people(id,name,role) VALUES('platform','平台管理员','platform')")
                db.execute("INSERT INTO org16_credentials VALUES('local',?,'platform')", (_hash(bootstrap_token),))

    @contextmanager
    def _tx(self, write=False):
        try:
            with self.store.tx(write) as db:
                yield db
        except sqlite3.Error:
            raise ValueError('STORAGE_ERROR') from None

    @staticmethod
    def _auth(db, token):
        row = db.execute('''SELECT p.role,p.org AS tenant,p.id,p.name
            FROM org16_credentials c JOIN org16_people p ON p.id=c.person
            LEFT JOIN tenants t ON t.org=p.org
            WHERE c.issuer='local' AND c.subject_hash=? AND p.enabled=1
              AND ((p.role='platform' AND p.id='platform') OR (t.enabled=1 AND p.role='member'))''',
                         (_hash(token),)).fetchone()
        if not row:
            raise ValueError('FORBIDDEN')
        return dict(row)

    def auth(self, token):
        with self._tx() as db:
            return self._auth(db, token)

    @classmethod
    def _operator(cls, db, token, body):
        actor = cls._auth(db, token)
        if actor['role'] != 'platform':
            raise ValueError('FORBIDDEN')
        if not isinstance(body, dict):
            raise ValueError('INVALID_REQUEST')
        if 'tenantId' in body:
            tenant = ident(body['tenantId'])
            if not db.execute('SELECT 1 FROM tenants WHERE org=? AND enabled=1', (tenant,)).fetchone():
                raise ValueError('NOT_FOUND')
            actor['tenant'] = tenant
        return actor

    def scoped_operator(self, token, body):
        with self._tx() as db:
            actor = self._operator(db, token, body)
            if actor['tenant'] is None:
                raise ValueError('INVALID_REQUEST')
            return actor

    @staticmethod
    def _state(db, org):
        if org is None:
            tenants = [dict(row) for row in db.execute(
                'SELECT org AS id,name FROM tenants WHERE enabled=1 ORDER BY rowid')]
            return dict(tenants=tenants, departments=[], members=[])
        tenants = _rows(db, 'SELECT org AS id,name,enabled AS active FROM tenants WHERE org=?', (org,))
        members = _rows(db, '''SELECT id,name,org AS tenant,department,enabled AS active
                            FROM org16_people WHERE org=? AND role='member' ORDER BY rowid''', (org,))
        for member in members:
            bound=db.execute('SELECT orgKey,userKey FROM im_wey WHERE person=?',(member['id'],)).fetchone()
            if bound:member.update(weyOrg=bound[0],weyUser=bound[1])
        departments = _rows(db, '''SELECT id,name,org AS tenant,parent,1 AS active
                                FROM org16_departments WHERE org=? ORDER BY rowid''', (org,))
        return dict(tenants=tenants, departments=departments, members=members)

    @staticmethod
    def _department(db, org, value):
        key = ident(value)
        if not db.execute('SELECT 1 FROM org16_departments WHERE org=? AND id=?', (org, key)).fetchone():
            raise ValueError('NOT_FOUND')
        return key

    def dispatch(self, token, op, body):
        # Acquire the write lock before resolving authority, including on other processes.
        with self._tx(op != 'state') as db:
            actor = self._operator(db, token, body)
            org = actor['tenant']
            if not isinstance(op, str):
                raise ValueError('INVALID_REQUEST')
            if op == 'state':
                if body.keys() - {'tenantId'}:
                    raise ValueError('INVALID_REQUEST')
                return self._state(db, org)
            if op not in _OPERATIONS:
                raise ValueError('INVALID_OPERATION')
            fields = _OPERATIONS[op]
            if body.keys() - fields or fields - {'parent'} - body.keys():
                raise ValueError('INVALID_REQUEST')
            if op == 'deleteTenant':
                key = ident(body['id'])
                if not db.execute('UPDATE tenants SET enabled=0 WHERE org=? AND enabled=1', (key,)).rowcount:
                    raise ValueError('NOT_FOUND')
                # The console serializes reservation and deletion. Hold the fleet
                # snapshot through commit; any non-retired slot rolls back deletion.
                fleet = self.fleet_path or self.store.path.with_name('fleet.sqlite')
                if self.fleet_path is not None or fleet.exists():
                    db.execute('ATTACH DATABASE ? AS fleet', (str(fleet),))
                    if db.execute("SELECT 1 FROM fleet.slots WHERE tenant=? AND status!='retired' LIMIT 1",
                                  (key,)).fetchone():
                        raise ValueError('ACTIVE_EMPLOYEES')
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='node_default42'").fetchone():
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name='nodetasks20'").fetchone() and db.execute("SELECT 1 FROM nodetasks20 WHERE tenant=? AND status='pending'",(key,)).fetchone():raise ValueError('NODE_BUSY')
                    db.execute('UPDATE node_default42 SET enabled=0 WHERE tenant=?',(key,))
                    db.execute('DELETE FROM node_access42 WHERE tenant=?',(key,))
                    db.execute("UPDATE node_prepare42 SET stage='cancelled' WHERE tenant=?",(key,))
                    db.execute('UPDATE nodes20 SET revoked=1 WHERE tenant=? AND public_key IS NULL',(key,))
                return {'id': key}
            if op.startswith('create'):
                name = text(body['name'], 80, True).strip()
                key = secrets.token_hex(16)
                if op == 'createTenant':
                    db.execute('INSERT INTO tenants(org,name,workspace,enabled) VALUES(?,?,?,1)', (key, name, key))
                    return {'id': key}
                if op == 'createDepartment':
                    parent = body.get('parent')
                    if parent not in (None, ''):
                        parent = self._department(db, org, parent)
                    db.execute('INSERT INTO org16_departments VALUES(?,?,?,?)', (org, key, name, parent or None))
                    return {'id': key}
                return _issue_member(db, org, name, self._department(db, org, body['department']))

            key = ident(body['id'])
            if op=='bindWey':
                if not db.execute("SELECT 1 FROM org16_people WHERE id=? AND org=? AND role='member'",(key,org)).fetchone():raise ValueError('NOT_FOUND')
                ext,user=body['orgId'],body['userId']
                db.execute('DELETE FROM im_wey WHERE person=?',(key,))
                if ext!='' or user!='':
                    ident(ext);ident(user)
                    if db.execute('SELECT 1 FROM im_wey w JOIN org16_people p ON w.person=p.id WHERE (p.org=? AND w.orgKey<>?) OR (p.org<>? AND w.orgKey=?)',(org,ext,org,ext)).fetchone():raise ValueError('ORG_CONFLICT')
                    try:db.execute('INSERT INTO im_wey VALUES(?,?,?,?)',(key,ext,user,secrets.token_hex(16)))
                    except sqlite3.IntegrityError:raise ValueError('ACCOUNT_BOUND') from None
                return dict(id=key)
            if op == 'moveMember':
                dept = self._department(db, org, body['department'])
                result = db.execute("UPDATE org16_people SET department=? WHERE org=? AND id=? AND role='member'",
                                    (dept, org, key))
            else:
                active = body['active']
                db.execute('UPDATE im_wey SET revision=? WHERE person=?',(secrets.token_hex(16),key))
                if type(active) is not bool:
                    raise ValueError('INVALID_REQUEST')
                result = db.execute("UPDATE org16_people SET enabled=? WHERE org=? AND id=? AND role='member'",
                                    (active, org, key))
            if not result.rowcount:
                raise ValueError('NOT_FOUND')
            return {'id': key}
