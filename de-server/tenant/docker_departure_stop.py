"""Host-internal stop-only stage. No public command, native IM, removal or implicit provisioning.
Caller must own the per-seat mutex and a trusted separate journal outside all employee volumes.
The supplied verifier must independently validate the original signed ticket, expiry, distinct
retirement grant and snapshot on the target; this stage is not itself an authorization API.
"""
from contextlib import closing
import docker_departure_baseline as baseline
from docker_departure_inspection import utc_time_key
import json
import os
from pathlib import Path
import re
import sqlite3

from store import Problem, canon, digest, need
from docker_runtime_docker import HEX, IDENT, SHA

UNKNOWN='DOCKER_STOP_UNKNOWN';DRIFT='DOCKER_STOP_IDENTITY_CHANGED';DENIED='DOCKER_DEPARTURE_NOT_AUTHORIZED'
TKEYS={'tenant','workspace','employee','host','instance'}
KEY32=re.compile(r'[a-f0-9]{32}').fullmatch
SCHEMA=baseline.STOP_SCHEMA

def valid(check,x):return type(x) is str and bool(check(x))

def provision_journal(path, *, history_required=False):
    # Explicit one-time operation. The parent directory must already be operator-owned / ACL-protected.
    need(type(history_required) is bool,409,'DOCKER_STOP_JOURNAL_UNAVAILABLE')
    path=Path(path);fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True)) as db:
        db.execute('PRAGMA synchronous=EXTRA');db.execute('BEGIN IMMEDIATE');db.execute(SCHEMA)
        if history_required:
            db.execute(f'PRAGMA application_id={baseline.APP_ID}');db.execute(baseline.SCHEMA)
        db.commit()

def open_journal(path,mode):
    path=Path(path);need(path.is_absolute() and path.is_file() and not path.is_symlink(),409,'DOCKER_STOP_JOURNAL_UNAVAILABLE')
    try:
        db=sqlite3.connect(path.as_uri()+'?mode='+mode,uri=True,isolation_level=None,timeout=5);db.row_factory=sqlite3.Row
        if mode=='rw':db.execute('PRAGMA synchronous=FULL')
        else:db.execute('PRAGMA query_only=ON')
        return db
    except sqlite3.Error:raise Problem(409,'DOCKER_STOP_JOURNAL_UNAVAILABLE') from None

def scope(s,rid,gid):
    need(type(s) is dict and set(s)=={'deployment','container_id','image_id','generation','resources_sha256'} and valid(HEX,s['container_id']) and valid(SHA,s['image_id']) and valid(HEX,s['resources_sha256']) and valid(KEY32,s['generation']) and valid(KEY32,rid) and valid(KEY32,gid),409,DRIFT)
    p=s['deployment'];need(type(p) is dict and set(p)==TKEYS|{'computer','room','digest','revision'} and all(valid(IDENT,p[k]) for k in TKEYS|{'computer','room'}) and valid(HEX,p['digest']) and type(p['revision']) is int and p['revision']>0,409,DRIFT)
    return digest(canon([p[k] for k in ('tenant','workspace','employee','host','instance')]).encode()), digest(canon(s).encode())

def row(db,seat,pin,cid,rid,gid):
    saved=db.execute('SELECT * FROM stop_claims WHERE seat=?',(seat,)).fetchone()
    if not saved:return {'state':'not_started'}
    need((saved['snapshot_sha256'],saved['container_id'],saved['request_id'],saved['grant_id'])==(pin,cid,rid,gid),409,DRIFT)
    if saved['finished_at'] is None:return {'state':'unknown'}
    # Older journal versions could commit reversed sub-microsecond times. The claim
    # stays spent; neither repair the historical row nor release it as stop proof.
    try:
        if utc_time_key(saved['finished_at'],DRIFT) <= utc_time_key(saved['started_at'],DRIFT):
            return {'state':'unknown'}
    except Problem:
        return {'state':'unknown'}
    return dict(state='stopped',container_id=cid,started_at=saved['started_at'],finished_at=saved['finished_at'],snapshot_sha256=pin,request_id=rid,grant_id=gid)

def status(path,snap,rid,gid):
    seat,pin=scope(snap,rid,gid)
    try:
        with closing(open_journal(path,'ro')) as db:return row(db,seat,pin,snap['container_id'],rid,gid)
    except sqlite3.Error:raise Problem(409,'DOCKER_STOP_JOURNAL_UNAVAILABLE') from None

def process_fact(rec,cid,expected):
    need(type(rec) is dict and set(rec)=={'container_id','status','running','started_at','finished_at','restarts'} and rec['container_id']==cid and rec['running'] is (expected=='running') and rec['status']==expected and type(rec['restarts']) is int and rec['restarts']==0,409,DRIFT)
    started=utc_time_key(rec['started_at'],DRIFT)
    if expected=='exited':need(utc_time_key(rec['finished_at'],DRIFT)>started,409,DRIFT)
    return rec

class ExactProcess:
    """Narrow transport. A live caller supplies the production seat observation under its lock."""
    FORMAT='['+','.join('{{json '+f+'}}' for f in ('.Id','.State.Status','.State.Running','.State.StartedAt','.State.FinishedAt','.RestartCount'))+']'
    def __init__(self,desktop,observe):self.d=desktop;self.observe=observe
    def process(self,snap):
        cid=snap['container_id'];need(valid(HEX,cid),409,DRIFT);self.d.check()
        raw=self.d.exec('container','inspect','--format',self.FORMAT,cid,code=DRIFT)
        try:
            vals=json.loads(raw);need(type(vals) is list and len(vals)==6,409,DRIFT)
        except (ValueError,TypeError):raise Problem(409,DRIFT) from None
        return dict(zip(('container_id','status','running','started_at','finished_at','restarts'),vals))
    def stop(self,cid):
        need(valid(HEX,cid),409,DRIFT);self.d.check()
        ack=self.d.exec('container','stop','--timeout=8',cid,timeout=19,code=UNKNOWN)
        need(ack.strip()==cid.encode('ascii'),409,UNKNOWN)

def stop_once(path,snap,rid,gid,authorize,peer,*,baseline_pin=None):
    # A returned proof is historical. Downstream revocation/cleanup must check the container is still stopped.
    seat,pin=scope(snap,rid,gid);cid=snap['container_id']
    # Authorization is checked even before releasing cached receipts. Caller owns the credential boundary.
    need(authorize(snap,rid,gid) is True,403,DENIED)
    with closing(open_journal(path,'ro')) as db:
        baseline.check_stop(db,path,seat,pin,cid,rid,gid,baseline_pin)
        prior=row(db,seat,pin,cid,rid,gid)
    if prior['state']!='not_started':return prior
    need(canon(peer.observe())==canon(snap),409,DRIFT);live=process_fact(peer.process(snap),cid,'running')
    with closing(open_journal(path,'rw')) as db:
        db.execute('BEGIN IMMEDIATE');baseline.check_stop(db,path,seat,pin,cid,rid,gid,baseline_pin);old=row(db,seat,pin,cid,rid,gid)
        if old['state']!='not_started':return old
        db.execute('INSERT INTO stop_claims VALUES(?,?,?,?,?,?,NULL)',(seat,rid,gid,pin,cid,live['started_at']));db.commit()
    try:
        # Never replay on ambiguity, including if another process dies between commit and transport.
        need(canon(peer.observe())==canon(snap) and process_fact(peer.process(snap),cid,'running')==live,409,DRIFT)
        need(authorize(snap,rid,gid) is True,403,DENIED)
        with closing(open_journal(path,'ro')) as db:
            baseline.check_stop(db,path,seat,pin,cid,rid,gid,baseline_pin)
        peer.stop(cid)
        dead=process_fact(peer.process(snap),cid,'exited');need(dead['started_at']==live['started_at'],409,DRIFT)
        with closing(open_journal(path,'rw')) as db:
            db.execute('BEGIN IMMEDIATE');need(row(db,seat,pin,cid,rid,gid)['state']=='unknown',409,DRIFT)
            need(db.execute('UPDATE stop_claims SET finished_at=? WHERE seat=? AND request_id=? AND finished_at IS NULL',(dead['finished_at'],seat,rid)).rowcount==1,409,DRIFT);db.commit()
    except (Problem,OSError,sqlite3.Error,ValueError):return {'state':'unknown'}
    return status(path,snap,rid,gid)
