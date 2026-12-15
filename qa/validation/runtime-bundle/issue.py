"""One-use local QA issuer. Three fixed source mounts, a pinned approval row, no third-party code execution."""
import hashlib, json, os, sqlite3, subprocess, sys, tempfile, zipfile
from pathlib import Path
sys.path.insert(0,'/trusted')
from install import APPROVAL, EXE, SO, ADDON, PINS, canon, digest_stream

def main():
    os.umask(0o077)
    dbpath=Path('/approval.sqlite')
    if hashlib.sha256(dbpath.read_bytes()).hexdigest()!='d5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44':raise ValueError('APPROVAL_DB')
    with sqlite3.connect('file:/approval.sqlite?immutable=1&mode=ro',uri=True) as db:
        [(tenant,employee,rev,snapshot,approval)]=db.execute('select tenant,employee,revision,snapshot,digest from approved').fetchall()
    cfg=json.loads(snapshot); assert approval==APPROVAL==hashlib.sha256(canon([1,tenant,employee,rev,cfg])).hexdigest()
    t=dict(tenant=tenant,employee=employee,host=cfg['host'],instance='inst-sales-01',im='fixture-im-sales')
    raw=canon(dict(format='de-linux-dsh-test/1',files=PINS,target=t,config=cfg,config_revision=rev,config_approval=approval))
    tmp=Path('/out/candidate.part'); dest=Path('/out/candidate.zip')
    if dest.exists() or tmp.exists():raise ValueError('OUTPUT_EXISTS')
    try:
        with tempfile.TemporaryDirectory() as td, zipfile.ZipFile(tmp,'x',compression=zipfile.ZIP_STORED) as z:
            for name,src in ((EXE,'/inputs/exe'),(SO,'/inputs/native'),(ADDON,'/inputs/system')):
                with open(src,'rb') as f, z.open(name,'w') as w:
                    if digest_stream(f,w)!=PINS[name]: raise ValueError('SOURCE_PIN')
            key=Path(td)/'ephemeral.pem'; msg=Path(td)/'manifest';msg.write_bytes(raw)
            subprocess.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(key)],check=True,timeout=5)
            pub=subprocess.check_output(['/usr/bin/openssl','pkey','-in',str(key),'-pubout','-outform','DER'],timeout=5)
            sig=subprocess.check_output(['/usr/bin/openssl','pkeyutl','-sign','-rawin','-inkey',str(key),'-in',str(msg)],timeout=5)
            z.writestr('manifest.json',raw);z.writestr('manifest.sig',sig)
        tmp.rename(dest)
        # Separate local issuer channel, not a bundle member; no private signing material leaves tmpfs.
        print(json.dumps(dict(test_public_der=pub.hex(),root_sha256=hashlib.sha256(pub).hexdigest(),manifest_sha256=hashlib.sha256(raw).hexdigest())))
    finally:
        if tmp.exists(): tmp.unlink()

if __name__=='__main__':main()
