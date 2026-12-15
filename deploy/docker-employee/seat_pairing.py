"""Root-only Docker bootstrap for the immutable targeted employee image."""
from contextlib import closing
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import seat
from seat import decode, enc, hex64, ident, need, private_read, put_new, root_dir, scope, sha

GRANT = Path('/pair-grant')
APPROVAL = GRANT / 'approval.json'
SESSIONS = GRANT / 'sessions.json'
ATTEMPT = GRANT / 'attempt.json'
DONE = GRANT / 'done.json'
APPROVAL_KEYS = {'target', 'revision', 'digest', 'public', 'owner', 'im_base', 'model_base'}
SESSION_KEYS = {'manage_session', 'member_session'}
BASE_NAMES = {APPROVAL.name, SESSIONS.name}
ALL_NAMES = BASE_NAMES | {ATTEMPT.name, DONE.name}
REQUEST = {'target', 'revision', 'digest'}
ERROR = 'PAIR_RECONCILE_REQUIRED'


def names(directory):
    return {p.name for p in directory.iterdir()}


def ro(directory):
    return bool(os.statvfs(directory).f_flag & os.ST_RDONLY)


def paths(*, boot_ro, grant_ro, new=False):
    need(os.geteuid() == 0, 'PAIR_APPROVAL')
    root_dir(seat.BOOT)
    root_dir(GRANT, None if new else 0o700)
    need(ro(seat.BOOT) == boot_ro and ro(GRANT) == grant_ro, 'PAIR_APPROVAL')


def secret(value):
    return type(value) is str and re.fullmatch('[A-Za-z0-9_-]{43}', value)


def checked_sessions(data):
    need(type(data) is dict and set(data) == SESSION_KEYS and all(secret(v) for v in data.values()) and
         data['manage_session'] != data['member_session'], 'PAIR_APPROVAL')
    return data


def checked_approval(data):
    need(type(data) is dict and set(data) == APPROVAL_KEYS, 'PAIR_APPROVAL')
    scope(data)
    need(hex64(data['public']) and ident(data['owner']) and data['owner'] != data['target']['employee'] and
         data['im_base'] == seat.IM_BASE and data['model_base'] == seat.MODEL_BASE, 'PAIR_APPROVAL')
    return data


def provision(req):
    paths(boot_ro=True, grant_ro=False, new=True)
    need(set(req) == APPROVAL_KEYS | SESSION_KEYS, 'FORMAT')
    approval = checked_approval({k: req[k] for k in APPROVAL_KEYS})
    sessions = checked_sessions({k: req[k] for k in SESSION_KEYS})
    need(not names(seat.BOOT) and not names(GRANT), 'PAIR_APPROVAL')
    GRANT.chmod(0o700)
    # Only the exclusive creator of the session leaf may publish the approval.
    # An interrupted write never turns a nonempty grant into a reusable slot.
    put_new(SESSIONS, sessions)
    put_new(APPROVAL, approval)
    return {'provisioned': True}


def local_approval(req):
    raw = private_read(APPROVAL)
    a = checked_approval(decode(raw))
    need(raw == enc(a) and enc(scope(req)) == enc(scope(a)) and req['owner'] == a['owner'], 'PAIR_APPROVAL')
    # Offline operations verify the presence and permissions of the separate
    # session leaf without reading the credential bytes.
    meta = SESSIONS.lstat()
    need(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_nlink == 1 and
         stat.S_IMODE(meta.st_mode) == 0o600 and 0 < meta.st_size <= 8192, 'PAIR_APPROVAL')
    return a, sha(raw)


def verified_ticket(req, approval, writing):
    ticket, sig = req['ticket'], req['signature']
    need(type(ticket) is dict and set(ticket) == REQUEST | {'format', 'owner', 'request_id', 'expires'} and
         ticket['format'] == ('de-pair/1' if writing else 'de-pair-status/1') and
         enc(scope(ticket)) == enc(scope(approval)) and ticket['owner'] == approval['owner'] and
         type(ticket['request_id']) is str and re.fullmatch('[a-f0-9]{32}', ticket['request_id']), 'PAIR_BINDING')
    now = time.time()
    need(type(ticket['expires']) is int and now < ticket['expires'] <= now + 90, 'PAIR_EXPIRED')
    need(type(sig) is str and re.fullmatch('[a-f0-9]{128}', sig), 'PAIR_SIGNATURE')
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(approval['public'])).verify(bytes.fromhex(sig), enc(ticket))
    except InvalidSignature:
        raise ValueError('PAIR_SIGNATURE') from None
    return ticket


def verify_registration(approval):
    # Read the original receiver's exact frozen registration as its owner.
    # Fork and drop before reading the UID-owned slot; no credential in memory yet.
    need(ro(seat.SIGNED), ERROR)
    pid = os.fork()
    if pid == 0:
        try:
            seat.drop()
            leaf = seat.slot(approval)
            seat.owned_dir(seat.BASE)
            seat.owned_dir(leaf)
            dbfile = leaf / 'registration.sqlite'
            s = dbfile.lstat()
            need(names(leaf) == {dbfile.name} and stat.S_ISREG(s.st_mode) and s.st_uid == seat.UID and
                 s.st_nlink == 1 and stat.S_IMODE(s.st_mode) == 0o600, ERROR)
            with closing(sqlite3.connect(dbfile.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
                rows = db.execute('SELECT id,reg,active FROM seat').fetchall()
                need(rows == [(1, enc(dict(scope(approval), public=approval['public'])).decode(), None)], ERROR)
        except BaseException:
            os._exit(2)
        os._exit(0)
    need(os.waitpid(pid, 0)[1] == 0, ERROR)


def claim(approval, approval_pin, request_id):
    return dict(scope(approval), approval_pin=approval_pin, owner=approval['owner'], request_id=request_id)


def public_receipt(approval, request_id, computer, room):
    return dict(scope(approval), format='de-paired/1', owner=approval['owner'], request_id=request_id,
                computer=computer, room=room)


def completed(approval, approval_pin, request_id=None):
    need(names(GRANT) == ALL_NAMES and names(seat.BOOT) == {'boot.json'}, ERROR)
    attempt = private_read(ATTEMPT)
    stored = decode(attempt)
    rid = stored.get('request_id') if type(stored) is dict else None
    need(type(rid) is str and re.fullmatch('[a-f0-9]{32}', rid) and
         (request_id is None or request_id == rid) and attempt == enc(claim(approval, approval_pin, rid)), ERROR)
    raw_boot = private_read(seat.BOOT / 'boot.json')
    b = seat.validate_boot(decode(raw_boot))
    need(raw_boot == enc(b) and secret(b['device_token']) and
         all(enc(b[k]) == enc(approval[k]) for k in ('target', 'revision', 'digest', 'public', 'im_base', 'model_base')), ERROR)
    receipt = public_receipt(approval, rid, b['computer'], b['room'])
    need(private_read(DONE) == enc(dict(receipt=receipt, boot_sha256=sha(raw_boot))), ERROR)
    return receipt


def pair(approval, approval_pin, ticket):
    rid = ticket['request_id']
    if names(GRANT) != BASE_NAMES or names(seat.BOOT):
        return completed(approval, approval_pin, rid)
    need({n for _, n in socket.if_nameindex()} == {'lo'}, ERROR)
    verify_registration(approval)
    from tenant_pairing_im import NativePairing
    sessions = checked_sessions(decode(private_read(SESSIONS)))
    im = NativePairing(approval, sessions['manage_session'], sessions['member_session'])
    need(time.time() < ticket['expires'], 'PAIR_EXPIRED')
    # O_EXCL and fsync file+directory are an irreversible fence before even
    # native preflight. An unknown or malformed attempt never runs native again.
    put_new(ATTEMPT, claim(approval, approval_pin, rid))
    im.check_principals()
    need(time.time() < ticket['expires'], 'PAIR_EXPIRED')
    computer, token = im.pair(rid)
    private = (im.manage, im.member, token)
    need(not any(v in computer for v in private), ERROR)
    im.check_assignment(computer, token)
    im.check_recipient()
    need(time.time() < ticket['expires'], 'PAIR_EXPIRED')
    room = im.direct()
    need(not any(v in room for v in private), ERROR)
    need(names(GRANT) == BASE_NAMES | {ATTEMPT.name} and not names(seat.BOOT), ERROR)
    b = seat.validate_boot(dict(scope(approval), public=approval['public'], computer=computer, room=room,
                                device_token=token, im_base=seat.IM_BASE, model_base=seat.MODEL_BASE))
    put_new(seat.BOOT / 'boot.json', b)
    receipt = public_receipt(approval, rid, computer, room)
    put_new(DONE, dict(receipt=receipt, boot_sha256=sha(enc(b))))
    return completed(approval, approval_pin, rid)


def run(mode, req):
    if mode == 'provision-pair':
        return provision(req)
    writing = mode == 'pair'
    paths(boot_ro=not writing, grant_ro=not writing)
    extra = {'public'} if mode == 'pair_approve' else {'op', 'ticket', 'signature'} if mode in ('pair', 'pair_status') else set()
    need(set(req) == REQUEST | {'owner'} | extra and (not extra or 'op' not in extra or req['op'] == mode), 'FORMAT')
    approval, pin = local_approval(req)
    if mode == 'pair_approve':
        need(req['public'] == approval['public'] and names(GRANT) == BASE_NAMES and not names(seat.BOOT), 'PAIR_APPROVAL')
        return {'approved': True}
    if mode == 'pair_ready':
        if names(GRANT) == BASE_NAMES and not names(seat.BOOT):
            return {'paired': False}
        completed(approval, pin)
        return {'paired': True}
    need(mode in ('pair', 'pair_status'), 'FORMAT')
    ticket = verified_ticket(req, approval, writing)
    if not writing:
        return completed(approval, pin, ticket['request_id'])
    return pair(approval, pin, ticket)
