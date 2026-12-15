"""DE-Server's once-only retirement handoff. Standard Docker targets are not implicitly capable.
The executor must independently re-check the same snapshot under its seat lock before stopping anything.
"""
import json
import secrets
import time
from pathlib import Path

import docker_control
import docker_departure_snapshot as snapshots
from store import Problem, canon, digest, need
from tenant_departure import CHECKS, EMPTY

FORMAT = 'de-docker-retire/1'
STATUS = 'de-docker-retire-status/1'
UNSUPPORTED = 'DOCKER_DEPARTURE_UNSUPPORTED'
CHANGED = snapshots.CHANGED

def fingerprint(s):return digest(canon(s).encode())

def executor(binding, *, status_only=False, resolve_reader=None):
    factory=resolve_reader if status_only and resolve_reader is not None else docker_control.make_target
    peer=factory(dict(binding))
    if status_only:
        need(not any(callable(getattr(peer,k,None)) for k in ('departure_execute','departure_admission')),409,UNSUPPORTED)
    methods=('departure_status',) if status_only else ('departure_snapshot','departure_admission','departure_execute','departure_status')
    need(getattr(peer,'docker_departure_protocol',None)==FORMAT and all(callable(getattr(peer,k,None)) for k in methods),409,UNSUPPORTED)
    return peer

def previous(db,org,emp,expected):
    old=db.execute('SELECT * FROM departures WHERE org=? AND employee=?',(org,emp)).fetchone()
    saved=db.execute('SELECT * FROM docker_departure_requests WHERE org=? AND employee=?',(org,emp)).fetchone()
    need(bool(old)==bool(saved),409,CHANGED)
    if old:
        need(saved['snapshot']==canon(expected) and old['deployment']==canon(expected.get('deployment')) and old['request_id']==saved['request_id'] and old['actor']==saved['actor'],409,CHANGED)
    return old,saved

def public(old):return dict(deployment=json.loads(old['deployment']),state=old['state'],checks=json.loads(old['checks']))

def sign(delivery,org,fmt,snap,rid,pub,grant_id):
    t=dict(format=fmt,snapshot=snap,request_id=rid,grant_id=grant_id,expires=int(time.time())+60)
    s=delivery._sign(org,'sign',canon(t).encode());need(s.get('public')==pub and snapshots.hexstr(s.get('signature'),128),409,'SIGNER_CHANGED');return t,s['signature']

def checked_report(r,rid,snap):
    need(type(r) is dict and set(r)=={'request_id','snapshot_sha256','state','checks'} and r['request_id']==rid and r['snapshot_sha256']==fingerprint(snap),409,'DEPARTURE_RECEIPT')
    c=r['checks'];need(type(c) is dict and set(c)==set(CHECKS) and all(type(v) is bool for v in c.values()),409,'DEPARTURE_RECEIPT')
    # A single monotone prefix. Never union independent partial proofs across reads.
    facts=[c[k] for k in CHECKS];need(facts==sorted(facts,reverse=True) and r['state']==('departed' if all(facts) else 'pending_reconcile'),409,'DEPARTURE_RECEIPT');return r['state'],dict(c)

def call(ctl,actor,org,emp,proof,*,inspect):
    need(type(proof) is dict and set(proof)=={'deployment','container_id','generation','image_id','resources_sha256'} and type(proof['deployment']) is dict,400,'DOCKER_DEPARTURE_SNAPSHOT_REQUIRED')
    s=ctl.s;d=ctl.d;path=Path(s.path).resolve();key=(org,emp)
    with s.tx() as db:
        s.scope(db,actor,org,True);old,saved=previous(db,org,emp,proof)
        if old:
            if not inspect or old['state']=='departed':return public(old)
            rid=old['request_id']
        else:
            need(not inspect,409,'DEPARTURE_NOT_STARTED')
            before=snapshots._read(db,path,actor,org,emp);deployment,info,_,pins=before
            need(deployment==proof['deployment'] and canon(deployment)==canon(proof['deployment']),409,CHANGED);peer=executor(info);pub=pins[0]
    if not inspect:
        observed=snapshots.observe(before,peer)
        need(canon(observed)==canon(proof),409,CHANGED);proof=observed
        # Read-only target check of a distinct retirement grant. No grant may be minted here.
        permit=peer.departure_admission(proof)
        need(type(permit) is dict and set(permit)=={'grant_id','snapshot_sha256'} and snapshots.hexstr(permit['grant_id'],32) and permit['snapshot_sha256']==fingerprint(proof),409,'DOCKER_DEPARTURE_NOT_AUTHORIZED')
        grant_id=permit['grant_id']
        with s.tx(True) as db:
            s.scope(db,actor,org,True);old,_=previous(db,org,emp,proof)
            if old:return public(old)  # another confirmer already owns the only dispatch
            need(snapshots._read(db,path,actor,org,emp)==before,409,CHANGED)
            rid=secrets.token_hex(16);ticket,sig=sign(d,org,FORMAT,proof,rid,pub,grant_id)
            db.execute('INSERT INTO departures VALUES(?,?,?,?,?,?,?)',(*key,canon(deployment),rid,actor,'pending_reconcile',canon(EMPTY)))
            db.execute('INSERT INTO docker_departure_requests(org,employee,request_id,actor,snapshot,binding,public_key,grant_id) VALUES(?,?,?,?,?,?,?,?)',(*key,rid,actor,canon(proof),canon(info),pub,grant_id))
        # The ACK is a hint to query status, never the source of public facts. An
        # ambiguous action remains spent; an explicit read can reconcile it later.
        try:
            checked_report(peer.departure_execute(ticket,sig),rid,proof)
            read_status=True
        except (Problem,OSError,TimeoutError,ValueError):
            read_status=False
    else:
        read_status=True
    result=None
    if read_status:
        # Re-authorize after the potentially slow action, before contacting the
        # reader. Use only the original saved binding; do not look up a new seat.
        with s.tx() as db:
            s.scope(db,actor,org,True);live,record=previous(db,org,emp,proof)
            need(live and live['request_id']==rid and snapshots.hexstr(record['grant_id'],32),409,CHANGED)
            if live['state']=='departed':return public(live)
            info=json.loads(record['binding']);pub=record['public_key'];grant_id=record['grant_id']
        try:
            reader=executor(info,status_only=True,resolve_reader=ctl.docker_status_reader)
            query,signature=sign(d,org,STATUS,proof,rid,pub,grant_id)
            result=checked_report(reader.departure_status(query,signature),rid,proof)
        except (Problem,OSError,TimeoutError,ValueError):
            pass  # A missing or uncertain read cannot advance the stored prefix.
    with s.tx(True) as db:
        s.scope(db,actor,org,True);live,_=previous(db,org,emp,proof);need(live and live['request_id']==rid,409,CHANGED)
        if result and live['state']!='departed':
            state,checks=result;earlier=json.loads(live['checks'])
            if all(not earlier[k] or checks[k] for k in CHECKS):
                db.execute('UPDATE departures SET state=?,checks=? WHERE org=? AND employee=? AND request_id=?',(state,canon(checks),*key,rid));live,_=previous(db,org,emp,proof)
        return public(live)
