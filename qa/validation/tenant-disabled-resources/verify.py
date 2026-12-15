from pathlib import Path as P
from hashlib import sha256
import json,sys
L=lambda p:json.loads(P(p).read_bytes());H=lambda p:sha256(P(p).read_bytes()).hexdigest();v=L(sys.argv[1]);o=[]
for f in v['previous']+v['final']:
 p=P(f);r=L(p);s=L(p.with_name('start.json'));assert r['start_sha256']==H(p.with_name('start.json')) and r['fingerprint']==s['fingerprint']==p.parent.name;assert {i['case'].split('.')[-1] for i in r['items']}==set(s['identity']['gate']['cases']);o.append([r['exit_code'],sum(i['status']=='PASS' for i in r['items']),len(r['items'])]);
 if f in v['final']:assert all(H(file)==h for file,h in s['identity']['inputs'].items())
assert o==[[1,1,6],[0,6,6],[1,5,8],[0,8,8],[1,0,1],[0,1,1],[0,9,9],[0,1,1],[0,6,6],[0,1,1]],o
for reuse,file in zip(v['reused'],v['final']):assert reuse['action']=='reuse' and P(reuse['receipt'])==P(file).parent
b=L(P(v['final'][1]).with_name('browser.json'));assert all(b[k] for k in ['preserved_across_reload','revision3_checked_only_name_changed','resource_order_preserved','freeze_blocked_before_repair','tenant_switch_cleared']);route='/api/tenants/alpha/employees/emp';assert b['posts']==['/api/session',route,route,route+'/freeze'] and b['nonlocal_requests']==0;print(json.dumps(dict(mode='offline_no_replay',original_outcomes=o,final_new_http_cases=9,final_new_chrome_flows=1,freeze_review_regression_http=6,freeze_review_regression_chrome=1,remote_tests_run=False,deployments_run=False,all_final_input_hashes_match=True)))
