"""Local-only data-profile lifecycle. Never executes package content or delivers messages.
See README.md for trust roots, independent digest approval and non-restorable state.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

MAX_INPUT = 65536
MAX_TTL_MS = 300000
MAX_INT = 2**53-1


class Denied(Exception):
    def __init__(self, reason, checked_ms=None):
        self.result = {'error': reason}
        if checked_ms is not None:
            self.result['checked_ms'] = checked_ms


def require(ok, reason='FORMAT'):
    if not ok:
        raise Denied(reason)


def exact(obj, fields):
    require(isinstance(obj, dict) and set(obj) == set(fields.split()))


def integer(x, low=1, high=MAX_INT):
    require(type(x) is int and low <= x <= high)


def match(x, pattern):
    require(isinstance(x, str) and re.fullmatch(pattern, x))


def json_bytes(obj, sort=True):
    return json.dumps(obj, sort_keys=sort, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def read_input():
    data = sys.stdin.buffer.read(MAX_INPUT+1)
    require(0 < len(data) <= MAX_INPUT)
    return json.loads(data.decode('utf-8'), object_pairs_hook=unique, parse_constant=lambda _: require(False))


def target(t):
    exact(t, 'tenant employee host instance im')
    for value in t.values():
        match(value, r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}')


def keys(k):
    exact(k, 'release lease')
    for v in k.values():
        match(v, '[0-9a-f]{64}')
    require(k['release'] != k['lease'])


def release(b):
    exact(b, 'type target generation sequence config_revision config_approval config profile')
    require(b['type'] == 'de-profile-release/1')
    target(b['target']); integer(b['generation']); integer(b['sequence']); integer(b['config_revision'])
    cfg = b['config']; exact(cfg, 'employee group host owner rules soul')
    for v in cfg.values():
        require(isinstance(v, str) and 0 < len(v.encode('utf-8')) <= 4096 and '\x00' not in v)
    for k in ('employee', 'group', 'host', 'owner'):
        match(cfg[k], r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}')
    t = b['target']; require(cfg['employee'] == t['employee'] and cfg['host'] == t['host'], 'BINDING')
    fixed = {k: cfg[k] for k in sorted(cfg)}  # pinned T05 review-store JSON.stringify contract
    require(sha(json_bytes([1,t['tenant'],t['employee'],b['config_revision'],fixed], False)) == b['config_approval'], 'CONFIG_APPROVAL')
    profile = b['profile']; exact(profile,'version data_schema')
    match(profile['version'], r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}'); integer(profile['data_schema'])


def lease(b):
    exact(b,'type target generation starts_ms expires_ms'); require(b['type'] == 'de-lease/1')
    target(b['target']); integer(b['generation']); integer(b['starts_ms']); integer(b['expires_ms'])
    require(0 < b['expires_ms']-b['starts_ms'] <= MAX_TTL_MS)


def notice(b):
    exact(b,'type target generation'); require(b['type'] == 'de-retire/1'); target(b['target']); integer(b['generation'])


def ed25519(body, *, private=None, public=None, signature=None):
    # Ed25519 one-shot needs a known input length. All temp paths are generated locally.
    with tempfile.TemporaryDirectory(prefix='de-sig-') as tmp:
        d = Path(tmp); (d/'message').write_bytes(json_bytes(body))
        args = ['/usr/bin/openssl','pkeyutl','-rawin','-in',str(d/'message')]
        if private is not None:
            args += ['-sign','-inkey',str(private.resolve()),'-passin','pass:']
        else:
            match(public, '[0-9a-f]{64}'); match(signature, '[0-9a-f]{128}')
            (d/'public.der').write_bytes(bytes.fromhex('302a300506032b6570032100'+public))
            (d/'sig').write_bytes(bytes.fromhex(signature))
            args += ['-verify','-pubin','-keyform','DER','-inkey',str(d/'public.der'),'-sigfile',str(d/'sig')]
        r = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           env={'PATH':'/usr/bin:/bin','LC_ALL':'C'}, timeout=4, check=False)
        if private is not None:
            require(r.returncode == 0 and len(r.stdout) == 64, 'SIGNER_UNAVAILABLE')
            return {'body':body,'signature':r.stdout.hex()}
        require(r.returncode == 0, 'SIGNATURE')
        return body


def verified(env, pub, validate):
    exact(env,'body signature'); body = ed25519(env['body'], public=pub, signature=env['signature']); validate(body)
    return body


def init(root, enrollment=None):
    if enrollment is not None:
        exact(enrollment,'target keys'); target(enrollment['target']); keys(enrollment['keys'])
    try:
        root.mkdir(mode=0o700)  # explicit, exclusive provisioning; never recreate on read/error
    except FileExistsError:
        raise Denied('ALREADY_EXISTS')
    db = sqlite3.connect(root/'anchor.sqlite')
    try:
        with db:
            db.execute('CREATE TABLE clock (id INTEGER PRIMARY KEY CHECK(id=1), floor_ms INTEGER NOT NULL)')
            db.execute('INSERT INTO clock VALUES (1,?)',(time.time_ns()//1000000,))
            if enrollment is None:
                db.execute('CREATE TABLE authority (tenant TEXT, employee TEXT, target BLOB NOT NULL, gen INTEGER NOT NULL, expiry INTEGER NOT NULL, retired INTEGER NOT NULL, PRIMARY KEY(tenant,employee))')
            else:
                db.execute('CREATE TABLE seat (id INTEGER PRIMARY KEY CHECK(id=1), enrollment BLOB NOT NULL, retired INTEGER NOT NULL, generation INTEGER NOT NULL, sequence INTEGER NOT NULL, digest TEXT NOT NULL, pair BLOB)')
                db.execute("INSERT INTO seat VALUES(1,?,0,0,0,'',NULL)",(json_bytes(enrollment),))
    finally:
        db.close()
    return {'initialized':'authority' if enrollment is None else 'seat'}


@contextmanager
def locked(root):
    db = sqlite3.connect((root/'anchor.sqlite').resolve().as_uri()+'?mode=rw', uri=True, timeout=4, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA trusted_schema=OFF'); db.execute('BEGIN IMMEDIATE'); db.execute('SAVEPOINT decision')
        try:
            yield db
        except Denied:
            # Commit only observed time; retain the lock across rejection and floor persistence.
            row = db.execute('SELECT floor_ms FROM clock WHERE id=1').fetchone()
            db.execute('ROLLBACK TO decision')
            if row is not None:
                db.execute('UPDATE clock SET floor_ms=max(floor_ms,?) WHERE id=1',(row[0],))
            db.execute('COMMIT'); raise
        db.execute('COMMIT')
    finally:
        db.close()


def now(db):
    ms = time.time_ns()//1000000
    floor = db.execute('SELECT floor_ms FROM clock WHERE id=1').fetchone()
    require(floor is not None,'STATE_UNAVAILABLE')
    if ms < floor[0]:
        raise Denied('CLOCK_ROLLBACK',ms)
    db.execute('UPDATE clock SET floor_ms=? WHERE id=1',(ms,))
    return ms


def control(op, root, keydir, n, t):
    target(t); integer(n, 1, MAX_TTL_MS if op == 'issue' else MAX_INT)
    with locked(root) as db:
        ts = now(db); who = (t['tenant'],t['employee'])
        row = db.execute('SELECT * FROM authority WHERE tenant=? AND employee=?',who).fetchone()
        if op == 'issue':
            if row and ts < row['expiry']:
                raise Denied('LEASE_OUTSTANDING',ts)  # revoke request alone never permits early handoff
            generation = row['gen']+1 if row else 1; integer(generation)
            b = dict(type='de-lease/1',target=t,generation=generation,starts_ms=ts,expires_ms=ts+n)
            signed = ed25519(b, private=keydir/'lease.pem')
            db.execute('INSERT OR REPLACE INTO authority VALUES(?,?,?,?,?,0)',(*who,json_bytes(t),generation,b['expires_ms']))
        else:
            require(row and row['gen'] == n and row['target'] == json_bytes(t),'BINDING')
            signed = ed25519(dict(type='de-retire/1',target=t,generation=n), private=keydir/'lease.pem')
            db.execute('UPDATE authority SET retired=1 WHERE tenant=? AND employee=?',who)
    return signed


def host(op, root, payload):
    with locked(root) as db:
        now(db)
        row = db.execute('SELECT * FROM seat WHERE id=1').fetchone(); require(row is not None,'STATE_UNAVAILABLE')
        enrollment = json.loads(row['enrollment']); t = enrollment['target']; trust = enrollment['keys']
        if op == 'retire':
            b = verified(payload, trust['lease'], notice); require(b['target'] == t,'BINDING')
            db.execute('UPDATE seat SET retired=max(retired,?) WHERE id=1',(b['generation'],))
            return {'retired_through':max(row['retired'],b['generation']),'target':t}
        if op == 'check':
            require(row['pair'] is not None,'INACTIVE'); payload = json.loads(row['pair'])
        exact(payload, 'lease release')
        l = verified(payload['lease'],trust['lease'],lease); r = verified(payload['release'],trust['release'],release)
        g = l['generation']; seq = r['sequence']; digest = sha(json_bytes(r))
        require(t == l['target'] == r['target'] and g == r['generation'],'BINDING')
        require(g > row['retired'],'REVOKED'); require(g >= row['generation'],'STALE_GENERATION')
        if g == row['generation']:
            require(seq >= row['sequence'],'STALE_RELEASE')
            require(seq != row['sequence'] or digest == row['digest'],'RELEASE_CONFLICT')
        require(r['profile']['data_schema'] == 1,'DATA_INCOMPATIBLE')  # no migrator; never touch client data
        ts = now(db)
        if ts < l['starts_ms']: raise Denied('NOT_YET_VALID',ts)
        if ts >= l['expires_ms']: raise Denied('EXPIRED',ts)
        if op == 'activate':
            db.execute('UPDATE seat SET generation=?, sequence=?, digest=?, pair=? WHERE id=1',(g,seq,digest,json_bytes(payload)))
        else:
            require((row['generation'],row['sequence'],row['digest']) == (g,seq,digest),'STATE_UNAVAILABLE')
        return dict(target=t,generation=g,sequence=seq,profile=r['profile'],release_sha256=digest,
                    config_approval=r['config_approval'],expires_ms=l['expires_ms'],checked_ms=ts)


def main():
    p = argparse.ArgumentParser(description=__doc__); subs = p.add_subparsers(dest='op',required=True)
    for name in ('authority-init','enroll','issue','revoke','seal','activate','check','retire'):
        sub = subs.add_parser(name)
        if name != 'seal': sub.add_argument('root',type=Path)
        if name in ('issue','revoke','seal'): sub.add_argument('keydir',type=Path)
        if name in ('issue','revoke'): sub.add_argument('ttl_ms' if name == 'issue' else 'generation',type=int)
        if name == 'seal': sub.add_argument('expected_sha256',help='independent approver digest of canonical release body')
    a = p.parse_args(); op = a.op
    if op == 'authority-init': return init(a.root)
    if op == 'check': return host(op,a.root,None)
    v = read_input()
    if op == 'enroll': return init(a.root,v)
    if op == 'seal':
        release(v); require(sha(json_bytes(v)) == a.expected_sha256,'APPROVAL_DIGEST'); return ed25519(v,private=a.keydir/'release.pem')
    if op in ('issue','revoke'): return control(op,a.root,a.keydir,a.ttl_ms if op == 'issue' else a.generation,v)
    return host(op,a.root,v)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        value = main(); rc = 0
    except Denied as e:
        value = e.result; rc = 2
    except (ValueError, TypeError, UnicodeError, RecursionError):
        value = {'error':'FORMAT'}; rc = 2
    except (OSError, sqlite3.Error, subprocess.SubprocessError):
        value = {'error':'STATE_UNAVAILABLE'}; rc = 2
    print(json.dumps(value, ensure_ascii=True, separators=(',',':'))); sys.exit(rc)
