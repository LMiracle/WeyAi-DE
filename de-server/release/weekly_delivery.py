"""Add-on approval for one locally provisioned Linux seat; do not accept paths or roles from IM.
The composition root supplies an exclusive root-owned destination and an independently registered public key.
Only a signed, approved product and an immutable pair of CSVs are made visible. No remote shell or service start.
"""
import hashlib,io,json,os,re,tempfile
from datetime import date
from pathlib import Path
from ledger import Ledger,Principal,canon,key,need

MODULES={'weekly_engine.py','weekly_resident.py','core.mjs','aggregate.mjs','dsh.mjs'};TABLES=('sales.csv','refunds.csv')

def small(p,limit):
    need(p==p.resolve(strict=True) and p.is_file() and 0<p.stat().st_size<=limit,'INPUT_FILE');b=p.read_bytes();need(0<len(b)<=limit,'INPUT_FILE');return b

def sha(b):return hashlib.sha256(b).hexdigest()

def put(p,data):
    with p.open('xb') as f:f.write(data);f.flush();os.fchmod(f.fileno(),0o444);os.fsync(f.fileno())

class WeeklyDelivery:
    def __init__(self,db,base,receipt,registered_key,archive,data,slot,room,week,install):
        # Local trusted registration. Product is inert until an independent publisher approves the exact review.
        need(os.geteuid()==0 and slot.parent==slot.parent.resolve(strict=True) and slot.parent.stat().st_uid==0 and not slot.parent.stat().st_mode&0o022,'TARGET_DIR')
        self.base=base;self.slot=slot;self.root=registered_key;self.archive=archive;self.data=data;self.install=install
        raw=small(base/'release.json',16384);self.release=sha(raw);b=json.loads(raw);t=b['target'];self.employee=t['employee'];self.org=t['tenant']
        need(receipt['installed_digest']==receipt['approval_digest']==self.release and receipt['deployment']=='installed_verified','BASE_NOT_DEPLOYED')
        m=small(base/'active/manifest.json',65536);need(sha(m)==b['runtime_manifest'],'BASE_CONFIG');owner=json.loads(m)['config']['owner'];need(owner==receipt['config_owner'] and re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',room) and re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',owner),'CONTACT_SCOPE')
        monday=date.fromisoformat(week);need(monday.weekday()==0 and monday.isoformat()==week,'WEEK')
        actor=dict(org_id=self.org,employee_id=self.employee,instance_id=t['instance']);self.binding=dict(**actor,session_id='de-'+key([self.org,self.employee,room])[:24]);self.grant=dict(**actor,revision=1,enabled=True,datasets=['weekly-sales'],week_start=week,utc_offset='+08:00')
        self.body=dict(format='de-weekly-release/1',target=t,binding=b['binding'],base_release=self.release,config_owner=owner,room=room,grant=self.grant,session_binding=self.binding,addon_sha256=sha(small(archive,4<<20)),root_sha256=sha(small(registered_key,128)),data_sha256={n:sha(small(data/n,1<<20)) for n in TABLES});self.db=Ledger(db);self.db.enroll(t,b['binding']);self.digest=self.db.stage(self.body)
    def approve(self,p,seen):return self.db.approve(p,self.employee,seen)
    def deploy(self,p,seen):
        v=self.db.view(p,self.employee);need(v['approved_by']!=p.actor,'SEPARATE_ROLES');action=self.db.reserve(p,self.employee,seen);need(v['release']==self.body and sha(small(self.base/'release.json',16384))==self.release,'BASE_CHANGED')
        if action=='send':
            need(not os.path.lexists(self.slot),'TARGET_EXISTS')
            with tempfile.TemporaryDirectory(dir=self.slot.parent) as d:
                stage=Path(d);out=stage/'out';out.mkdir();pins=self.body
                for n,path,want,limit in [('addon.zip',self.archive,pins['addon_sha256'],4<<20),('root.der',self.root,pins['root_sha256'],128)]:
                    blob=small(path,limit);need(sha(blob)==want,'ARTIFACT_CHANGED');put(stage/n,blob)
                files=self.install(stage/'addon.zip',stage/'root.der',out/'weekly',self.release,pins['target'])['files'];need(set(files)==MODULES,'ADDON_MEMBERS')
                (out/'deployment').mkdir();(out/'data').mkdir()
                for n,want in pins['data_sha256'].items():
                    blob=small(self.data/n,1<<20);need(sha(blob)==want,'DATA_CHANGED');put(out/'data'/n,blob)
                policy=dict(files=files,base_release=self.release,target=pins['target'],room=pins['room'],owner=pins['config_owner'],grant_sha256=key(self.grant),addon_sha256=pins['addon_sha256'],review=seen)
                for n,o in [('seat.json',policy),('binding.json',self.binding),('grants.json',self.grant)]:put(out/'deployment'/n,canon(o).encode())
                for directory in (out/'deployment',out/'data',out):directory.chmod(0o555)
                out.rename(self.slot)
        policy=json.loads(small(self.slot/'deployment/seat.json',8192));files=policy['files'];b=self.body
        need(set(files)==MODULES and all(sha(small(self.slot/'weekly'/n,2<<20))==h for n,h in files.items()) and policy==dict(files=files,base_release=self.release,target=b['target'],room=b['room'],owner=b['config_owner'],grant_sha256=key(self.grant),addon_sha256=b['addon_sha256'],review=seen),'SLOT_POLICY');need(all(sha(small(self.slot/'data'/n,1<<20))==h for n,h in b['data_sha256'].items()) and small(self.slot/'deployment/grants.json',8192)==canon(self.grant).encode() and small(self.slot/'deployment/binding.json',8192)==canon(self.binding).encode(),'SLOT_DATA')
        # Reconcile against the independently approved archive even on an inspect-only retry.
        import zipfile
        blob=small(self.archive,4<<20);need(sha(blob)==b['addon_sha256'],'ARCHIVE_READBACK')
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            need(all(sha(z.read(n))==files[n] for n in MODULES),'ARCHIVE_READBACK')
        facts=dict(review=seen,base_release=self.release,addon_sha256=b['addon_sha256'],files=files,data_sha256=b['data_sha256'],scope='seat-local',im_online=None)
        with self.db.tx() as c:
            row=self.db._row(c,p,self.employee,'deployer',seen);need(row['approver']!=p.actor and row['phase'] in ('pending_reconcile','weekly_installed'),'RESERVATION');
            if row['phase']=='pending_reconcile':
                c.execute('UPDATE heads SET phase=?,facts=? WHERE org=? AND employee=?',('weekly_installed',canon(facts),self.org,self.employee));self.db.log(c,(self.org,self.employee),seen,p.actor,'weekly_installed')
            else:need(row['facts']==canon(facts),'TARGET_DRIFT')
        return facts
