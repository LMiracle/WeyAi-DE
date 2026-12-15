"""Data-only G02 finance routing release. No program, model endpoint or dataset grant.
The control composition owns the key/host registrations, private ledger and exclusive
Linux slot parent. Approval and deployment are separate trusted principal actions.
"""
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from ledger import Ledger, Refused, canon, key, need
from weekly_addon import _publish  # Linux no-replace atomic directory publication

EMP = 'A-finance'
PHASE = 'finance_profile_installed'

def sha(raw): return hashlib.sha256(raw).hexdigest()

def review(target, binding, group, public):
    identifier = lambda s: type(s) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,95}', s)
    need(type(target) is dict and set(target)=={'tenant','employee','host','instance','im'} and
         all(identifier(v) for v in target.values()) and target['tenant']=='A' and target['employee']==EMP and
         identifier(group) and type(binding) is str and re.fullmatch(r'ssh-ed25519:[a-f0-9]{64}',binding) and
         type(public) is bytes and len(public)==32, 'PROFILE_BINDING')
    seat=dict(org='A',employee=EMP,group=group,dm=None,human='A-backup',instance=target['instance'],
              employees=[dict(id='A-sales',aliases=['销售','运营']),dict(id=EMP,aliases=['财务','运营'])])
    policy=dict(org='A',group=group,contact='A-sales',audience=['A-sales',EMP,'A-backup','A-peer'])
    return dict(format='de-finance-group-profile/1',target=dict(target),binding=binding,root_sha256=sha(public),
                files={'seat.json':seat,'cooperation.json':policy})

def protected_parent(slot):
    p=slot.parent;s=p.stat();need(slot.is_absolute() and slot.name not in ('','.','..') and p==p.resolve(strict=True)
        and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and not s.st_mode&0o022,'PROFILE_PARENT')

def verified(raw,sig,public,target,binding,group,seen):
    expected=review(target,binding,group,public)
    need(type(raw) is bytes and 0<len(raw)<=8192 and sha(raw)==seen and type(sig) is bytes and len(sig)==64,'PROFILE_PIN')
    try:Ed25519PublicKey.from_public_bytes(public).verify(sig,raw)
    except InvalidSignature:raise Refused('PROFILE_SIGNATURE') from None
    need(raw==canon(expected).encode(),'PROFILE_BINDING')
    return {n:canon(v).encode() for n,v in expected['files'].items()}

def receive(slot,raw,sig,public,target,binding,group,seen):
    """Target registration and approved digest come out-of-band, never from package contents."""
    files=verified(raw,sig,public,target,binding,group,seen);protected_parent(slot)
    need(not os.path.lexists(slot),'PROFILE_EXISTS')
    with tempfile.TemporaryDirectory(dir=slot.parent) as scratch:
        stage=Path(scratch)/'profile';stage.mkdir(mode=0o700)
        for name,data in dict(files,**{'release.json':raw,'release.sig':sig}).items():
            with (stage/name).open('xb') as f:
                f.write(data);f.flush();os.fchmod(f.fileno(),0o444);os.fsync(f.fileno())
        stage.chmod(0o555);_publish(stage,slot)

def inspect(slot,public,target,binding,group,seen):
    protected_parent(slot);need(os.path.lexists(slot),'PROFILE_MISSING');s=slot.lstat()
    need(stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode)==0o555 and s.st_uid==os.geteuid() and
         {p.name for p in slot.iterdir()}=={'release.json','release.sig','seat.json','cooperation.json'},'PROFILE_READBACK')
    def leaf(n):
        p=slot/n;s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid==os.geteuid() and
            stat.S_IMODE(s.st_mode)==0o444 and 0<s.st_size<=8192,'PROFILE_READBACK');return p.read_bytes()
    raw=leaf('release.json');sig=leaf('release.sig');files=verified(raw,sig,public,target,binding,group,seen)
    for n,v in files.items():need(leaf(n)==v,'PROFILE_READBACK')
    return dict(review=seen,files={n:sha(v) for n,v in files.items()},root_sha256=sha(public),signature_sha256=sha(sig),scope='routing-only',im_online=None)

class FinanceProfile:
    def __init__(self,db,target,binding,group,public,slot):
        self.body=review(target,binding,group,public);self.target=dict(target);self.binding=binding
        self.group,self.public,self.slot=group,public,slot;protected_parent(slot)
        self.db=Ledger(db);self.db.enroll(self.target,binding);self.digest=self.db.stage(self.body)

    def approve(self,p,seen):self.db.approve(p,EMP,seen)

    def deploy(self,p,seen,sign):
        # Check role, scope and separation in the same transaction that claims
        # the first dispatch. Never re-sign or rewrite an uncertain target.
        with self.db.tx() as c:
            row=self.db._row(c,p,EMP,'deployer',seen);need(seen==self.digest==key(self.body),'STALE');need(bool(row['approver']),'NOT_APPROVED');need(row['approver']!=p.actor,'SEPARATE_ROLES')
            need(row['body']==canon(self.body) and row['phase'] in (None,'pending_reconcile',PHASE),'PROFILE_STATE')
            send=row['phase'] is None
            if send:
                c.execute("UPDATE heads SET phase='pending_reconcile' WHERE org=? AND employee=?",(p.org,EMP));self.db.log(c,(p.org,EMP),seen,p.actor,'dispatch_reserved')
        args=(self.public,self.target,self.binding,self.group,seen)
        if send:
            raw=canon(self.body).encode();receive(self.slot,raw,sign(raw),*args)
        facts=inspect(self.slot,*args)
        with self.db.tx() as c:
            r=self.db._row(c,p,EMP,'deployer',seen);need(r['approver'] and r['approver']!=p.actor,'SEPARATE_ROLES')
            if r['phase']=='pending_reconcile':
                c.execute('UPDATE heads SET phase=?, facts=? WHERE org=? AND employee=?',(PHASE,canon(facts),p.org,EMP));self.db.log(c,(p.org,EMP),seen,p.actor,PHASE)
            else:need(r['phase']==PHASE and r['facts']==canon(facts),'PROFILE_RECEIPT')
        return facts
