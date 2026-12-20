"""Internal DE-Server projection. Only a single ordered sender may push to IM."""
import hashlib
import json


def fingerprint(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class DirectoryBridge:
    def __init__(self, org):
        self.org = org
        with org._tx(True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS im16_ack(org TEXT PRIMARY KEY, digest TEXT NOT NULL)')

    def snapshot(self, tenant):
        with self.org._tx() as db:
            t = db.execute('SELECT name,enabled FROM tenants WHERE org=?', (tenant,)).fetchone()
            if not t:
                raise ValueError('NOT_FOUND')
            rows = db.execute("""SELECT p.id,p.name,p.department,p.enabled,c.subject_hash
                FROM org16_people p LEFT JOIN org16_credentials c
                ON c.person=p.id AND c.issuer='local'
                WHERE p.org=? AND p.role='member' ORDER BY p.id""", (tenant,))
            departments={r['id']:(r['name'],r['parent']) for r in db.execute('SELECT id,name,parent FROM org16_departments WHERE org=?',(tenant,))}
            def department_path(key):
                names=[];seen=set()
                while key in departments and key not in seen:
                    seen.add(key);name,key=departments[key];names.append(name)
                return ' / '.join(reversed(names))
            members = []
            for row in rows:
                active = bool(t['enabled'] and row['enabled'] and row['subject_hash'])
                member = dict(id=row['id'], name=row['name'], department=row['department'], departmentPath=department_path(row['department']), active=active)
                if active:
                    member['credentialHash'] = row['subject_hash']
                    link=db.execute('SELECT orgKey,userKey,revision FROM im_wey WHERE person=?',(row['id'],)).fetchone()
                    if link:
                        member.update(weySubject=hashlib.sha256(('wey:'+link[0]+':'+link[1]).encode()).hexdigest(),weyRevision=link[2])
                members.append(member)
            return dict(tenant=tenant, name=t['name'], members=members)

    def pending(self):
        with self.org._tx() as db:
            rows = db.execute('SELECT t.org,a.digest FROM tenants t LEFT JOIN im16_ack a ON a.org=t.org').fetchall()
        return [key for key, digest in rows if digest != fingerprint(self.snapshot(key))]

    def push(self, tenant, send):
        payload = self.snapshot(tenant)
        with self.org._tx(True) as db:
            db.execute('DELETE FROM im16_ack WHERE org=?', (tenant,))
        send(payload)
        self.ack(payload)

    def ack(self, payload):
        with self.org._tx(True) as db:
            db.execute('INSERT OR REPLACE INTO im16_ack VALUES(?,?)', (payload['tenant'],fingerprint(payload)))
