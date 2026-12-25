"""KB-only directory. Never accept an internal tenant or owner as caller identity."""
import json
import os
import re

from provider16 import MODEL, crypto, endpoint


def service_token(bootstrap):
    token = os.getenv('DE_KB_DIRECTORY_TOKEN', '')
    if not re.fullmatch('[!-~]{32,}', token) or token in (bootstrap, os.getenv('DE_INTERNAL_TOKEN')):
        return None
    return token


def _verify(db, slot, profile, digest):
    tenant, employee = slot['tenant'], slot['id']
    url = endpoint(profile.get('weyEndpoint'))
    if not url or profile.get('modelName') != MODEL:
        raise ValueError('FORBIDDEN')
    managed = db.execute('SELECT 1 FROM fleet.platform_route16 WHERE id=1').fetchone()
    if not managed and url != os.getenv('DE_WEYTOKEN_URL'):
        raise ValueError('FORBIDDEN')
    row = db.execute('SELECT packet,fingerprint FROM fleet.employee_grants16 WHERE tenant=? AND employee=?',
                     (tenant, employee)).fetchone()
    if not row:
        raise ValueError('FORBIDDEN')
    try:
        crypto('verify-kb', scope=[tenant, employee, 'gpt-6.2-sol', url],
               packet=json.loads(row['packet']), fingerprint=row['fingerprint'], key_sha256=digest)
    except (ValueError, TypeError):
        raise ValueError('FORBIDDEN') from None


def _active_placement(db, slot, upstream):
    row = db.execute('SELECT * FROM fleet.placements20 WHERE tenant=? AND employee=?',
                     (slot['tenant'], slot['id'])).fetchone()
    if not row or row['stage'] != 'running':
        return False
    if 'kbpolicy' in row.keys() and row['kbpolicy'] is not None:
        policy = json.loads(row['kbpolicy'])
        if policy is not None:
            return (isinstance(policy, dict) and policy.get('org') == upstream
                    and policy.get('employee') == slot['id'] and policy.get('tenant') == slot['tenant'])
    return True


def lookup(org, body):
    fields = {'org_id', 'user_id'}
    worker = set(body) == fields | {'employee_id', 'key_sha256'}
    if not worker and set(body) != fields:
        raise ValueError('INVALID_REQUEST')
    if not all(isinstance(v, str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', v)
               for v in body.values()):
        raise ValueError('INVALID_REQUEST')
    if worker and not re.fullmatch('[a-f0-9]{64}', body['key_sha256']):
        raise ValueError('INVALID_REQUEST')

    # Read the actor, owner binding, current lifecycle and grant in one snapshot.
    with org._tx() as db:
        db.execute('ATTACH DATABASE ? AS fleet', (str(org.fleet_path),))
        actor = db.execute('''SELECT p.id,p.org FROM im_wey w JOIN org16_people p ON p.id=w.person
            JOIN tenants t ON t.org=p.org WHERE w.orgKey=? AND w.userKey=? AND p.role='member'
            AND p.enabled=1 AND t.enabled=1''', (body['org_id'], body['user_id'])).fetchone()
        if not actor:
            raise ValueError('FORBIDDEN')
        rows = db.execute('''SELECT s.id,s.tenant,s.profile FROM fleet.slots s
            JOIN org16_people p ON p.id=s.owner AND p.org=s.tenant
            JOIN im_wey w ON w.person=p.id WHERE s.tenant=? AND w.orgKey=?
            AND p.enabled=1 AND p.role='member' AND s.status='running' AND s.modelGrant='granted'
            AND (? IS NULL OR (s.id=? AND s.owner=?)) ORDER BY s.rowid''',
            (actor['org'], body['org_id'], body.get('employee_id'), body.get('employee_id'), actor['id']))
        employees = []
        for slot in rows:
            profile = json.loads(slot['profile'])
            if profile.get('nodeId') and not _active_placement(db, slot, body['org_id']):
                continue
            if worker:
                _verify(db, slot, profile, body['key_sha256'])
            employees.append(dict(id=slot['id'], name=profile['name']))
        if worker and not employees:
            raise ValueError('FORBIDDEN')
        return dict(employees=employees)
