from pathlib import Path as P
from hashlib import sha256
import json,sys
L=lambda p:json.loads(P(p).read_bytes());H=lambda p:sha256(P(p).read_bytes()).hexdigest();v=L(sys.argv[1]);out=[]
for i,f in enumerate(v['receipts']):
 p=P(f);r=L(p);a=L(p.with_name('start.json'));assert r['fingerprint']==a['fingerprint']==p.parent.name and r['start_sha256']==H(p.with_name('start.json'));assert {x['case'].split('.')[-1] for x in r['items']}==set(a['identity']['gate']['cases']);out.append([r['exit_code'],sum(x['status']=='PASS' for x in r['items']),len(r['items'])]);
 if i>=2:assert all(H(fn)==h for fn,h in a['identity']['inputs'].items())
assert out==[[1,0,6],[1,0,1],[0,6,6],[0,1,1],[0,9,9],[0,1,1],[0,1,1]],out
for rr,f in zip(v['reuse'],v['receipts'][2:4]):assert rr['action']=='reuse' and P(rr['receipt'])==P(f).parent
b=L(P(v['receipts'][3]).with_name('browser.json'));assert (b['draft_revision'],b['pending_revision'],b['last_confirmed_revision'])==(3,2,1);route='/api/tenants/alpha/employees/emp';assert b['posts']==['/api/session',route,route+'/freeze'] and b['nonlocal_requests']==0 and b['tenant_switch_cleared'] and b['retained_after_reload'];print(json.dumps(dict(original_outcomes=out,new_http_contracts=6,new_chrome_flows=1,regressions=sum(x[1] for x in out[4:]),all_final_inputs_match=True,confirmation='Control plane and persisted readback only; receiver simulated',remote_ssh_or_docker=False,live_employee_online_verified=False)))
