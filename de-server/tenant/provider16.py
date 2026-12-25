"""Per-employee WeyToken custody. Plaintext enters Node via stdin only."""
import json
import os
import re
import sqlite3
import subprocess
from urllib.parse import urlsplit

COMMAND = ['/usr/bin/node', '/enterprise/grant16.mjs']
MODEL = 'openai/gpt-6.2-sol'


def endpoint(url):
    if not isinstance(url,str) or len(url)>300:return ''
    if not re.fullmatch(r'https://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::[1-9][0-9]{0,4})?/v1', url):
        return ''
    try:
        parts = urlsplit(url)
        if parts.port == 0 or not parts.hostname or '..' in parts.hostname or parts.hostname.startswith('.'):
            return ''
    except ValueError:
        return ''
    return url


def crypto(op, **args):
    try:
        proc = subprocess.run([*COMMAND, op], input=json.dumps(args).encode(), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=6, check=True)
        if op in ('verify', 'verify-kb'):
            if proc.stdout != b'ok':raise ValueError()
            return
        result = json.loads(proc.stdout)
        packet, fingerprint = result['packet'], result['fingerprint']
        if set(packet) != {'iv','data','tag'} or not re.fullmatch('[0-9a-f]{64}',fingerprint):raise ValueError()
        return json.dumps(packet), fingerprint
    except (KeyError, TypeError, OSError, ValueError, subprocess.SubprocessError):
        raise ValueError('KEY_UNAVAILABLE') from None


def recipient(node,tenant=None):
    from pathlib import Path
    try:
        if not re.fullmatch('[a-f0-9]{32}',node):raise ValueError()
        root=Path(os.environ['DE_NODE_PUBLIC_KEYS'])
        if not root.is_absolute():raise ValueError()
        if tenant is not None and not re.fullmatch('[a-f0-9]{32}',tenant):raise ValueError()
        path=root/(node+('.'+tenant if tenant else '')+'.pub')
        if path.is_symlink() or not path.is_file() or path.stat().st_size>66:raise ValueError()
        value=path.read_text(encoding='ascii').strip()
        if not re.fullmatch('[0-9a-f]{64}',value) or int(value,16)==0:raise ValueError()
        return value
    except (ValueError,OSError,KeyError):raise ValueError('NODE_KEY_UNAVAILABLE') from None


class Provider:
    from typing import Callable,Optional
    recipient_resolver: Optional[Callable[[str,str],str]]=None
    def execution_recipient(self,tenant,node):
        resolve=self.recipient_resolver
        return resolve(tenant,node) if resolve else recipient(node)

    def __init__(self, fleet):
        self.fleet = fleet
        with fleet.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS employee_grants16(
                employee TEXT PRIMARY KEY, tenant TEXT NOT NULL,
                packet TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE)""")

            db.execute('CREATE TABLE IF NOT EXISTS platform_route16(id INTEGER PRIMARY KEY CHECK(id=1),url TEXT NOT NULL)')

    def route(self):
        with self.fleet.transaction() as db:
            row=db.execute('SELECT url FROM platform_route16 WHERE id=1').fetchone()
        return endpoint(row[0] if row else os.getenv('DE_WEYTOKEN_URL',''))

    def managed(self):
        with self.fleet.transaction() as db:
            return bool(db.execute('SELECT 1 FROM platform_route16').fetchone())

    def state(self):
        return dict(name='WeyToken', url=self.route())

    def configure(self,body):
        if set(body)!={'url'} or not isinstance(body['url'],str):raise ValueError('INVALID_REQUEST')
        url=endpoint(body['url'].strip().removesuffix('/'))
        if not url:raise ValueError('INVALID_BASE_URL')
        with self.fleet.transaction() as db:
            db.execute('INSERT OR REPLACE INTO platform_route16 VALUES(1,?)',(url,))
        return self.state()

    def reserve(self, tenant, owner, profile, eligible, key):
        import secrets
        if type(key) is not str or not re.fullmatch(r'[!-~]{8,4096}', key):
            raise ValueError('INVALID_API_KEY')
        employee = 'e' + secrets.token_hex(10)
        packet, fingerprint = crypto('employee', scope=[tenant,employee,'gpt-6.2-sol',profile['weyEndpoint']], apiKey=key)
        # Publish the reservation and grant together. Retain uniqueness even after retirement.
        try:
            with self.fleet.transaction() as db:
                busy = {r[0] for r in db.execute("SELECT url FROM slots WHERE status!='retired'")}
                slot = next((s for s in self.fleet.slots if s in eligible and s not in busy), None)
                if profile.get('nodeId'):slot='node:'+profile['nodeId']+':'+profile['requestId']
                if not slot:raise ValueError('NO_CAPACITY')
                db.execute('INSERT INTO employee_grants16 VALUES(?,?,?,?)', (employee,tenant,packet,fingerprint))
                db.execute('INSERT INTO slots(id,tenant,owner,url,profile,status) VALUES(?,?,?,?,?,?)',
                           (employee,tenant,owner,slot,json.dumps(profile),'pending'))
        except sqlite3.IntegrityError:
            raise ValueError('KEY_IN_USE') from None
        except sqlite3.Error:
            raise ValueError('STORAGE_ERROR') from None
        return employee

    def grant(self, tenant, employee, url):
        if not endpoint(url):raise ValueError('MODEL_DENIED')
        if not self.managed() and url!=self.route():raise ValueError('MODEL_DENIED')
        try:
            with self.fleet.transaction() as db:
                row = db.execute('SELECT packet,fingerprint FROM employee_grants16 WHERE tenant=? AND employee=?',
                                 (tenant,employee)).fetchone()
            if not row:raise ValueError('KEY_UNAVAILABLE')
            packet = json.loads(row[0])
            crypto('verify',scope=[tenant,employee,'gpt-6.2-sol',url],packet=packet,fingerprint=row[1])
            return packet
        except sqlite3.Error:
            raise ValueError('STORAGE_ERROR') from None
    def match_key(self,tenant,employee,route,key):
        if not isinstance(key,str):return False
        _,fp=crypto('employee',scope=[tenant,employee,'gpt-6.2-sol',route],apiKey=key)
        with self.fleet.transaction() as db:
            return bool(db.execute('SELECT 1 FROM employee_grants16 WHERE tenant=? AND employee=? AND fingerprint=?',(tenant,employee,fp)).fetchone())

    def migration_packet(self,tenant,employee,target_node):
        # Read custody, never an old worker's local wrapping secret. No grant mutation.
        slot=self.fleet.get(tenant,employee);profile=slot['profile']
        if slot['modelGrant']!='granted' or slot['status'] not in ('running','paused'):raise ValueError('FORBIDDEN')
        source=profile.get('nodeId')
        if not source or source==target_node:raise ValueError('ASSIGNMENT_MISMATCH')
        if profile.get('modelName')!=MODEL or not profile.get('weyEndpoint'):raise ValueError('NODE_MODEL_UNAVAILABLE')
        current=self.execution_recipient(tenant,source)
        if current!=profile.get('nodeRecipient'):raise ValueError('NODE_KEY_DRIFT')
        target=self.execution_recipient(tenant,target_node)
        if not target or target==current:raise ValueError('NODE_KEY_REUSE')
        packet=self.grant(tenant,employee,profile['weyEndpoint'])
        destination=dict(profile,nodeId=target_node,nodeRecipient=target)
        return target,self.node_grant(tenant,employee,destination,packet)

    def node_grant(self,tenant,employee,profile,packet):
        target=self.execution_recipient(tenant,profile['nodeId'])
        if target!=profile['nodeRecipient']:raise ValueError('NODE_KEY_DRIFT')
        args=dict(scope=[tenant,employee,'gpt-6.2-sol',profile['weyEndpoint']],packet=packet,target=target)
        try:
            p=subprocess.run([*COMMAND,'rewrap'],input=json.dumps(args).encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=6,check=True)
            result=json.loads(p.stdout)
            if set(result)!={'iv','data','tag','ephemeral'}:raise ValueError()
            return result
        except (ValueError,OSError,subprocess.SubprocessError):raise ValueError('NODE_KEY_UNAVAILABLE') from None