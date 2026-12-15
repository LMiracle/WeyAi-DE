"""Cold-read retained records; no business calls or test execution."""
from hashlib import sha256
from pathlib import Path
import json
from collections import Counter
here=Path(__file__).resolve().parent; root=here.parents[2]; load=lambda p:json.loads(p.read_bytes()); hexd=lambda p:sha256(p.read_bytes()).hexdigest()
counts=[];folders=[root/s for s in load(here/'review-start.json')['receipts']];gates=load(root/'qa/verification/gates.json')
for n,p in enumerate(folders):
    st=load(p/'start.json');res=load(p/'result.json');assert res['fingerprint']==st['fingerprint']==p.name and res['start_sha256']==hexd(p/'start.json')
    expected=st['identity']['gate']['cases'];assert Counter(i['case'].split('.')[-1] for i in res['items'])==Counter(expected);counts.append(len(expected));assert (res['status'],res['exit_code'])==(('FAIL',1) if n<2 else ('PASS',0))
    if n>=2:
        assert gates[res['id']]==st['identity']['gate'];assert all(hexd(root/f)==h for f,h in st['identity']['inputs'].items());assert all(i['status']=='PASS' for i in res['items'])
ui=load(folders[3]/'browser.json');real=load(folders[4]/'physical.json');assert ui['status']=='PASS' and ui['draft_revision']==3 and ui['confirmed_revision']==2 and ui['dirty_blocks_check'] and ui['retained_after_reload'] and ui['posts']==['/api/session','/api/tenants/alpha/employees/emp/install-check'] and not ui['nonlocal_requests'];assert real['result']=='PASS' and real['control_reopened'] and real['ops']==['authorize','apply','inspect'] and real['checked_revision']==1 and real['draft_revision']==2 and real['uid']!=0 and real['file_count']==8 and all(real[k] for k in ('target_bytes_inode_mtime_unchanged','active_pointer_unchanged','host_temp_absent','wsl_temp_absent'))
assert counts==[6,1,6,1,1,6,1,6,1,9,1];print(json.dumps(dict(method='offline_no_replay',new_pass=sum(counts[2:5]),regression_pass=sum(counts[5:]),original_failed_runs=2,files_verified=real['file_count'],unmodified_target_files=True,cleanup_verified=True,ssh_or_docker=False)))
