"""Verify original outcomes and current positive inputs. No target observations, starts or browser."""
from hashlib import sha256
from pathlib import Path
from collections import Counter
import json
here=Path(__file__).resolve().parent;root=here.parents[2]
load=lambda p:json.loads(p.read_bytes());h=lambda p:sha256(p.read_bytes()).hexdigest()
folders=[root/p for p in load(here/'review-input.json')['runs']];specs=load(root/'qa/verification/gates.json');counts=[]
for i,d in enumerate(folders):
    s=load(d/'start.json');r=load(d/'result.json');assert r['fingerprint']==s['fingerprint']==d.name and h(d/'start.json')==r['start_sha256'];assert r['id']==s['id']==d.parent.name
    assert (r['status'],r['exit_code'])==(('FAIL',1) if i<2 else ('PASS',0));assert Counter(x['case'].split('.')[-1] for x in r['items'])==Counter(s['identity']['gate']['cases']);counts.append(len(r['items']))
    if i>=2:
        assert all(x['status']=='PASS' for x in r['items']) and specs[r['id']]==s['identity']['gate'];assert all(h(root/f)==v for f,v in s['identity']['inputs'].items())
assert counts==[4,1,4,1,4,3,1,1];b=load(folders[3]/'browser.json');assert b['status']=='PASS' and b['stamp'].endswith('Z') and all(b[k] is True for k in ['initial_empty','live_chat_link','lost_pulse_removed_link','reload_kept_stamp','tenant_switch_cleared']) and b['posts']==['/api/session'] and b['nonlocal_requests']==0
print(json.dumps(dict(method='offline_receipt_readback',feature_cases=sum(counts[2:4]),regression_cases=sum(counts[4:]),initial_failed_runs=2,at_control_utc=b['stamp'],heartbeat_transport='controlled',external_im=False,remote_docker=False)))
