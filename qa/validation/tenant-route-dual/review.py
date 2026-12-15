"""Offline evidence review; does not contact IM, re-sign, or start the seats."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
here=Path(__file__).resolve().parent;root=here.parents[2];load=lambda p:json.loads(p.read_bytes());h=lambda p:sha256(p.read_bytes()).hexdigest();index=load(here/'review-input.json');spec=load(root/'qa/verification/gates.json');ds=[root/x for x in index['runs']];counts=[];scenes=[]
for i,p in enumerate(ds):
    r=load(p/'result.json');s=load(p/'start.json');assert s['fingerprint']==r['fingerprint']==p.name and s['id']==r['id']==p.parent.name and h(p/'start.json')==r['start_sha256'];assert Counter(x['case'].split('.')[-1] for x in r['items'])==Counter(s['identity']['gate']['cases']);counts.append(len(r['items']));assert (r['status'],r['exit_code'])==(('FAIL',1) if i in (0,2,4) else ('PASS',0))
    if i in (3,5,6,7,8):assert s['identity']['gate']==spec[s['id']] and all(h(root/f)==v for f,v in s['identity']['inputs'].items()) and all(x['status']=='PASS' for x in r['items'])
    if i in (4,5):
        m=load(p/'scene.json');f=root/m['path'];assert h(f)==m['sha256'];n=load(f);assert n['scope_exit']==m['exit_code'] and n['sources_unchanged'] and n['cleanup_verified'] and m['cleanup'];scenes.append(n)
assert counts==[3,3,3,3,1,1,5,5,3] and index['reuse']['action']=='reuse' and Path(index['reuse']['receipt'])==ds[-1].relative_to(root);bad,n=scenes;assert bad['scope_exit']==2 and bad['error']['stage']=='enrolled_seats' and 'both_readers_ready' not in bad['phases'];assert n['scope_exit']==0 and n['result']==dict(status='PASS',human_inputs=4,seats=2,employee_sends=0,tools=0,models=0,formal_release=False)
o=n['observations'];d=o['dual'];ids=['A-sales','A-finance'];assert d['tenant']!=d['workspace'] and d['contact']==ids[0] and d['two_member_views_match'] and d['installed_and_issued_match'];seats=d['seats'];assert set(seats)==set(ids)
for field in ('assignment','computer','uid','profile_digest'):assert len({seats[e][field] for e in ids})==2
assert len({seats[e]['target']['instance'] for e in ids})==len({seats[e]['attachment']['envelope_sha256'] for e in ids})==2
for e in ids:
    seat=seats[e];base=o[e+'_signed_install'];assert seat['target']==base['target'] and base['target']['employee']==e and base['target']['tenant']==d['tenant'] and seat['profile_digest']==base['config_sha256'] and seat['uid']!=0 and seat['attachment']['route_digest']==d['route_digest'] and seat['attachment']['group']==d['room']
expect=[('split',[('work',[1]),('work',[0])]),('overlap',[('clarify',[]),('yield',[])]),('finance_only',[('yield',[]),('work',[0])]),('chatter',[('yield',[]),('yield',[])])];mids=[]
for i,(label,want) in enumerate(expect,1):
    z=o['case_'+label];assert z['case']==label and z['sequence']==i and set(z['decisions'])==set(ids);mids.append([z['message'],i]);assert all(z['decisions'][e]==dict(action=act,clauses=c,message=z['message'],sequence=i) for e,(act,c) in zip(ids,want))
assert len({x[0] for x in mids})==4 and mids==d['sql_ids'];wire=Counter(d['wire']);assert set(wire)=={'assignment:200','identity:200','events:200','fixture_input:202'} and wire['assignment:200']==wire['identity:200']==2 and wire['fixture_input:202']==4 and wire['events:200']>=10
print(json.dumps(dict(method='offline_no_replay',new_cases=counts[3]+counts[5],regressions_run=sum(counts[6:8]),regressions_reused=counts[8],original_scope_exits=[2,0],signed_seats=2,human_posts=4,matched_decisions=len(mids)*len(ids),ambiguous_clarifiers=1,employee_posts=0,model_calls=0,tools=0,scope_clean=True)))
