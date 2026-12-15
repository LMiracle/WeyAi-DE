"""Same release negative controls, before enabling the signed employee app. Separate, empty seat for bad binding."""
import hashlib,json,os,subprocess as sp,sys,tempfile,zipfile
from pathlib import Path
runtime,layer,seat,dist,reg=map(Path,sys.argv[1:]);raw=layer/'employee.zip';py=[sys.executable,'-I','-B'];app=dist/'employee_release.py'
def reject(cmd,reason):
    r=sp.run(cmd,stdin=sp.DEVNULL,capture_output=True,timeout=20);assert r.returncode==2 and json.loads(r.stdout)=={'error':reason}; return reason
with tempfile.TemporaryDirectory(dir=seat.parent) as td:
    d=Path(td); clean=d/'seat';clean.mkdir();enroll=json.loads((reg/'seat.json').read_bytes());enroll['employee']='B-other';(d/'registration.json').write_text(json.dumps(enroll))
    binding=reject(py+[dist/'install.py','install',runtime,reg/'local-test-root.der',d/'registration.json',clean],'BINDING');assert not list(clean.iterdir())
    changed=d/'changed.zip'
    with zipfile.ZipFile(raw) as z, zipfile.ZipFile(changed,'w') as dst:
        for i in z.infolist():
            data=z.read(i);dst.writestr(i,(bytes([data[0]^1])+data[1:]) if i.filename=='engine.py' else data)
    assert hashlib.sha256(changed.read_bytes()).digest()!=hashlib.sha256(raw.read_bytes()).digest()
    payload=reject(py+[app,'install',runtime,changed,layer/'root.der',seat],'PAYLOAD');assert {p.name for p in seat.iterdir()}=={'active'}
    altered_digest=hashlib.sha256(changed.read_bytes()).hexdigest()
print(json.dumps(dict(wrong_registration=binding,wrong_target_entries=0,changed_employee_code=payload,employee_active=False,original_runtime_staged=True,altered_zip=altered_digest)))
