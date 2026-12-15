"""Offline audit of preserved evidence; no signer, IM access, browser launch or fault replay."""
from pathlib import Path
from hashlib import file_digest
from collections import Counter
import json
here=Path(__file__).resolve().parent;root=here.parents[2];L=lambda p:json.loads(p.read_bytes());ix=L(here/'review-input.json');defs=L(root/'qa/verification/gates.json')
def H(p):
    with p.open('rb') as f:return file_digest(f,'sha256').hexdigest()
def gate(rel,status,live):
    p=root/rel;s=L(p/'start.json');r=L(p/'result.json');assert s['id']==r['id']==p.parent.name and s['fingerprint']==r['fingerprint']==p.name and H(p/'start.json')==r['start_sha256'];assert r['status']==status and r['exit_code']==int(status=='FAIL') and Counter(i['case'].split('.')[-1] for i in r['items'])==Counter(s['identity']['gate']['cases']);
    if live:assert defs[r['id']]==s['identity']['gate'] and all(H(root/f)==v for f,v in s['identity']['inputs'].items()) and all(i['status']=='PASS' for i in r['items'])
    return len(r['items'])
gate(ix['red'],'FAIL',False);gate(ix['native_first'],'FAIL',False);c=gate(ix['contract'],'PASS',True);n=gate(ix['native'],'PASS',True);reg=sum(gate(p,'PASS',True) for p in ix['regressions']);scenes=[]
for k in ('native_first','native'):
    m=L(root/ix[k]/'scene.json');v=L(root/m['path']);assert H(root/m['path'])==m['sha256'] and m['cleanup'] and v['sources_unchanged'] and v['cleanup_verified'];scenes.append(v)
f,v=scenes;assert f['scope_exit']==2 and f['error']['code']=='BROWSER_RELOAD' and f['phases'][-1]=='before_issue';assert m['error'] is None and v['scope_exit']==m['exit_code']==0 and v['phases']==['isolated_console','before_issue','before_dispatch','private_state_removed'];o=v['observations'];ids=set();initial=o['initial'];assets={'/app.js':'app.js','/handoff':'handoff.html','/handoff.js':'handoff.js'};pins={k:H(root/'de-server/tenant'/n) for k,n in assets.items()};assert initial['messages']==initial['model_calls']==initial['agent_runs']==0
for count,(phase,emp) in enumerate([('before_issue','A-sales'),('before_dispatch','A-finance')],1):
    before=o[phase+'_cut'];proof=o[phase+'_recovery'];after=proof['after'];b=proof['browser'];op=proof['id'];ids.add(op);assert proof['phase']==phase and proof['employee']==emp and proof['exit']==-9 and not proof['ack_received'];assert before['local']==[op,'claiming','local-operator'] and after['local']==[op,'claiming' if count==1 else 'prepared','local-operator'];assert all(after[k]==before[k] for k in ('anchor','authority','signed','registry_sha','placement','im_receipts','wire'));assert before['placement']==initial and before['im_receipts']==0 and before['wire']==['placement_get:200']*(2*count);assert before['authority']['generation']==count and before['authority']['target']['employee']==emp;assert len(before['anchor'])==3 and all(len(h)==64 for h in before['anchor'][:2]);
    if count==1:assert before['signed'] is None and before['anchor'][2] is None and before['authority']['target']['instance']==initial['employees'][emp]['device']
    else:assert before['signed']['state']=='prepared' and before['signed']['envelope_sha']==before['anchor'][2] and before['signed']['new_assignment'] is None and before['signed']['generation']==count and before['signed']['target']==before['authority']['target'] and before['signed']['target']['instance']!=initial['employees'][emp]['device']
    assert b['id']==op and b['phase']==phase and b['state']==after['local'][1] and b['scope_cleared_on_reload'] and b['outside']==0 and b['assets']==pins and b['posts']==['/api/session',f'/api/tenants/de-handoff-org/employees/{emp}/handoff/check'];assert ('尚未签发' if count==1 else '尚未登记派发') in b['message']
assert len(ids)==2 and v['result']==dict(status='PASS',interruptions=2,explicit_checks=2,guarded_posts=0,receipt_gets=0,original_placement_reads=4,messages=0,models=0,formal_release=False);old=L(root/ix['previous']);assert H(root/old['scene'])==old['sha256'] and old['guarded_moves']==1;print(json.dumps(dict(mode='offline_no_replay',contract_cases=c,native_cases=n,regression_cases=reg,native_attempts=2,initial_native_exit=f['scope_exit'],final_crash_points=2,after_restart_browser_checks=2,recovery_im_requests=0,new_assignment_posts=0,prior_success_replayed=False,all_private_scopes_clean=True,formal_release=False,scene=m['path'],sha256=m['sha256'])))
