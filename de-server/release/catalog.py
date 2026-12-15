"""Build a two-archive candidate from operator-controlled files and independent enrollment pins. No archive extraction or content execution."""
import hashlib,json,sqlite3,zipfile
from dataclasses import dataclass
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_der_public_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from ledger import canon,need,Refused

def file_hash(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
@dataclass(frozen=True)
class Inputs:
    runtime:Path
    employee:Path
    runtime_key:Path
    employee_key:Path
    configuration_db:Path

def signed(path,trust,expected_key,pin):
    need(path.is_file() and not path.is_symlink() and trust.is_file() and not trust.is_symlink() and file_hash(trust)==expected_key,'TRUST_ROOT');need(file_hash(path)==pin,'ARTIFACT_DRIFT')
    with zipfile.ZipFile(path) as z:
        names=z.namelist();need(len(names)==len(set(names)) and 'manifest.json' in names and 'manifest.sig' in names,'ARCHIVE');need(z.getinfo('manifest.json').file_size<=16384 and z.getinfo('manifest.sig').file_size==64,'ARCHIVE');raw=z.read('manifest.json');pub=load_der_public_key(trust.read_bytes());need(isinstance(pub,Ed25519PublicKey),'TRUST_ROOT')
        try:pub.verify(z.read('manifest.sig'),raw)
        except InvalidSignature:raise Refused('SIGNATURE') from None
        m=json.loads(raw);need(set(names)==set(m['files'])|{'manifest.json','manifest.sig'},'ARCHIVE');return m,hashlib.sha256(raw).hexdigest()

def candidate(files,registration):
    r=registration;t=r['target'];v,vm=signed(files.runtime,files.runtime_key,r['runtime_root'],r['runtime_sha256']);a,am=signed(files.employee,files.employee_key,r['employee_root'],r['employee_sha256']);need(v['format']=='de-linux-dsh-test/1' and a['format']=='de-employee-companion/1' and v['target']==a['target']==t and a['runtime_sha256']==r['runtime_sha256'] and a['runtime_manifest_sha256']==vm and a['modelRef']==r['route'],'RELEASE_BINDING')
    db=sqlite3.connect(files.configuration_db.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        db.execute('BEGIN');scope=(t['tenant'],t['employee']);row=db.execute('SELECT revision,snapshot,digest FROM approved WHERE tenant=? AND employee=? ORDER BY revision DESC LIMIT 1',scope).fetchone();head=db.execute('SELECT revision,digest FROM revisions WHERE tenant=? AND employee=? ORDER BY revision DESC LIMIT 1',scope).fetchone()
    finally:db.close()
    need(row and head==(row[0],row[2]) and row[0]==v['config_revision'] and json.loads(row[1])==v['config'] and row[2]==v['config_approval']==hashlib.sha256(canon([1,*scope,row[0],v['config']]).encode()).hexdigest(),'CONFIG_APPROVAL')
    return dict(format='de-release/1',target=t,binding=r['binding'],config_revision=row[0],config_approval=row[2],runtime_manifest=vm,employee_manifest=am,runtime_files=v['files'],employee_files=a['files'],**{k:r[k] for k in ('runtime_root','employee_root','runtime_sha256','employee_sha256','route','cli_version')})
