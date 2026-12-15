from pathlib import Path
from hashlib import sha256
from collections import Counter
import json
here=Path(__file__).resolve().parent;root=here.parents[2];load=lambda p:json.loads(p.read_bytes());h=lambda p:sha256(p.read_bytes()).hexdigest();idx=load(here/'review-input.json');spec=load(root/'qa/verification/gates.json');counts=[];scenes=[];outcomes=[]
for final,key in [(False,'earlier'),(True,'final')]:
    for d in idx[key]:
        p=root/d;r=load(p/'result.json');s=load(p/'start.json');assert r['fingerprint']==s['fingerprint']==p.name and r['id']==s['id']==p.parent.name and r['start_sha256']==h(p/'start.json');assert Counter(i['case'].split('.')[-1] for i in r['items'])==Counter(s['identity']['gate']['cases'])
        if final:
            assert r['exit_code']==0 and r['status']=='PASS' and all(i['status']=='PASS' for i in r['items']);assert spec[r['id']]==s['identity']['gate'] and all(h(root/f)==v for f,v in s['identity']['inputs'].items());counts.append(len(r['items']))
        else:outcomes.append(r['status'])
        if (p/'scene.json').exists():
            m=load(p/'scene.json');f=root/m['path'];assert h(f)==m['sha256'];n=load(f);assert n['scope_exit']==m['exit_code'] and n['cleanup_verified'] and n['sources_unchanged'];scenes.append(n)
assert outcomes==['FAIL','PASS','PASS','FAIL','FAIL','PASS','PASS','FAIL','FAIL'];assert counts==[4,1,1,1,3,5];assert [n['scope_exit'] for n in scenes]==[2,2,0] and all(n['error']['code']=='DESCENDANT_REMAINS' for n in scenes[:2]);n=scenes[-1];o=n['observations'];a=o['launch'];b=o['browser'];f=o['install']['receipt'];assert n['result']['status']=='PASS' and b['exit']==a['exit']==0 and b['sandbox'] and b['reload_cleared'] and b['no_egress'];assert [x['group'] for x in b['rows']]==a['groups'] and [x['state'] for x in b['rows']]==a['states']==['confirmed','unconfirmed'] and all(x['digest']==f['config_sha256']==a['digest'] and x['revision']==f['revision'] for x in b['rows']);assert a['wire']==['assignment:200','runtime_identity:200','one_group:200','assignment:200','runtime_identity:200','one_group:404'];assert a['sql_unchanged'] and a['control_unchanged'] and a['children_reaped'] and a['listener_closed'];assert (a['reader_uid'],a['console_uid'],a['operator_browser_uid'])==(61124,61122,61132);route='/api/tenants/'+f['target']['tenant']+'/employees/'+f['target']['employee']+'/group-check';assert b['posts']==['/api/session',route,route] and o['install']['receiver_calls']==['authorize','apply','inspect'] and n['result']['model_calls']==n['result']['group_posts']==0
print(json.dumps(dict(mode='offline_no_replay',new_cases=sum(counts[:4]),regressions=sum(counts[4:]),native_scope_exits=[i['scope_exit'] for i in scenes],native_status=[200,404],same_browser_session=True,session_group_checks=2,group_posts=0,model_calls=0,cleanup_verified=True,windows_launcher=False)))
