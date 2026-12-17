"""Test authority only. Never accept this ephemeral identity as a release root."""
import json,subprocess,sys,tempfile,time,zipfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'deploy/enterprise16'))
import trusted16 as t
archive=Path(sys.argv[1]).resolve();expected=sys.argv[2];proof=Path(sys.argv[3]);out=archive.parent/('qa-signed-'+archive.stem)
assert t.digest(archive)==expected
folder=out.with_name(out.name+'-receipt');folder.mkdir()
pub=folder/'test-issuer.pem';approval=folder/'test-policy.json';sig=folder/'test.sig'
with tempfile.TemporaryDirectory(dir=folder) as tmp:
    key=Path(tmp)/'ephemeral.pem'
    subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:3072','-out',key],stderr=subprocess.DEVNULL,check=True)
    subprocess.run(['openssl','pkey','-in',key,'-pubout','-out',pub],check=True)
    policy=dict(issuer=t.digest(pub),sha256=expected,release='qa-'+archive.stem,target=t.engine(),expires=int(time.time())+86400,revoked=[])
    approval.write_bytes(json.dumps(policy).encode())
    cmd=[sys.executable,'-IB','-X','utf8',t.__file__]
    subprocess.run([*cmd,'issue',archive,approval,key,sig],check=True)
assert not key.exists()
print('QA key removed',flush=True)
subprocess.run([*cmd,'check',archive,approval,pub,sig,'--out',out],check=True)
manifest=json.loads((out/'manifest.json').read_bytes());evidence=json.loads(proof.read_bytes())
assert evidence['passed'] and set(manifest['images'].values())==set(evidence['images'].values())
assert all(t.digest(out/n)==v for n,v in manifest['files'].items())
assert all(subprocess.check_output(['docker','image','inspect',tag,'--format','{{.Id}}'],text=True).strip()==pin for tag,pin in manifest['images'].items())
with zipfile.ZipFile(archive) as z:assert sorted(z.namelist())==sorted([*manifest['files'],'manifest.json'])
report=dict(qaOnly=True,archive=archive.name,sha256=expected,bootstrap=t.digest(Path(t.__file__)),targetMatched=True,issuer=policy['issuer'],signature=t.digest(sig),manifest=t.digest(out/'manifest.json'),images=manifest['images'],linkedEvidence=proof.name,offlineCheck=True)
(folder/'receipt.json').write_text(json.dumps(report,indent=2))
print('PASS',folder/'receipt.json')
