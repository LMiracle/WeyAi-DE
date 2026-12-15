"""Read-only audit of recorded HTTP/Chrome/WSL runs. Does not deploy, restart or send."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
here=Path(__file__).resolve().parent;root=here.parents[2];load=lambda p:json.loads(p.read_bytes());h=lambda p:sha256(p.read_bytes()).hexdigest()
folders=[root/p for p in load(here/'review-input.json')['runs']];specs=load(root/'qa/verification/gates.json');counts=[]
for i,p in enumerate(folders):
    a=load(p/'start.json');r=load(p/'result.json');assert r['start_sha256']==h(p/'start.json') and a['fingerprint']==r['fingerprint']==p.name and a['id']==r['id']==p.parent.name
    assert (r['status'],r['exit_code'])==(('FAIL',1) if i<2 else ('PASS',0));assert Counter(x['case'].split('.')[-1] for x in r['items'])==Counter(a['identity']['gate']['cases']);counts.append(len(r['items']))
    if i>=2:assert specs[r['id']]==a['identity']['gate'] and all(h(root/f)==v for f,v in a['identity']['inputs'].items()) and all(x['status']=='PASS' for x in r['items'])
assert counts==[5,1,5,1,1,1,6,6];first=load(folders[1]/'target.json');ui=load(folders[3]/'browser.json');disk=load(folders[3]/'target.json');assert not first['ops'] and not first['temporary_seat_created'];assert ui['status']=='PASS' and ui['reload_ok'] and ui['tenant_isolated'] and (ui['installed_unverified_groups'],ui['new_draft_groups'])==(2,1);route='/api/tenants/alpha/employees/emp';assert ui['posts']==['/api/session',route+'/deploy',route] and ui['dialogs']==1 and ui['nonlocal_requests']==0;assert disk['ops']==['authorize','apply','inspect'] and disk['temporary_seat_removed'] and disk['uid']!=0 and disk['groups_on_disk']==['shared','field'] and disk['draft_revision']==2 and disk['runtime_starts']==0
print(json.dumps(dict(review='offline_no_replay',new_cases=sum(counts[2:4]),regression_cases=sum(counts[4:]),red_runs=2,physical_installs=disk['ops'].count('apply'),configured_groups_installed=len(disk['groups_on_disk']),group_work_receipts=0,group_sends=0,remote_or_docker=False,temporary_seat_removed=True)))
