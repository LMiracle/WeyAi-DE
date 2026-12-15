"""Owned, disposable PostgreSQL transport and frozen fixture inputs; no native API."""
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from native_evidence import (CAPTURE_ROLE, CAPTURE_SQL, ORIGIN_ROLE, ORIGIN_SQL, OriginalInputs, Pins)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FENCE = ROOT/'de-im/retirement-fence'
DB = 'fence_evidence_fixture'
ROOT_ROLE = 'fixture_owner'
ROLES = ('de_native_app', 'de_retire_worker', 'de_native_issuer', ORIGIN_ROLE, CAPTURE_ROLE)
ASSIGNMENT = '045cd8db-034b-4c9b-9608-ab3b674d1086'


def canon(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def public(key):
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def bind(statement, args):
    pieces = statement.split('%s')
    if len(pieces) != len(args)+1 or any(type(a) is not str or not re.fullmatch('[A-Za-z0-9_.-]{1,100}', a) for a in args):
        raise ValueError('fixture only binds safe ASCII literals')
    return pieces[0]+''.join("'"+a+"'"+p for a,p in zip(args, pieces[1:], strict=True))


class SqlError(Exception):
    def __init__(self, state, stage, diagnostic):
        super().__init__(state, stage, diagnostic)
        self.state = state


class Fixture:
    def __init__(self):
        self.cid = os.environ.get('DE_FENCE_EVIDENCE_CONTAINER', '')
        if not re.fullmatch('[a-f0-9]{64}', self.cid):
            raise RuntimeError('fixture requires the isolated runner container')
        claim = os.environ.get('DE_FENCE_EVIDENCE_CLAIM', '')
        if not re.fullmatch('[0-9a-f]{64}', claim) or not (HERE/'runs'/claim/'claim.json').is_file():
            raise RuntimeError('fixture requires a claimed execution')
        identity = subprocess.run(['docker', '--context', 'desktop-linux', 'container', 'inspect', '--format',
            '[{{json .Id}},{{json .HostConfig.NetworkMode}},{{json (index .Config.Labels "qa.weyai.de.fence-evidence")}}]',
            self.cid], capture_output=True, timeout=10, check=True)
        if json.loads(identity.stdout) != [self.cid, 'none', claim]:
            raise RuntimeError('not the claimed isolated container')
        self.docker = ['docker', '--context', 'desktop-linux', 'exec']
        self.passwords = {role: secrets.token_hex(24) for role in ROLES}
        self._tokens = [base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('=') for _ in range(2)]
        self._hashes = [base64.urlsafe_b64encode(hashlib.sha256(x.encode()).digest()).decode().rstrip('=') for x in self._tokens]
        self._sign = Ed25519PrivateKey.generate()
        self._executor = public(Ed25519PrivateKey.generate()).hex()

    def argv(self, role, database):
        base = self.docker+['-i', self.cid]
        if role == ROOT_ROLE:
            base += ['setpriv', '--reuid=11001', '--regid=11001', '--clear-groups']
        else:
            if role not in self.passwords:
                raise ValueError('unknown fixture principal')
            # Send the password over exec stdin, never to Docker argv/env.
            base += ['/bin/bash', '-c', 'IFS= read -r PGPASSWORD && export PGPASSWORD && exec "$@"', 'psql']
        return base+['/usr/lib/postgresql/16/bin/psql', '-XqAtw', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=verbose',
                     '-h', '/work/socket', '-U', role, '-d', database]

    def payload(self, role, sql):
        return ((self.passwords[role]+'\n' if role in self.passwords else '')+
                "SET statement_timeout='4s';\n"+sql+'\n').encode()

    def sql(self, role, sql, *, database=DB, stage='query'):
        p = subprocess.run(self.argv(role, database), input=self.payload(role, sql), capture_output=True, timeout=15)
        if p.returncode:
            stderr = p.stderr.decode('utf-8', 'replace')
            state = re.search(r'\b(?:ERROR|FATAL):\s+([A-Z0-9]{5}):', stderr)
            # PostgreSQL DETAIL/CONTEXT and SQL may contain credentials or history.
            first = next((l for l in stderr.splitlines() if re.search(r'\b(?:ERROR|FATAL):', l)), '')
            if not first:
                first = stderr.splitlines()[0] if stderr else ''
            for private in [*self.passwords.values(), *self._tokens, *self._hashes, 'isolated secret DM text']:
                first = first.replace(private, '[redacted]')
            raise SqlError(state[1] if state else 'psql-exit-'+str(p.returncode), stage, first[:240])
        return p.stdout.decode('utf-8').strip()

    def setup(self):
        for _ in range(30):
            try:
                self.sql(ROOT_ROLE, 'SELECT 1;', database='postgres', stage='readiness')
                break
            except SqlError as e:
                if 'No such file or directory' not in str(e) and 'starting up' not in str(e):
                    raise
                time.sleep(.2)
        else:
            raise RuntimeError('fixture PostgreSQL not ready')
        for role, password in self.passwords.items():
            self.sql(ROOT_ROLE, f"CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '{password}';", database='postgres', stage='role')
        self.sql(ROOT_ROLE, f'CREATE DATABASE {DB};', database='postgres', stage='database')
        migrations = ROOT/'de-im/.t02-cache/runtime/server/src/db/migrations'
        self.sql(ROOT_ROLE, (HERE/'fixture.sql').read_text('utf-8'), stage='tables')
        for name in ('0004-agent-runtime-assignment.ts', '0008-agent-provider-profile.ts'):
            self.sql(ROOT_ROLE, (migrations/name).read_text('utf-8').split('`', 2)[1], stage=name)
        self.sql(ROOT_ROLE, bind("UPDATE public.participants SET runtime_assignment_id=%s WHERE id='employee-a';", (ASSIGNMENT,)), stage='fixture_assignment')
        self.sql(ROOT_ROLE, (ROOT/'de-im/migrations/employee-targeted-pair.sql').read_text('utf-8'), stage='pair_schema')
        self.sql(ROOT_ROLE, "INSERT INTO public.de_employee_targeted_pair(company_id,employee_id,request_id,instance,host,owner_id,actor_id,computer_id) VALUES ('scope','employee-a','pair-a','instance-a','host-a','member-a','manager-a','device-a');\n"+
                 bind("INSERT INTO public.sessions VALUES (%s,'manager-a',clock_timestamp()+interval '3 minutes',clock_timestamp()),(%s,'member-a',clock_timestamp()+interval '3 minutes',clock_timestamp());", self._hashes), stage='prereqs')
        self.sql(ROOT_ROLE, f'GRANT CONNECT ON DATABASE {DB} TO '+','.join(ROLES)+'; GRANT SELECT,UPDATE ON public.messages TO de_native_app;', stage='grants')
        self.sql(ROOT_ROLE, (FENCE/'guard.sql').read_text('utf-8'), stage='guard')
        self.sql(ROOT_ROLE, "INSERT INTO de_guard.seats(workspace) VALUES ('scope');", stage='seat')
        self.sql(ROOT_ROLE, (FENCE/'native/isolation.sql').read_text('utf-8'), stage='native')
        self.sql(ROOT_ROLE, (FENCE/'evidence/coordination.sql').read_text('utf-8'), stage='coordination')
        version = self.sql(ROOT_ROLE, 'SHOW server_version;')
        print('POSTGRES', version, 'local Unix socket, SCRAM for restricted roles, pinned image', flush=True)

    def inputs(self):
        realm = self.sql(ROOT_ROLE, "SELECT encode(sha256(convert_to(jsonb_build_array(s.system_identifier::text,d.oid::text,d.datname)::text,'UTF8')),'hex') FROM pg_control_system() s, pg_database d WHERE d.datname=current_database();")
        layout = self.sql(ROOT_ROLE, 'SELECT de_evidence.layout();')
        # The expected pin is separately derived from the original fixture enrollment, not from the arm output.
        admission = digest(json.dumps(['manager-a','member-a','pair-a',ASSIGNMENT,*self._hashes]).encode())
        s = dict(deployment=dict(tenant='tenant-a', workspace='scope', employee='employee-a', host='host-a', instance='instance-a',
                                 revision=1, digest='a1'*32, computer='device-a', room='direct-a'),
                 container_id='b2'*32, image_id='sha256:'+'c3'*32, generation='d4'*16, resources_sha256='e5'*32)
        g = dict(format='de-docker-im-grant/1', snapshot_sha256=digest(canon(s)), grant_id='a6'*16,
                 public=public(self._sign).hex(), executor_public=self._executor, owner='member-a', manager='manager-a',
                 engine_id='fixture-engine', relay_id='b7'*32, relay_started_at='2025-01-01T00:00:00Z',
                 sessions_sha256=digest(canon(dict(manage_session=self._tokens[0], member_session=self._tokens[1]))))
        t = dict(format='de-docker-retire/1', snapshot=s, request_id='c8'*16, grant_id=g['grant_id'], expires=int(time.time())+89)
        return Pins('scope', realm, layout, admission, public(self._sign)), OriginalInputs(canon(s), canon(g), self._action(t))

    def _action(self, t):
        return canon(dict(ticket=t, signature=self._sign.sign(canon(t)).hex()))

    def changed_ticket(self, inp, **changes):
        return inp._replace(action=self._action(json.loads(inp.action)['ticket'] | changes))

    def changed_grant(self, inp, gid):
        return self.changed_ticket(inp._replace(grant=canon(json.loads(inp.grant) | {'grant_id': gid})), grant_id=gid)

    def changed_host(self, inp):
        s = json.loads(inp.snapshot)
        s['deployment']['host'] = 'host-b'
        g = json.loads(inp.grant) | {'snapshot_sha256': digest(canon(s))}
        return self.changed_ticket(inp._replace(snapshot=canon(s), grant=canon(g)), snapshot=s)

    def arm(self, inp, pins):
        d = json.loads(inp.snapshot)['deployment']
        t, g = json.loads(inp.action)['ticket'], json.loads(inp.grant)
        args = (d['workspace'],d['tenant'],d['employee'],d['computer'],d['room'],d['host'],d['instance'],
                t['request_id'],g['grant_id'],*(digest(raw) for raw in inp),pins.realm_sha256,pins.role_layout_sha256,
                g['manager'],g['owner'],'pair-a',ASSIGNMENT,*self._hashes,'ff'*32)
        row = json.loads(self.sql('de_native_issuer', bind('SELECT de_evidence.arm('+','.join('%s' for _ in args)+');', args), stage='arm'))
        return row['lease_id'], row['epoch']

    def admin_observed(self):
        return json.loads(self.sql(ROOT_ROLE, "SELECT jsonb_build_object('lease_id',lease_id,'epoch',epoch,'workspace',workspace,'realm_sha256',realm_sha256,'committed_at',to_char(pg_xact_commit_timestamp(xmin) AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')) FROM de_evidence.origin;"))

    def observe(self, role, statement, args):
        if (role, statement) not in ((ORIGIN_ROLE, ORIGIN_SQL), (CAPTURE_ROLE, CAPTURE_SQL)):
            raise ValueError('not a pinned observation')
        before = time.time_ns()
        result = self.sql(role, bind(statement, args)+';', stage='observe')
        after = time.time_ns()
        row = json.loads(result) if result else None
        if role == CAPTURE_ROLE and row:
            from datetime import datetime, timezone
            db_stamp = datetime.fromisoformat(row['observed_at'][:-1]).replace(tzinfo=timezone.utc)
            print('CAPTURE_CLOCK', before, row['observed_at'], after,
                  'offset_ns=', int(db_stamp.timestamp()*1_000_000_000)-before,
                  'role=', row['capture_role'], 'challenge_match=', row['challenge_sha256']==digest(args[-1].encode()), flush=True)
        return row

    @contextmanager
    def busy_writer(self, sibling=False, lock_only=False):
        role = 'de_native_app'
        p = subprocess.Popen(self.argv(role, DB), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        ident = 'sibling' if sibling else 'original'
        timer = threading.Timer(25, p.kill)
        timer.start()
        try:
            statement = ("SELECT id FROM public.messages WHERE id='"+ident+"' FOR UPDATE;" if lock_only else
                         "UPDATE public.messages SET body='uncommitted fixture only' WHERE id='"+ident+"' RETURNING id;")
            p.stdin.write(self.payload(role, 'BEGIN; '+statement))
            p.stdin.flush()
            if p.stdout.readline().decode().strip() != ident:
                raise RuntimeError('fixture writer did not actually touch the row')
            yield
        finally:
            try:
                p.stdin.write(b'ROLLBACK;\n\\q\n')
                p.stdin.flush()
                p.communicate(timeout=8)
            except (subprocess.TimeoutExpired, BrokenPipeError):
                p.kill()
                p.communicate()
            finally:
                timer.cancel()
            if p.returncode != 0:
                raise RuntimeError('fixture writer exit '+str(p.returncode))

    def read_native_pins(self):
        return self.sql(ROOT_ROLE, "SELECT de_native.check_pins('scope');") == 't'

    def drift_pin(self):
        self.sql(ROOT_ROLE, "BEGIN; ALTER TABLE public.sessions DISABLE TRIGGER de_native_pins; UPDATE public.sessions SET expires_at=clock_timestamp()-interval '1 second' WHERE user_id='manager-a'; ALTER TABLE public.sessions ENABLE TRIGGER de_native_pins; COMMIT;")

    def remove_origin(self):
        self.sql(ROOT_ROLE, "DELETE FROM de_evidence.origin WHERE workspace='scope';")
