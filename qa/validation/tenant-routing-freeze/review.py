"""Cold review of retained outcomes only. Never rebuild/publish a candidate or send a turn."""
import json
from collections import Counter
from pathlib import Path
from hashlib import sha256
here=Path(__file__).resolve().parent;root=here.parents[2];load=lambda p:json.loads(p.read_bytes());h=lambda p:sha256(p.read_bytes()).hexdigest();folders=[root/f for f in load(here/'review-input.json')['runs']];specs=load(root/'qa/verification/gates.json');counts=[]
for i,p in enumerate(folders):
    s=load(p/'start.json');r=load(p/'result.json');assert s['id']==r['id']==p.parent.name and h(p/'start.json')==r['start_sha256'] and s['fingerprint']==r['fingerprint']==p.name;assert Counter(z['case'].split('.')[-1] for z in r['items'])==Counter(s['identity']['gate']['cases']);counts.append(len(r['items']));assert (r['status'],r['exit_code'])==(('FAIL',1) if i in (0,2,4) else ('PASS',0))
    if i>=5:assert specs[r['id']]==s['identity']['gate'] and all(h(root/f)==v for f,v in s['identity']['inputs'].items()) and all(z['status']=='PASS' for z in r['items'])
assert counts==[5,5,1,1,5,5,1,5,1];b=load(folders[6]/'browser.json');db=load(folders[6]/'readback.json');r='/api/tenants/alpha/group-routing/desk';assert b['status']=='PASS' and b['posts']==['/api/session',r,r+'/freeze'] and b['external_requests']==0 and b['ambiguous_alias_warning'] and b['tenant_switch_clean'] and b['reload_ok'];assert b['pin']==db['digest'] and db['only_frozen_row']==['alpha','desk',1] and db['client_exit']==0 and db['decision_suite']=={'ok':True} and db['receiver_calls']==db['install_jobs']==0;print(json.dumps(dict(method='offline_no_replay',new_cases=sum(counts[5:7]),regression_cases=sum(counts[7:]),frozen_sha256=db['digest'],node_consumed_sql_bytes=True,save_posts=1,freeze_posts=1,group_sends=0,model_calls=0,installed_runtime=False)))
