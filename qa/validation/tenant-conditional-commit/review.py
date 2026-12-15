"""Reconcile immutable records only. Never connect to IM, start WSL, or dispatch a reply."""
from pathlib import Path
from hashlib import sha256
from collections import Counter
import json
here=Path(__file__).resolve().parent;root=here.parents[2];load=lambda p:json.loads(p.read_bytes());h=lambda p:sha256(p.read_bytes()).hexdigest()
idx=load(here/'review-input.json');g=load(root/'qa/verification/gates.json');cases={};scenes={}
for key,rel in idx['runs'].items():
    p=root/rel;s=load(p/'start.json');r=load(p/'result.json');gid=s['id'];assert h(p/'start.json')==r['start_sha256'] and s['fingerprint']==p.name==r['fingerprint'] and p.parent.name==gid==r['id'];assert Counter(i['case'].split('.')[-1] for i in r['items'])==Counter(s['identity']['gate']['cases']);cases[key]=len(r['items']);failed=key in ('native_setup_failure','contract_red');assert r['exit_code']==int(failed) and r['status']==('FAIL' if failed else 'PASS')
    if key not in ('native_first','contract_red','native_setup_failure'):assert g[gid]==s['identity']['gate'] and all(h(root/name)==dig for name,dig in s['identity']['inputs'].items())
    if not key.startswith('native_'):continue
    m=load(p/'scene.json');f=root/m['path'];assert h(f)==m['sha256'];n=load(f);assert n['cleanup_verified'] and m['cleanup'] and n['sources_unchanged'];scenes[key]=n
    if failed:assert m['exit_code']==2 and n['scope_exit']==1 and not n['phases'] and not n['observations'];continue
    assert n['scope_exit']==m['exit_code']==0 and n['phases']==['private_candidate','edit','remove_peer','fresh','private_state_removed'];o=n['observations'];w=o['native_commit'];assert n['result']==dict(status='PASS',human_posts=3,attempts=3,employee_posts=1,stale_posts=0,model_calls=0,tools=0,formal_release=False);assert w['member_history_matches'] and w['actor']==o['install']['receipt']['target']['employee'] and w['workspace']==o['install']['receipt']['target']['workspace'];assert w['wire'].count('explicit_submit:200')==w['wire'].count('fixture_input:202')==3 and len(set(w['roots']))==3
    for i,(k,reason) in enumerate([('edit','DE_GROUP_CHANGED'),('remove_peer','DE_GROUP_ROSTER_CHANGED')]):
        x=o[k];a,b,c=(x[t] for t in ('before','changed_before_commit','after'));assert x['wait_observed'] and x['root']==w['roots'][i] and x['reply']==dict(root=x['root'],state='rejected',event='commit_result',reason=reason);assert b==c and b['next']==a['next'] and c['employee_rows']==c['outbox']==0;assert (a['message']!=b['message'])==(k=='edit') and (a['roster']!=b['roster'])==(k=='remove_peer')
    x=o['fresh'];a=x['before'];b=x['after'];assert x['root']==w['roots'][2]==w['quote'] and w['employee_message']==x['reply']['id'] and x['reply']['state']=='sent';assert a['next']+1==b['next'] and b['employee_rows']==b['outbox']==1 and a['employee_rows']==a['outbox']==0 and a['message']!=b['message'] and a['roster']==b['roster']
assert idx['reuse_lookup']['action']=='reuse' and Path(idx['reuse_lookup']['receipt'])==Path(idx['runs']['readonly_reused']);assert len({n['scope'] for n in scenes.values()})==3
print(json.dumps(dict(mode='offline_no_replay',new_cases=cases['contract_final']+cases['native_final'],regressions_executed=cases['observer']+cases['close'],regressions_reused=cases['readonly_reused'],setup_failed_before_im=1,integrated_completed=2,final_human_posts=3,final_explicit_attempts=3,final_employee_posts=1,final_stale_posts=0,all_scenes_employee_posts=sum(n.get('result',{}).get('employee_posts',0) for n in scenes.values()),final_outbox=1,model_calls=0,tools=0,cleanup_verified=True,formal_release=False)))
