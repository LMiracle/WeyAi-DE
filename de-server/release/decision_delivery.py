"""Seat-local, opt-in clarification adapter. The trusted catalog stages an exact ZIP,
base release and audience for review. No untrusted ZIP paths, data grants or group destinations.
Remote transport, access-token provisioning and service startup are outside this adapter.
"""
import hashlib, io, json, os, re, stat, tempfile, zipfile
from pathlib import Path
from ledger import Ledger, canon, need

NAMES=('owner-device.mjs','decision-desk.mjs','current-authority.mjs','reply-context.mjs')
LIMIT=131072

def sha(data):return hashlib.sha256(data).hexdigest()

def encode(files):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as z:
        for n in NAMES:
            i=zipfile.ZipInfo(n);i.create_system=3;i.external_attr=(stat.S_IFREG|0o444)<<16;z.writestr(i,files[n])
    return stream.getvalue()

def package(src):
    files={n:(src/n).read_bytes() for n in NAMES};need(all(0<len(b)<32768 for b in files.values()),'FILE_SIZE');return encode(files)

def unpack(blob,pin):
    need(type(blob) is bytes and len(blob)<=LIMIT and sha(blob)==pin,'ARTIFACT_PIN')
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        need(tuple(z.namelist())==NAMES and all(i.compress_type==zipfile.ZIP_STORED and 0<i.file_size==i.compress_size<32768 for i in z.infolist()),'MEMBERS');files={n:z.read(n) for n in NAMES}
    need(encode(files)==blob,'ENVELOPE');return files

class DecisionDelivery:
    def __init__(self,db,base,receipt,blob,pin,manager_dm,requesters,slot):
        need(os.geteuid()==0 and slot.parent==slot.parent.resolve(strict=True) and slot.parent.stat().st_uid==0 and not slot.parent.stat().st_mode&0o022,'SLOT');self.slot=slot;self.base=base
        release=(base/'release.json').read_bytes();b=json.loads(release);self.t=t=b['target'];digest=sha(release)
        need(receipt['installed_digest']==receipt['approval_digest']==digest and receipt['deployment']=='installed_verified','BASE');raw=(base/'active/manifest.json').read_bytes();owner=json.loads(raw)['config']['owner'];need(sha(raw)==b['runtime_manifest'] and owner==receipt['config_owner'],'BASE_OWNER');valid=lambda v:type(v) is str and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',v)
        need(type(requesters) is dict and 1<=len(requesters)<=32 and valid(manager_dm) and all(valid(k) and valid(v) for k,v in requesters.items()) and manager_dm not in requesters and not {owner,t['employee']}.intersection(requesters.values()) and len(set(requesters.values()))==len(requesters),'AUDIENCE');files=unpack(blob,pin);self.blob=blob;self.db=Ledger(db);self.db.enroll(t,b['binding']);self.e=t['employee']
        policy=dict(orgId=t['tenant'],employeeId=self.e,ownerId=owner,managerDm=manager_dm,requesters=dict(requesters),release=digest)
        self.review=dict(format='de-decision-adapter/1',target=t,binding=b['binding'],policy=policy,package=pin,files={n:sha(v) for n,v in files.items()});self.digest=self.db.stage(self.review)
    def approve(self,p,seen):self.db.approve(p,self.e,seen)
    def deploy(self,p,seen):
        v=self.db.view(p,self.e);need(v['approved_by']!=p.actor,'SEPARATE_ROLES');action=self.db.reserve(p,self.e,seen);r=v['release'];need(r==self.review and sha((self.base/'release.json').read_bytes())==r['policy']['release'],'REVIEW_CHANGED');files=unpack(self.blob,r['package']);need({n:sha(b) for n,b in files.items()}==r['files'],'FILES');wanted={**files,'decisions.json':canon(r['policy']).encode()}
        if action=='send':
            need(not os.path.lexists(self.slot),'SLOT_EXISTS');from weekly_addon import _publish
            with tempfile.TemporaryDirectory(dir=self.slot.parent) as tmp:
                out=Path(tmp)/'delivery';out.mkdir(mode=0o700)
                for name,data in wanted.items():
                    with (out/name).open('xb') as f:f.write(data);f.flush();os.fchmod(f.fileno(),0o444);os.fsync(f.fileno())
                out.chmod(0o555);_publish(out,self.slot)
        s=self.slot.lstat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o555 and {p.name for p in self.slot.iterdir()}==set(wanted),'SLOT_READBACK')
        for name,data in wanted.items():
            pth=self.slot/name;s=pth.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o444 and s.st_size==len(data) and pth.read_bytes()==data,'CONTENT_READBACK')
        facts=dict(review=seen,package=r['package'],files=r['files'],policy_sha256=sha(wanted['decisions.json']),base_release=r['policy']['release'],scope='seat-local',im_online=None)
        with self.db.tx() as c:
            row=self.db._row(c,p,self.e,'deployer',seen);need(row['approver']!=p.actor,'SEPARATE_ROLES')
            if row['phase']=='pending_reconcile':
                c.execute('UPDATE heads SET phase=?,facts=? WHERE org=? AND employee=?',('decision_installed',canon(facts),p.org,self.e));self.db.log(c,(p.org,self.e),seen,p.actor,'decision_installed')
            else:need(row['phase']=='decision_installed' and row['facts']==canon(facts),'RECEIPT')
        return facts
