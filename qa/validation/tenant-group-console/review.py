"""Review the sealed evidence; no business, UI or process launches."""
from pathlib import Path
from collections import Counter
from hashlib import sha256
import json
here=Path(__file__).resolve().parent;root=here.parents[2];load=lambda p:json.loads(p.read_bytes());h=lambda p:sha256(p.read_bytes()).hexdigest();inp=load(here/'review-input.json');specs=load(root/'qa/verification/gates.json')
counts=[];earlier=[]
for final,key in [(False,'earlier_runs'),(True,'final_runs')]:
    for folder in inp[key]:
        p=root/folder;s=load(p/'start.json');r=load(p/'result.json');assert s['fingerprint']==r['fingerprint']==p.name and r['start_sha256']==h(p/'start.json') and r['id']==p.parent.name==s['id'];assert Counter(i['case'].split('.')[-1] for i in r['items'])==Counter(s['identity']['gate']['cases'])
        if final:
            assert (r['status'],r['exit_code'])==('PASS',0) and all(i['status']=='PASS' for i in r['items']);assert s['identity']['gate']==specs[r['id']] and all(h(root/f)==v for f,v in s['identity']['inputs'].items());counts.append(len(r['items']))
        else:earlier.append((r['status'],r['exit_code']))
assert earlier==[('FAIL',1),('PASS',0),('FAIL',1),('FAIL',1),('PASS',0),('FAIL',1),('FAIL',1),('PASS',0)] and counts==[5,3,1,1,5,1];p=root/inp['final_runs'][3];m=load(p/'scene.json');ref=root/m['path'];assert m['sha256']==h(ref);n=load(ref);o=n['observations']['console'];f=n['observations']['install']['receipt'];assert n['scope_exit']==m['exit_code']==o['probe_exit']==0 and n['cleanup_verified'] and n['sources_unchanged'] and n['result']['status']=='PASS';assert o['digest']==f['config_sha256'] and o['revision']==f['revision'] and o['tenant']==f['target']['tenant'] and o['workspace']==f['target']['workspace'];assert o['device_sql_matched'] and o['assignment_sql_matched'] and o['unchanged_store'] and o['states']==['confirmed','unconfirmed'] and not o['group_work_verified'];assert o['wire']==['assignment:200','runtime_identity:200','one_group:200','assignment:200','runtime_identity:200','one_group:404'] and n['result']['group_posts']==n['result']['model_calls']==0
b=load(root/inp['final_runs'][2]/'browser.json');assert b['posts']==['/api/session']+['/api/tenants/alpha/employees/emp/group-check']*2 and b['old_positive_cleared'] and b['scope_cleared'] and b['nonlocal_requests']==0
print(json.dumps(dict(action='offline_no_replay',new_cases=sum(counts[:4]),regressions=sum(counts[4:]),native_http_statuses=[200,404],native_admin_results=o['states'],browser_generation_mismatch_clears=True,posts_to_group=0,model_calls=0,cleanup=True)))
